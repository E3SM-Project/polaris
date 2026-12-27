"""
The pieces of a tester's setup that the PR testing utilities share: check
the Polaris checkouts and environment, prepare Omega worktrees, find or set
up a baseline, set up suites and CTests, and submit or print the jobs
"""

import glob
import json
import os
import re
import shlex
import subprocess
import time
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from typing import Dict, Iterator, List, Optional, Tuple

import pr_test_git as git_tools
from pr_test_config import PrTestConfig
from pr_test_git import JIGSAW_SUBMODULE, REF_PREFIX
from pr_test_rows import FORMER_COMPILERS, Row

from polaris.baselines import (
    BaselineCriteria,
    check_baseline,
    check_build,
    find_baseline,
    find_build_log,
)
from polaris.config import PolarisConfigParser
from polaris.job import (
    SubmissionError,
    get_submit_args,
    is_job_active,
    submit_job,
)
from polaris.provenance import read as read_provenance

#: the build type the rows are tested with
BUILD_TYPE = 'Release'

#: the file in a row's directory that records what setup did
STATE_FILENAME = 'setup.json'

#: the file in a job's directory that holds its id once submitted
JOB_ID_FILENAME = 'job_id'

#: the file beside an Omega worktree that says all of its submodules, not
#: just those Omega's build needs, have been initialized for CIME
ALL_SUBMODULES_SUFFIX = '.all-submodules'

#: what the PR suite's dependency is called before the baseline is submitted
BASELINE_JOB_PLACEHOLDER = '<baseline job id>'

#: options added when submitting on a machine, overriding the job script.
#: The PR suites ask for each machine's debug target, but Frontier allows
#: only one debug job at a time, and a row submits several.  Off the debug
#: QOS, the suites' 30-minute wall time, chosen to fit debug queues, is
#: lifted, since the GPU row's baseline ran past it on Omega#524.  Aurora's
#: debug queue is limited in the same way; capacity is its queue for jobs of
#: 1 to 16 nodes, since prod starts at 256.  Suites on Aurora ran past 30
#: minutes on slow nights too (Omega#546, polaris#835), so they also get an
#: hour.
SUBMIT_ARGS: Dict[str, List[str]] = {
    'aurora': ['-q', 'capacity', '-l', 'walltime=01:00:00'],
    'frontier': ['--qos=normal', '--time=01:00:00'],
}

#: machines where each of a row's jobs waits for the one before.  Aurora
#: limits how many jobs a user may have in the 'Q' state, and a job waiting
#: on a dependency is held ('H') instead, so this keeps one job queued.
SERIAL_SUBMISSION = {'aurora'}

#: the variables a clean login shell keeps, for setting up a baseline from
#: another Polaris checkout
LOGIN_ENV_VARS = ['HOME', 'USER', 'LOGNAME', 'TERM']

#: the submodules polaris/build/build_omega.template initializes before it
#: builds, if they are not already.  setup initializes them once per Omega
#: worktree first, so that rows set up at the same time never update one
#: tree's submodules at once.
OMEGA_SUBMODULES = [
    'externals/ekat',
    'externals/scorpio',
    'components/omega/external',
    'cime',
]

#: the executables a finished build has, by model, relative to the build.
#: FAnSSIE rows build MPAS-Ocean and MALI, each in a directory of its own.
EXECUTABLES = {
    'omega': [os.path.join('src', 'omega.exe')],
    'mpas-ocean': ['ocean_model'],
    'mali': ['landice_model'],
    'fanssie': [
        os.path.join('mpas-ocean', 'ocean_model'),
        os.path.join('mali', 'landice_model'),
    ],
}

#: where a Polaris checkout has the E3SM branch MPAS-Ocean is built from
E3SM_SUBMODULE = 'e3sm_submodules/E3SM-Project'

#: where a Polaris checkout has the E3SM branch MALI is built from
MALI_SUBMODULE = 'e3sm_submodules/MALI-Dev'

#: where a Polaris checkout has the FAnSSIE branch of E3SM, which FAnSSIE
#: rows build both MPAS-Ocean and MALI from
FANSSIE_SUBMODULE = 'e3sm_submodules/FAnSSIE'

#: what a Polaris checkout's load scripts with Albany are named, before
#: ``_<machine>_<compiler>_<mpi>.sh``
ALBANY_LOAD_SCRIPT = 'load_polaris_albany'

#: the Polaris component whose suites run each model
COMPONENTS = {
    'omega': 'ocean',
    'mpas-ocean': 'ocean',
    'mali': 'landice',
    'fanssie': 'ocean',
}

#: the submodule of a Polaris checkout that each MPAS model builds in when
#: no other source tree is given
MPAS_SUBMODULES = {
    'mpas-ocean': E3SM_SUBMODULE,
    'mali': MALI_SUBMODULE,
    'fanssie': FANSSIE_SUBMODULE,
}

#: what a baseline's directory names its component commit after, by model
_BASELINE_COMPONENTS = {
    'omega': 'omega',
    'mpas-ocean': 'e3sm',
    'mali': 'mali',
    'fanssie': 'fanssie',
}

#: how long setup waits for another setup to prepare an Omega worktree
TREE_LOCK_TIMEOUT = 3600

#: what ``case.submit`` prints for the job that runs a CIME test
_CASE_JOB_ID = re.compile(r'Submitted job case\.test with id (\S+)')

#: what ``case.submit`` logs in a case's ``CaseStatus`` for the same job
_CASE_STATUS_JOB_ID = re.compile(r'case\.submit success case\.test:([^\s,]+)')

_LOAD_SCRIPT_EXPORT = re.compile(r'^export ([A-Z_]+)="([^"]*)"$', re.MULTILINE)


class SetupError(Exception):
    """The environment does not match the manifest, or setup failed"""


@dataclass
class Job:
    """
    A job to submit

    Attributes
    ----------
    name : str
        What the job runs

    work_dir : str
        The directory to submit it from

    script : str
        The job script

    depends_on_baseline : bool
        Whether it must wait for the baseline job

    job_id : str, optional
        Its id once submitted

    env_script : str, optional
        For a CIME case, whose ``script`` is ``case.submit``, the CIME
        environment script that is sourced in a clean login shell to run it
    """

    name: str
    work_dir: str
    script: str
    depends_on_baseline: bool = False
    job_id: Optional[str] = None
    env_script: Optional[str] = None


@dataclass
class SetupState:
    """
    What setup did for a row, which ``report`` reads

    Attributes
    ----------
    fork : str
        The requester's fork

    branch : str
        The test branch

    row : str
        ``<machine>/<compiler>``

    polaris_hash : str
        The Polaris commit this machine used

    baseline_work_dir : str, optional
        The baseline suite's work directory, or ``None`` without a baseline

    baseline_reused : bool
        Whether the baseline was an existing run

    baseline_job : str, optional
        The id of the baseline job the PR suite waits on, if the baseline was
        queued or running when setup ran

    baseline_build_log : str, optional
        A complete build log of the baseline commit, if one was found

    pr_build_dir : str
        The PR build

    pr_work_dir : str
        The PR suite's work directory

    ctest_dir : str, optional
        Where the CTest job was set up, if the row has CTests

    jobs : list of dict
        The jobs to submit, with their ids once submitted

    baseline_polaris_hash : str, optional
        The Polaris commit the baseline was found or set up with, if it is
        not ``polaris_hash``

    no_baseline_reason : str, optional
        Why the PR suite ran without a baseline, if it did

    coupled_cases : list of str
        The case directories of the coupled CIME tests

    model : str
        The model the row tests

    suite : str
        The suite the row runs

    environment : dict
        Anything a utility records about the loaded environment, such as
        its Spack environment
    """

    fork: str
    branch: str
    row: str
    polaris_hash: str
    baseline_work_dir: Optional[str]
    baseline_reused: bool
    baseline_job: Optional[str]
    baseline_build_log: Optional[str]
    pr_build_dir: str
    pr_work_dir: str
    ctest_dir: Optional[str]
    jobs: List[Dict] = field(default_factory=list)
    baseline_polaris_hash: Optional[str] = None
    no_baseline_reason: Optional[str] = None
    coupled_cases: List[str] = field(default_factory=list)
    model: str = 'omega'
    suite: str = 'omega_pr'
    environment: Dict[str, str] = field(default_factory=dict)


@dataclass
class PolarisCheckout:
    """
    A Polaris checkout a baseline is found or set up with

    Attributes
    ----------
    directory : str
        The checkout

    hash : str
        Its commit

    compiler : str
        The row's compiler, or its name before Polaris renamed it

    load_script : str, optional
        Its load script for the row, or ``None`` for the checkout of the
        loaded environment
    """

    directory: str
    hash: str
    compiler: str
    load_script: Optional[str] = None


@dataclass
class Baseline:
    """
    The baseline setup found or made

    Attributes
    ----------
    work_dir : str
        The baseline suite's work directory

    reused : bool
        Whether it is an existing run

    job : pr_test_setup.Job, optional
        Its job, if it was set up and needs submitting

    active_job : str, optional
        The id of its job, if it is queued or running
    """

    work_dir: str
    reused: bool
    job: Optional[Job] = None
    active_job: Optional[str] = None


def get_env_row(rows: List[Row]) -> Row:
    """
    The row for the loaded Polaris environment

    Parameters
    ----------
    rows : list of pr_test_rows.Row
        The rows being tested

    Returns
    -------
    row : pr_test_rows.Row
        The row whose machine and compiler are the environment's
    """
    machine = os.environ.get('POLARIS_MACHINE')
    compiler = os.environ.get('POLARIS_COMPILER')
    if not machine or not compiler:
        raise SetupError(
            'No Polaris environment is loaded.  Source the load script for '
            'the row to test first.'
        )
    matches = [
        row
        for row in rows
        if row.machine == machine and row.compiler == compiler
    ]
    if not matches:
        names = ', '.join(row.name for row in rows)
        raise SetupError(
            f'There is no row for {machine}/{compiler}; the rows are {names}.'
        )
    row = matches[0]
    mpi = os.environ.get('POLARIS_MPI')
    if mpi and mpi != row.mpi:
        raise SetupError(
            f'The loaded Polaris environment uses {mpi}, but the row '
            f'{row.name} uses {row.mpi}.'
        )
    return row


def check_env_checkout(polaris_dir: str) -> None:
    """
    Check that the loaded Polaris environment belongs to a checkout

    Parameters
    ----------
    polaris_dir : str
        The checkout the utility is part of
    """
    branch = os.environ.get('POLARIS_BRANCH')
    if branch and os.path.realpath(branch) != os.path.realpath(polaris_dir):
        raise SetupError(
            f'The loaded Polaris environment belongs to {branch}, not to '
            f'{polaris_dir}, which this utility is part of.  Source the load '
            f'script of this checkout.'
        )


def check_checkout(polaris_dir: str, commit: str, what: str) -> str:
    """
    Check that a Polaris checkout is clean and contains a commit

    Parameters
    ----------
    polaris_dir : str
        The checkout

    commit : str
        The commit it must contain, fetched from E3SM-Project/polaris if
        the checkout does not have it

    what : str
        What the commit is, for messages, such as ``Polaris commit``

    Returns
    -------
    polaris_hash : str
        The checkout's commit
    """
    changes = git_tools.uncommitted_changes(polaris_dir)
    if changes:
        raise SetupError(
            f'The Polaris checkout {polaris_dir} has uncommitted changes to '
            f'{", ".join(changes[:5])}.  Commit or remove them first.'
        )
    if not git_tools.has_commit(polaris_dir, commit):
        git_tools.fetch(
            polaris_dir,
            git_tools.POLARIS_URL,
            [f'refs/heads/main:{REF_PREFIX}/polaris-main'],
        )
    if not git_tools.has_commit(
        polaris_dir, commit
    ) or not git_tools.is_ancestor(polaris_dir, commit, 'HEAD'):
        raise SetupError(
            f'The Polaris checkout {polaris_dir} does not contain the '
            f"manifest's {what} {commit[:12]}.  Update it (and rerun "
            f'./deploy.py if needed) first.'
        )
    _check_jigsaw_checkout(polaris_dir)
    return git_tools.rev_parse(polaris_dir, 'HEAD')


def find_load_script(polaris_dir: str, row: Row, albany: bool = False) -> str:
    """
    A Polaris checkout's load script for a row, under the name the row's
    compiler had before Polaris renamed it if the checkout is older

    Parameters
    ----------
    polaris_dir : str
        The Polaris checkout, such as the settings' ``polaris_main``

    row : pr_test_rows.Row
        The row

    albany : bool, optional
        Whether to find the load script with Albany, rather than one without

    Returns
    -------
    load_script : str
        The newest matching load script
    """
    compilers = [row.compiler]
    former = FORMER_COMPILERS.get((row.machine, row.compiler))
    if former is not None:
        compilers.append(former)
    for compiler in compilers:
        matches = glob_load_scripts(
            polaris_dir, row.machine, compiler, row.mpi, albany
        )
        if matches:
            return max(matches, key=os.path.getmtime)
    if albany:
        name = f'{ALBANY_LOAD_SCRIPT}_{row.machine}_{row.compiler}_{row.mpi}'
        # checkouts from before load scripts with Albany had their own name
        # have none, since deploying with Albany replaced the others
        raise SetupError(
            f'The Polaris checkout {polaris_dir} has no {name}.sh.  Run '
            f'./deploy.py there with --compiler {row.compiler} '
            f'--with-albany if it names load scripts with Albany that way, '
            f'and otherwise pass --baseline-load-script with a load script '
            f'with Albany, or --no-baseline with the reason.'
        )
    raise SetupError(
        f'The Polaris checkout {polaris_dir} has no load script for '
        f'{row.machine}/{row.compiler} with {row.mpi}.  Run ./deploy.py '
        f'there with --compiler {compilers[-1]}, or pass '
        f'--baseline-load-script.'
    )


def glob_load_scripts(
    polaris_dir: str, machine: str, compiler: str, mpi: str, albany: bool
) -> List[str]:
    """
    A Polaris checkout's load scripts for a machine, compiler and MPI
    library, either those with Albany or those without

    Parameters
    ----------
    polaris_dir : str
        The Polaris checkout

    machine : str
        The machine

    compiler : str
        The compiler

    mpi : str
        The MPI library

    albany : bool
        Whether to find the load scripts with Albany, rather than those
        without

    Returns
    -------
    load_scripts : list of str
        The load scripts
    """
    suffix = f'_{machine}_{compiler}_{mpi}.sh'
    if albany:
        name = f'{ALBANY_LOAD_SCRIPT}{suffix}'
        load_script = os.path.join(polaris_dir, name)
        return [load_script] if os.path.exists(load_script) else []
    pattern = os.path.join(polaris_dir, f'load_polaris*{suffix}')
    return [
        load_script
        for load_script in glob.glob(pattern)
        if not os.path.basename(load_script).startswith(
            f'{ALBANY_LOAD_SCRIPT}_'
        )
    ]


def read_load_script(load_script: str, row: Row) -> Tuple[str, str]:
    """
    The Polaris checkout a load script belongs to and its compiler, after
    checking that it is for the row.  The compiler may be the row's name
    from before Polaris renamed it.

    Parameters
    ----------
    load_script : str
        The load script

    row : pr_test_rows.Row
        The row it must be for

    Returns
    -------
    directory : str
        The Polaris checkout

    compiler : str
        The load script's compiler
    """
    try:
        with open(load_script, 'r', encoding='utf-8') as f:
            text = f.read()
    except OSError as exc:
        raise SetupError(
            f'The load script {load_script} cannot be read: {exc}'
        ) from exc
    values = read_exports(text)
    former = FORMER_COMPILERS.get((row.machine, row.compiler))
    if former is not None and values.get('POLARIS_COMPILER') == former:
        compiler = former
    else:
        compiler = row.compiler
    expected = {
        'POLARIS_MACHINE': row.machine,
        'POLARIS_COMPILER': compiler,
        'POLARIS_MPI': row.mpi,
    }
    for name, value in expected.items():
        if values.get(name) != value:
            raise SetupError(
                f'The load script {load_script} sets {name} to '
                f'{values.get(name)}, not {value} for the row {row.name}.'
            )
    directory = values.get('POLARIS_BRANCH')
    if not directory or not os.path.isdir(directory):
        raise SetupError(
            f'The load script {load_script} does not name a Polaris '
            f'checkout in POLARIS_BRANCH.'
        )
    return directory, compiler


def read_exports(text: str) -> Dict[str, str]:
    """The variables a load script exports, with their values"""
    return dict(_LOAD_SCRIPT_EXPORT.findall(text))


def ensure_commit(repo: str, url: str, sha: str) -> None:
    """
    Make sure a repository has a commit, fetching it from a URL if needed

    Parameters
    ----------
    repo : str
        The repository

    url : str
        Where to fetch the commit from

    sha : str
        The full hash of the commit
    """
    if not git_tools.has_commit(repo, sha):
        git_tools.fetch(repo, url, [f'{sha}:{REF_PREFIX}/commit-{sha[:12]}'])


def prepare_tree(repo: str, sha: str, tree: str) -> None:
    """
    Make an Omega worktree and initialize the submodules its build needs,
    once, even when several setups need the tree at the same time

    Parameters
    ----------
    repo : str
        The Omega clone to make the worktree from

    sha : str
        The commit to check out

    tree : str
        The path of the worktree
    """
    ready = f'{tree}.ready'
    if not os.path.exists(ready):
        with _tree_lock(tree):
            if not os.path.exists(ready):
                interrupted = os.path.exists(tree)
                # a marker left by a tree of the same name that was removed
                # would skip initializing this one's submodules for CIME
                all_submodules = f'{tree}{ALL_SUBMODULES_SUFFIX}'
                if os.path.exists(all_submodules):
                    os.remove(all_submodules)
                if not interrupted:
                    check_same_filesystem(
                        repo,
                        tree,
                        'Clone E3SM-Project/Omega on the same filesystem as '
                        'work_base, and set omega_repo to that clone in the '
                        'config file.',
                    )
                git_tools.add_worktree(repo, sha, tree)
                if interrupted:
                    # a setup that stopped partway may have left files
                    # unwritten
                    git_tools.git(['reset', '--quiet', '--hard'], tree)
                # --force checks out a submodule even when its HEAD is
                # already right, which a setup that stopped partway can
                # leave without all of its files
                git_tools.git(
                    [
                        'submodule',
                        'update',
                        '--init',
                        '--recursive',
                        '--force',
                        '--',
                    ]
                    + OMEGA_SUBMODULES,
                    tree,
                )
                with open(ready, 'w') as f:
                    f.write(f'{sha}\n')
    git_tools.add_worktree(repo, sha, tree)


def init_all_submodules(tree: str) -> None:
    """
    Initialize all of a worktree's submodules, recursively, once, even when
    several setups need them at the same time.  CIME's coupled builds need
    the whole E3SM tree, not just the submodules Omega's build does.

    Parameters
    ----------
    tree : str
        The worktree, made with ``prepare_tree()``
    """
    ready = f'{tree}{ALL_SUBMODULES_SUFFIX}'
    if os.path.exists(ready):
        return
    with _tree_lock(tree):
        if not os.path.exists(ready):
            print(
                f'\nInitializing all submodules of {tree}, recursively, '
                f'for CIME (several minutes)\n',
                flush=True,
            )
            git_tools.git(
                ['submodule', 'update', '--init', '--recursive'], tree
            )
            with open(ready, 'w') as f:
                f.write(f'{git_tools.rev_parse(tree, "HEAD")}\n')


def check_same_filesystem(repo: str, dest: str, fix: str) -> None:
    """
    Refuse to make a worktree with submodules on another filesystem than
    the clone it is made from

    Git keeps a worktree's submodule clones in the main clone's
    ``.git/worktrees/<name>/modules``, not in the worktree, so each new
    worktree adds them to the clone's filesystem, often a small home quota,
    however far away the worktree is.

    Parameters
    ----------
    repo : str
        The clone the worktree would be made from

    dest : str
        Where the worktree would go

    fix : str
        What to do instead, the end of the message
    """
    common = os.path.join(
        repo, git_tools.git(['rev-parse', '--git-common-dir'], repo)
    )
    existing = os.path.abspath(dest)
    while not os.path.exists(existing):
        existing = os.path.dirname(existing)
    if _device(common) != _device(existing):
        raise SetupError(
            f'{repo} is on a different filesystem from {dest}.  Git keeps '
            f"a worktree's submodule clones in the clone it was made from, "
            f'so every worktree here would add hundreds of megabytes to '
            f'{os.path.realpath(common)}.  {fix}'
        )


def add_parallel_args(parser, serial_help: str) -> None:
    """
    Add the ``--serial`` and ``-P``/``--parallel`` flags to a utility's
    ``setup`` command, which set ``args.parallel``, ``True`` by default

    Parameters
    ----------
    parser : argparse.ArgumentParser
        The ``setup`` command's parser

    serial_help : str
        The help for ``--serial``, saying which suites it applies to
    """
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        '--serial',
        dest='parallel',
        action='store_false',
        help=serial_help,
    )
    group.add_argument(
        '-P',
        '--parallel',
        dest='parallel',
        action='store_true',
        help='Run the steps at the same time with `polaris parallel`, the '
        'default.',
    )
    parser.set_defaults(parallel=True)


def get_baseline(
    config: PrTestConfig,
    criteria: BaselineCriteria,
    roots: List[str],
    baseline_dir: Optional[str],
    checkout: PolarisCheckout,
    model: str,
    parallel: bool = True,
) -> Baseline:
    """
    Find, wait on or set up a baseline

    Parameters
    ----------
    config : pr_test_config.PrTestConfig
        The per-machine settings

    criteria : polaris.baselines.BaselineCriteria
        What the baseline must match; its component commit is the one set
        up if no baseline is found

    roots : list of str
        Where to look for a baseline to reuse

    baseline_dir : str, optional
        An existing baseline work directory the tester named, which must
        match

    checkout : pr_test_setup.PolarisCheckout
        The Polaris checkout to set the baseline up with

    model : str
        The model the suite runs, ``omega``, ``mpas-ocean``, ``mali`` or
        ``fanssie``.  Omega is built from a worktree of the component
        commit, MPAS-Ocean from the checkout's E3SM-Project submodule, MALI
        from its MALI-Dev submodule, and MPAS-Ocean and MALI together from
        its FAnSSIE submodule for FAnSSIE.

    parallel : bool, optional
        Whether a baseline that is set up here runs its steps at the same
        time with ``polaris parallel`` rather than one after another with
        ``polaris serial``

    Returns
    -------
    baseline : pr_test_setup.Baseline
        The baseline
    """
    suite = criteria.suite
    if baseline_dir is not None:
        reasons = check_baseline(baseline_dir, criteria)
        if reasons:
            raise SetupError(
                f'{baseline_dir} cannot be the baseline: {"; ".join(reasons)}.'
            )
        return Baseline(baseline_dir, reused=True)

    matches, _ = find_baseline(roots, criteria)
    if matches:
        return Baseline(_newest(matches, suite), reused=True)

    component = _BASELINE_COMPONENTS[model]
    own_dir = os.path.join(
        config.work_base,
        'baselines',
        f'{criteria.machine}_{criteria.compiler}_polaris-'
        f'{criteria.polaris_hash[:7]}_{component}-'
        f'{criteria.component_hash[:7]}',
    )
    work_dir = os.path.join(own_dir, suite)
    job = Job(
        name='baseline suite',
        work_dir=work_dir,
        script=f'job_script.{suite}.sh',
    )
    if os.path.exists(os.path.join(work_dir, f'{suite}.pickle')):
        job_id = read_job_id(work_dir)
        if job_id is None:
            # set up earlier but never submitted
            return Baseline(work_dir, reused=False, job=job)
        if is_job_active(job_id, get_system(criteria.machine)):
            return Baseline(work_dir, reused=False, active_job=job_id)
        if _finished(work_dir, suite):
            # This utility set the baseline up, from a checkout whose
            # tracked files were checked, so a finished run is used even if
            # the checkout's submodules were not at their pins, which the
            # stricter test for reusing a run rejects.  The report gives
            # each task's comparison.
            return Baseline(work_dir, reused=False)
        reasons = check_baseline(work_dir, criteria)
        raise SetupError(
            f'The baseline in {work_dir} is not usable and its job '
            f'{job_id} is not running: {"; ".join(reasons)}.  Remove '
            f'{own_dir} to set it up again.'
        )

    baseline_tree = None
    if model == 'omega':
        baseline_tree = os.path.join(
            config.work_base, 'omega', criteria.component_hash[:12]
        )
        prepare_tree(config.omega_repo, criteria.component_hash, baseline_tree)
    polaris_suite(
        checkout.directory,
        suite=suite,
        model=model,
        branch=baseline_tree,
        build_dir=os.path.join(own_dir, 'build'),
        work_dir=work_dir,
        load_script=checkout.load_script,
        parallel=parallel,
    )
    return Baseline(work_dir, reused=False, job=job)


def polaris_suite(
    polaris_dir: str,
    suite: str,
    model: str,
    branch: Optional[str],
    build_dir: str,
    work_dir: str,
    baseline_work_dir: Optional[str] = None,
    load_script: Optional[str] = None,
    parallel: bool = True,
) -> None:
    """
    Set up a suite, building the model on this (login) node, with the
    loaded environment or in a clean login shell with another checkout's
    load script sourced

    Parameters
    ----------
    polaris_dir : str
        The Polaris checkout to set the suite up with

    suite : str
        The suite, such as ``omega_pr``

    model : str
        The model it runs, ``omega``, ``mpas-ocean``, ``mali`` or
        ``fanssie``, which builds MPAS-Ocean and MALI from the checkout's
        FAnSSIE submodule

    branch : str, optional
        The model's source tree, or ``None`` for the checkout's submodule.
        MPAS-Ocean and MALI build in their source trees, so builds from the
        checkout's E3SM-Project, MALI-Dev or FAnSSIE submodule take turns.

    build_dir : str
        Where to build, or the finished build to reuse; for FAnSSIE, the
        directory with the MPAS-Ocean and MALI builds

    work_dir : str
        The suite's work directory

    baseline_work_dir : str, optional
        The baseline to compare against

    load_script : str, optional
        Another checkout's load script to source in a clean login shell

    parallel : bool, optional
        Whether the suite's job runs its steps at the same time with
        ``polaris parallel`` rather than one after another with
        ``polaris serial``.  The choice is always passed as a flag, since
        a checkout's own default depends on its version.  Checkouts from
        before ``--serial`` existed accept only ``--parallel``.
    """
    component = COMPONENTS[model]
    # FAnSSIE suites belong to the ocean component, whose model is MPAS-Ocean
    polaris_model = 'mpas-ocean' if model == 'fanssie' else model
    args = ['polaris', 'suite', '-c', component, '-t', suite]
    args.extend(['--model', polaris_model])
    args.extend(_build_flags(build_dir, model))
    if model == 'fanssie':
        args.extend(_get_fanssie_args(polaris_dir, build_dir))
    else:
        if branch is not None:
            args.extend(['--branch', branch])
        args.extend(['-p', build_dir])
    args.extend(['-w', work_dir])
    if baseline_work_dir is not None:
        args.extend(['-b', baseline_work_dir])
    args.append('--parallel' if parallel else '--serial')
    print(f'\nRunning in {polaris_dir}:\n  {shlex.join(args)}\n', flush=True)
    if load_script is not None:
        print(
            f'with {load_script} sourced in a clean login shell\n',
            flush=True,
        )
        env = get_login_env()
        args = get_clean_shell_command(load_script, polaris_dir, args)
    else:
        env = None
    # provenance reads the Polaris commit from the directory Polaris runs in,
    # and the job script loads the environment Polaris was set up with
    if model in MPAS_SUBMODULES and branch is None:
        submodule = os.path.join(polaris_dir, MPAS_SUBMODULES[model])
        with _tree_lock(submodule):
            # the build initializes the submodule, whose clone git keeps in
            # the Polaris clone
            if not os.path.exists(os.path.join(submodule, '.git')):
                check_same_filesystem(
                    polaris_dir,
                    work_dir,
                    'Make the Polaris checkout from a clone on the same '
                    'filesystem as work_base.',
                )
            if model == 'fanssie':
                _check_out_fanssie(polaris_dir)
            subprocess.run(args, cwd=polaris_dir, env=env, check=True)
    else:
        subprocess.run(args, cwd=polaris_dir, env=env, check=True)


def get_login_env() -> Dict[str, str]:
    """The variables a clean login shell keeps from this environment"""
    return {
        name: os.environ[name] for name in LOGIN_ENV_VARS if name in os.environ
    }


def get_clean_shell_command(
    script: str, work_dir: str, args: List[str]
) -> List[str]:
    """
    The command that runs a command in a login shell, with a script that
    loads its environment sourced first.  Run it with ``get_login_env()``
    as its environment, so that it starts clean.
    """
    command = (
        f'source {shlex.quote(script)} && cd {shlex.quote(work_dir)} && '
        f'{shlex.join(args)}'
    )
    return ['/bin/bash', '-l', '-c', command]


def set_up_ctests(
    polaris_dir: str, row: Row, build_dir: str, ctest_dir: str
) -> Job:
    """
    Link the CTest meshes into an Omega build and write the job script

    Parameters
    ----------
    polaris_dir : str
        The Polaris checkout with the CTest utility

    row : pr_test_rows.Row
        The row

    build_dir : str
        The Omega build

    ctest_dir : str
        Where to set the CTests up

    Returns
    -------
    job : pr_test_setup.Job
        The CTest job
    """
    os.makedirs(ctest_dir, exist_ok=True)
    utility = os.path.join(polaris_dir, 'utils', 'omega', 'ctest')
    args = ['python', os.path.join(utility, 'omega_ctest.py'), '-p', build_dir]
    print(f'\nRunning in {ctest_dir}:\n  {shlex.join(args)}\n', flush=True)
    subprocess.run(args, cwd=ctest_dir, check=True)
    script = os.path.join(
        'build_omega',
        f'job_build_and_ctest_omega_{row.machine}_{row.compiler}.sh',
    )
    return Job(name='CTests', work_dir=ctest_dir, script=script)


def get_baseline_build_log(
    criteria: BaselineCriteria, roots: List[str], baseline_work_dir: str
) -> Optional[str]:
    """A complete build log of the baseline commit, if there is one"""
    provenance = read_provenance(baseline_work_dir)
    build_dir = None
    if provenance is not None:
        build_dir = provenance.get('build directory')
    if build_dir and not check_build(build_dir, criteria):
        return os.path.join(build_dir, 'build_omega.log')
    logs, _ = find_build_log(roots, criteria)
    return logs[0] if logs else None


def read_submitted_state(row_dir: str) -> Optional[SetupState]:
    """What setup did for a row, if it has submitted any of its jobs"""
    if not os.path.exists(os.path.join(row_dir, STATE_FILENAME)):
        return None
    state = read_state(row_dir)
    if not any(job['job_id'] is not None for job in state.jobs):
        return None
    return state


def resume(
    state: SetupState, machine: str, row_dir: str, submit: bool
) -> SetupState:
    """
    Submit the jobs a row's earlier setup did not, without setting it up
    again under the jobs already running
    """
    jobs = [Job(**job) for job in state.jobs]
    if all(job.job_id is not None for job in jobs):
        ids = ', '.join(f'{job.name} {job.job_id}' for job in jobs)
        raise SetupError(
            f'This row has already submitted its jobs ({ids}).  Run report '
            f'when they finish, or remove {row_dir} to test it again.'
        )
    if submit:
        submit_jobs(state, jobs, machine, row_dir)
    return state


def submit_jobs(
    state: SetupState, jobs: List[Job], machine: str, row_dir: str
) -> None:
    """
    Submit the jobs that have no id yet, recording each id in the state as
    it is submitted, so a refused job leaves the others' ids behind
    """
    system = get_system(machine)
    baseline_id = state.baseline_job
    previous_id = None
    submitted = set()
    for job in jobs:
        if job.job_id is None:
            dependency = baseline_id if job.depends_on_baseline else None
            if machine in SERIAL_SUBMISSION and previous_id is not None:
                dependency = previous_id
            if (
                dependency is not None
                and dependency not in submitted
                and not is_job_active(dependency, system)
            ):
                # an earlier setup submitted it and it has finished, so
                # there is nothing to wait for, and the scheduler may
                # refuse a dependency on a job it no longer knows
                dependency = None
            try:
                if job.env_script is None:
                    job.job_id = submit_job(
                        job.script,
                        job.work_dir,
                        system,
                        dependency,
                        extra_args=SUBMIT_ARGS.get(machine),
                    )
                else:
                    job.job_id = submit_case(job, dependency)
            except SubmissionError as exc:
                raise SubmissionError(
                    f'{exc}\nThe jobs submitted before it are recorded in '
                    f'{os.path.join(row_dir, STATE_FILENAME)}.  Once the '
                    f'scheduler allows it, run setup --submit again to '
                    f'submit the rest.'
                ) from exc
            submitted.add(job.job_id)
            with open(os.path.join(job.work_dir, JOB_ID_FILENAME), 'w') as f:
                f.write(f'{job.job_id}\n')
            state.jobs = [asdict(recorded) for recorded in jobs]
            write_state(row_dir, state)
        previous_id = job.job_id
        if job.name == 'baseline suite':
            baseline_id = job.job_id


def get_job_id(job: Job) -> Optional[str]:
    """
    The id of a job's latest submission, whether setup or the tester
    submitted it: for a CIME case, the last job ``case.submit`` logged in
    its ``CaseStatus``; otherwise, the id in ``job_id`` in its directory,
    which the tester writes for a job submitted by hand; and otherwise, the
    id setup recorded

    Parameters
    ----------
    job : pr_test_setup.Job
        The job

    Returns
    -------
    job_id : str, optional
        Its id, or ``None`` if it has not been submitted
    """
    if job.env_script is not None:
        job_id = _read_case_job_id(job.work_dir)
        if job_id is not None:
            return job_id
    job_id = read_job_id(job.work_dir)
    if job_id is not None:
        return job_id
    return job.job_id


def read_job_id(work_dir: str) -> Optional[str]:
    """The job id in ``job_id`` in a job's directory, if there is one"""
    path = os.path.join(work_dir, JOB_ID_FILENAME)
    try:
        with open(path) as f:
            return f.read().strip() or None
    except OSError:
        return None


def submit_case(job: Job, dependency: Optional[str] = None) -> str:
    """
    Submit a CIME case with ``case.submit``, in a clean login shell with
    its CIME environment loaded

    Parameters
    ----------
    job : pr_test_setup.Job
        The case's job, with its ``env_script``

    dependency : str, optional
        A job to wait for, whether or not it succeeds

    Returns
    -------
    job_id : str
        The id of the case's test job
    """
    assert job.env_script is not None
    args = get_case_submit_args(job, dependency)
    command = get_clean_shell_command(job.env_script, job.work_dir, args)
    result = subprocess.run(
        command,
        env=get_login_env(),
        capture_output=True,
        text=True,
    )
    output = result.stdout + result.stderr
    match = _CASE_JOB_ID.search(output)
    if result.returncode != 0 or match is None:
        raise SubmissionError(
            f'case.submit in {job.work_dir} did not submit a job:\n'
            f'{output.strip()}'
        )
    return match.group(1)


def get_case_submit_args(
    job: Job, dependency: Optional[str] = None
) -> List[str]:
    """The ``case.submit`` command for a CIME case's job"""
    args = [f'./{job.script}']
    if dependency is not None:
        args.extend(['--prereq', dependency, '--prereq-allow-failure'])
    return args


def format_state(state: SetupState, row_dir: str, machine: str) -> str:
    """The summary setup prints, with the commands to submit the jobs"""
    lines = [
        f'Row:        {state.row}',
        f'Polaris:    {state.polaris_hash}',
    ]
    if state.baseline_polaris_hash is not None:
        lines.append(f'            {state.baseline_polaris_hash} (baseline)')
    if state.no_baseline_reason is not None:
        baseline = f'none, because {state.no_baseline_reason}'
    else:
        baseline = (
            f'{state.baseline_work_dir}'
            f'{" (reused)" if state.baseline_reused else ""}'
        )
    lines += [
        f'Baseline:   {baseline}',
        f'PR build:   {state.pr_build_dir}',
        f'PR suite:   {state.pr_work_dir}',
    ]
    if state.ctest_dir is not None:
        lines.append(f'CTests:     {state.ctest_dir}')
    lines.extend(
        f'{"Coupled:" if index == 0 else "":12}{case_dir}'
        for index, case_dir in enumerate(state.coupled_cases)
    )
    if state.ctest_dir is not None:
        lines.append(
            f'Warnings:   baseline build log '
            f'{state.baseline_build_log or "not found"}'
        )
    lines.append('')
    submitted = [job for job in state.jobs if job['job_id'] is not None]
    if submitted:
        lines.append('Submitted:')
        lines.extend(
            f'  {job["name"]}: job {job["job_id"]}' for job in submitted
        )
        pending = [job['name'] for job in state.jobs if job['job_id'] is None]
        if pending:
            lines.append(
                f'Not yet submitted: {", ".join(pending)}.  With the '
                f"requester's permission, run setup --submit again to "
                f'submit them.'
            )
    else:
        system = get_system(machine)
        lines.append(
            "Nothing was submitted.  With the requester's permission, run "
            'these, one at a time, in this order:'
        )
        previous = None
        for job in state.jobs:
            dependency = None
            if job['depends_on_baseline']:
                dependency = state.baseline_job or _baseline_placeholder(state)
            if machine in SERIAL_SUBMISSION and previous is not None:
                dependency = _job_placeholder(previous)
            if job.get('env_script') is None:
                args = get_submit_args(
                    job['script'], system, dependency, SUBMIT_ARGS.get(machine)
                )
                lines.append(f'  cd {job["work_dir"]} && {shlex.join(args)}')
            else:
                case_job = Job(**job)
                args = get_case_submit_args(case_job, dependency)
                command = get_clean_shell_command(
                    job['env_script'], job['work_dir'], args
                )
                login = ' '.join(
                    f'{name}="${name}"' for name in LOGIN_ENV_VARS
                )
                lines.append(f'  env -i {login} {shlex.join(command)}')
            previous = job['name']
        lines.append(
            f'Then record each job id in {JOB_ID_FILENAME} in the directory '
            f'it was submitted from.'
        )
    lines.append(
        f"\nWhen all of this machine's rows have finished, run report.  "
        f'State: {row_dir}'
    )
    return '\n'.join(lines)


def write_state(row_dir: str, state: SetupState) -> None:
    """Write what setup did for a row"""
    os.makedirs(row_dir, exist_ok=True)
    with open(os.path.join(row_dir, STATE_FILENAME), 'w') as f:
        json.dump(asdict(state), f, indent=2)
        f.write('\n')


def read_state(row_dir: str) -> SetupState:
    """Read what setup did for a row"""
    path = os.path.join(row_dir, STATE_FILENAME)
    try:
        with open(path) as f:
            return SetupState(**json.load(f))
    except OSError as exc:
        raise SetupError(
            f'There is no {STATE_FILENAME} in {row_dir}; run setup first.'
        ) from exc


def get_system(machine: str) -> str:
    """The job scheduler of a machine, such as ``slurm`` or ``pbs``"""
    config = PolarisConfigParser()
    config.add_from_package('polaris', 'default.cfg')
    config.add_from_package('mache.machines', f'{machine}.cfg')
    config.add_from_package('polaris.machines', f'{machine}.cfg')
    return config.get('parallel', 'system')


def _check_jigsaw_checkout(polaris_dir: str) -> None:
    """
    Refuse a checkout whose JIGSAW-Python is checked out at a commit other
    than the one it pins, since ./deploy.py builds whatever is on disk and
    updating the checkout leaves its submodules where they were
    """
    checkout = git_tools.submodule_checkout(polaris_dir, JIGSAW_SUBMODULE)
    if checkout is None:
        # ./deploy.py initializes it at the pinned commit
        return
    pin = git_tools.submodule_pin(polaris_dir, 'HEAD', JIGSAW_SUBMODULE)
    if checkout != pin:
        raise SetupError(
            f'The Polaris checkout {polaris_dir} has {JIGSAW_SUBMODULE} '
            f'checked out at {checkout[:12]}, but it pins {pin[:12]}, so '
            f'its environment may have a stale JIGSAW.  Run "git submodule '
            f'update --init {JIGSAW_SUBMODULE}" there, then rerun '
            f'./deploy.py.'
        )


def _device(path: str) -> int:
    """The filesystem a path is on"""
    return os.stat(path).st_dev


@contextmanager
def _tree_lock(tree: str) -> Iterator[None]:
    """
    Hold a lock on a source tree, made with mkdir, which is atomic on the
    shared file systems where flock may not work
    """
    lock = f'{tree}.lock'
    os.makedirs(os.path.dirname(lock), exist_ok=True)
    start = time.monotonic()
    waiting = False
    while True:
        try:
            os.mkdir(lock)
            break
        except FileExistsError:
            if time.monotonic() - start > TREE_LOCK_TIMEOUT:
                raise SetupError(
                    f'Another setup has been using {tree} for more than '
                    f'{TREE_LOCK_TIMEOUT // 60} minutes.  If none is '
                    f'running, remove {lock} and run setup again.'
                ) from None
            if not waiting:
                print(
                    f'Waiting for another setup to finish with {tree}',
                    flush=True,
                )
                waiting = True
            time.sleep(10)
    try:
        yield
    finally:
        os.rmdir(lock)


def _build_flags(build_dir, model):
    """
    The build flags for a build directory: none for a finished build, which
    is reused, and a clean build for an unfinished one, since only a
    complete log from an empty build directory can be compared for warnings.
    MPAS-Ocean and MALI always build clean, since they build in their source
    trees, where another compiler's build may have left objects and modules.
    A FAnSSIE build is finished only once both of its models are built.
    """
    if all(
        os.path.exists(os.path.join(build_dir, executable))
        for executable in EXECUTABLES[model]
    ):
        return []
    if model in MPAS_SUBMODULES or os.path.exists(build_dir):
        return ['--clean_build', '--quiet_build']
    return ['--build', '--quiet_build']


def _get_fanssie_args(polaris_dir, build_dir):
    """
    The source and build flags of a FAnSSIE suite, which builds MPAS-Ocean
    and MALI from the checkout's FAnSSIE submodule, each in a directory of
    its own
    """
    branch = os.path.join(polaris_dir, FANSSIE_SUBMODULE)
    return [
        '--branch',
        branch,
        '-p',
        os.path.join(build_dir, 'mpas-ocean'),
        '--landice_branch',
        branch,
        '--landice_path',
        os.path.join(build_dir, 'mali'),
    ]


def _check_out_fanssie(polaris_dir):
    """
    Initialize a checkout's FAnSSIE submodule, which Polaris's builds leave
    alone, and check that it is at the checkout's pin
    """
    pin = git_tools.submodule_pin(polaris_dir, 'HEAD', FANSSIE_SUBMODULE)
    checkout = git_tools.submodule_checkout(polaris_dir, FANSSIE_SUBMODULE)
    if checkout is None:
        git_tools.git(
            ['submodule', 'update', '--init', FANSSIE_SUBMODULE], polaris_dir
        )
        checkout = git_tools.submodule_checkout(polaris_dir, FANSSIE_SUBMODULE)
    if checkout != pin:
        found = 'not checked out' if checkout is None else checkout[:12]
        raise SetupError(
            f'The {FANSSIE_SUBMODULE} submodule of {polaris_dir} is at '
            f'{found}, not at its pin {pin[:12]}.  Run "git submodule update '
            f'{FANSSIE_SUBMODULE}" there if nothing in it needs keeping, then '
            f'run setup again.'
        )


def _finished(work_dir, suite):
    """Whether a suite's run finished, whatever its tasks' results"""
    path = os.path.join(work_dir, f'{suite}_results.json')
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return bool(json.load(f).get('complete', False))
    except (OSError, ValueError):
        return False


def _read_case_job_id(case_dir):
    """The last job ``case.submit`` logged in a case's ``CaseStatus``"""
    try:
        with open(os.path.join(case_dir, 'CaseStatus')) as f:
            ids = _CASE_STATUS_JOB_ID.findall(f.read())
    except OSError:
        return None
    return ids[-1] if ids else None


def _newest(work_dirs, suite):
    return max(
        work_dirs,
        key=lambda work_dir: os.path.getmtime(
            os.path.join(work_dir, f'{suite}_results.json')
        ),
    )


def _baseline_placeholder(state):
    if any(job['name'] == 'baseline suite' for job in state.jobs):
        return BASELINE_JOB_PLACEHOLDER
    return None


def _job_placeholder(name):
    """What a job's id is called before it is submitted"""
    if name == 'baseline suite':
        return BASELINE_JOB_PLACEHOLDER
    return f'<{name} job id>'
