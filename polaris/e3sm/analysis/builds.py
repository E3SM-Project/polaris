import argparse
import glob
import os
import re
import shlex
import subprocess
from dataclasses import dataclass
from datetime import datetime

from ruamel.yaml import YAML

from polaris.e3sm.analysis.case import E3smCase
from polaris.e3sm.analysis.runs import namelist_option

#: A line of a case's ``CaseStatus``: its time stamp and the rest
_STATUS_LINE = re.compile(r'^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}): (.*)$')

#: The change of a case's build directory in a ``CaseStatus`` line, which
#: may change other variables after a comma
_EXEROOT_CHANGE = re.compile(
    r'xmlchange success <command> .*\bEXEROOT=([^,\s]+)'
)

#: The format of a ``CaseStatus`` time stamp
_STATUS_FORMAT = '%Y-%m-%d %H:%M:%S'

#: The line in a clone's ``README.case`` after which CIME copies the
#: README of the case it was cloned from
_CLONE_README_MARKER = '*** original clone README follows'

#: The MPAS-Ocean source, whose Registry files define the namelist options
_OCEAN_SOURCE = 'components/mpas-ocean/src'

#: The format of the time stamp CIME appends to the copy of a build's
#: ``GIT_LOG``, taken after it logs the build's start
_GIT_LOG_FORMAT = '%y%m%d-%H%M%S'


@dataclass
class Build:
    """
    One build of an E3SM case

    Attributes
    ----------
    started : datetime.datetime
        When the build started, from ``CaseStatus``

    finished : datetime.datetime
        When it succeeded

    exeroot : str or None
        The build directory, if ``CaseStatus`` records a change to it
        before the build
    """

    started: datetime
    finished: datetime
    exeroot: str | None


@dataclass
class NamelistValue:
    """
    The value of a namelist option the jobs of an E3SM run ran with

    Attributes
    ----------
    value : float
        The value

    sources : dict of str to list of str
        The jobs, by their Slurm job IDs, whose value came from each
        source: the namelists saved for them, the case's namelist or a
        constant of the Physical Constants Dictionary at a commit
    """

    value: float
    sources: dict


def read_case_status(case_dir):
    """
    Read a case's successful builds and the start of each job from its
    ``CaseStatus``

    Parameters
    ----------
    case_dir : str
        The case directory

    Returns
    -------
    builds : list of polaris.e3sm.analysis.builds.Build
        The successful builds, in the order they ran

    job_starts : dict of str to datetime.datetime
        When each job started, by its Slurm job ID
    """
    filename = os.path.join(case_dir, 'CaseStatus')
    builds = []
    job_starts = dict()
    exeroot = None
    started = None
    with open(filename, encoding='utf-8') as status:
        for line in status:
            match = _STATUS_LINE.match(line.strip())
            if match is None:
                continue
            stamp = datetime.strptime(match.group(1), _STATUS_FORMAT)
            text = match.group(2).strip()
            change = _EXEROOT_CHANGE.search(text)
            if change is not None:
                exeroot = change.group(1)
            elif text == 'case.build starting':
                started = stamp
            elif text == 'case.build success' and started is not None:
                builds.append(Build(started, stamp, exeroot))
                started = None
            elif text.startswith('case.run starting'):
                job_id = text.split()[-1]
                job_starts[job_id] = stamp
    return builds, job_starts


def job_build_commits(case, job_ids):
    """
    The commit of the build each job ran, from the case's ``CaseStatus``
    and the copy of each build's ``GIT_LOG`` that CIME stamps with a time
    between the build's start and its success

    A case made with ``create_clone --keepexe`` runs the build of the case
    it was cloned from, which its ``README.case`` records.  Where the case's
    own ``CaseStatus`` has no build before a job, the build is the one in
    the ``CaseStatus`` of that case, followed through a chain of clones.

    Parameters
    ----------
    case : polaris.e3sm.analysis.case.E3smCase
        The case

    job_ids : list of str
        The jobs, by their Slurm job IDs

    Returns
    -------
    commits : dict of str to str
        The commit of each job's build

    Raises
    ------
    ValueError
        If ``CaseStatus`` has no start of a job or no build before it, a
        clone's record of its build can't be used, or the build directories
        don't have exactly one ``GIT_LOG`` stamped during the build
    """
    builds, job_starts = read_case_status(case.case_dir)
    commits = dict()
    for job_id in job_ids:
        if job_id not in job_starts:
            raise ValueError(
                f'{case.case_dir}/CaseStatus records no start of job '
                f'{job_id}, so the build it ran is unknown.'
            )
        build, build_case = _last_build(
            case, builds, job_starts[job_id], job_id
        )
        dirs = (
            [build.exeroot]
            if build.exeroot
            else _build_dirs(
                build_case, read_case_status(build_case.case_dir)[0]
            )
        )
        paths = _git_logs(dirs, build)
        if len(paths) != 1:
            found = f': {", ".join(paths)}' if paths else ''
            raise ValueError(
                f'Found {len(paths)} copies of GIT_LOG, not 1, in the build '
                f'directories of {build_case.case_dir} stamped between the '
                f'start of the build that job {job_id} ran, at '
                f'{build.started}, and its success, at {build.finished} '
                f'(searched {", ".join(dirs)}){found}.'
            )
        with open(paths[0], encoding='utf-8') as git_log:
            commits[job_id] = git_log.readline().split()[0]
    return commits


def keepexe_clone_source(case_dir):
    """
    The case a case was cloned from with ``create_clone --keepexe``, from
    the command its ``README.case`` records

    Parameters
    ----------
    case_dir : str
        The case directory

    Returns
    -------
    source_dir : str or None
        The case directory it was cloned from, or None if ``README.case``
        records no ``create_clone``

    Raises
    ------
    ValueError
        If the ``create_clone`` command can't be read, wasn't given
        ``--keepexe`` or names the case it cloned by a relative path
    """
    filename = os.path.join(case_dir, 'README.case')
    if not os.path.isfile(filename):
        return None
    parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    parser.add_argument('--clone', '-clone', dest='clone')
    parser.add_argument('--keepexe', '-keepexe', action='store_true')
    with open(filename, encoding='utf-8') as readme:
        for line in readme:
            if _CLONE_README_MARKER in line:
                break
            match = _STATUS_LINE.match(line.strip())
            if match is None or 'create_clone' not in match.group(2):
                continue
            text = match.group(2)
            try:
                words = shlex.split(text)
            except ValueError as error:
                raise ValueError(
                    f'Could not read the create_clone command in '
                    f'{filename}: {line.strip()!r} ({error}).'
                ) from error
            commands = [
                index
                for index, word in enumerate(words)
                if os.path.basename(word) == 'create_clone'
            ]
            if not commands:
                continue
            args, _ = parser.parse_known_args(words[commands[0] + 1 :])
            if args.clone is None or not os.path.isabs(args.clone):
                raise ValueError(
                    f'The create_clone command in {filename} names no case '
                    f'it cloned by an absolute path: {line.strip()!r}.'
                )
            if not args.keepexe:
                raise ValueError(
                    f'The create_clone command in {filename} has no '
                    f'--keepexe, so the case has builds of its own: '
                    f'{line.strip()!r}.'
                )
            return os.path.normpath(args.clone)
    return None


def option_in_registry(srcroot, commit, option):
    """
    Whether MPAS-Ocean's Registry files in E3SM's source at a commit define
    a namelist option

    Parameters
    ----------
    srcroot : str
        E3SM's source, a git repository

    commit : str
        The commit

    option : str
        The namelist option, such as ``config_density0``

    Returns
    -------
    defined : bool
        Whether an ``nml_option`` of that name is defined

    Raises
    ------
    ValueError
        If the source can't be searched at the commit
    """
    result = subprocess.run(
        [
            'git',
            '-C',
            srcroot,
            'grep',
            '-q',
            '-E',
            f'nml_option[[:space:]]+name="{option}"',
            commit,
            '--',
            _OCEAN_SOURCE,
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode not in (0, 1):
        raise ValueError(
            f'Could not search the Registry files in {_OCEAN_SOURCE} at '
            f'commit {commit} in {srcroot}: {result.stderr.strip()}'
        )
    return result.returncode == 0


def _last_build(case, builds, start, job_id):
    """
    The last build that finished before a job started, and the case whose
    ``CaseStatus`` records it: the case's own, or that of the case it was
    cloned from with ``--keepexe``
    """
    before = [build for build in builds if build.finished <= start]
    if before:
        return before[-1], case
    source_dir = keepexe_clone_source(case.case_dir)
    if source_dir is None:
        raise ValueError(
            f'{case.case_dir}/CaseStatus records no successful build before '
            f'job {job_id}, and its README.case records no case it was '
            f'cloned from with --keepexe.'
        )
    if case.get_value('BUILD_COMPLETE').upper() != 'TRUE':
        raise ValueError(
            f'{case.case_dir} was cloned from {source_dir} with --keepexe, '
            f'but its BUILD_COMPLETE is not TRUE.'
        )
    try:
        source = E3smCase(source_dir)
    except FileNotFoundError as error:
        raise ValueError(
            f'{case.case_dir} was cloned from {source_dir} with --keepexe, '
            f'which is not a case directory, so the build job {job_id} ran '
            f'is unknown.'
        ) from error
    exeroot = case.get_value('EXEROOT')
    source_exeroot = source.get_value('EXEROOT')
    if os.path.normpath(exeroot) != os.path.normpath(source_exeroot):
        raise ValueError(
            f'{case.case_dir} was cloned from {source_dir} with --keepexe, '
            f'but their build directories differ: {exeroot} and '
            f'{source_exeroot}.'
        )
    source_builds, _ = read_case_status(source.case_dir)
    return _last_build(source, source_builds, start, job_id)


def _git_logs(dirs, build):
    """
    The copies of ``GIT_LOG`` in the build directories that CIME stamped
    between the start of a build and its success: it logs the start before
    it takes the stamp
    """
    paths = set()
    for directory in dirs:
        for path in glob.glob(os.path.join(directory, 'GIT_LOG.*')):
            stamp = os.path.basename(path)[len('GIT_LOG.') :]
            try:
                time = datetime.strptime(stamp, _GIT_LOG_FORMAT)
            except ValueError:
                continue
            if build.started <= time <= build.finished:
                paths.add(os.path.realpath(path))
    return sorted(paths)


def _build_dirs(case, builds):
    """
    The directories a case's builds may have been in: a build directory
    before the case's first recorded change is CIME's default, and the
    case's own is the latest
    """
    dirs = [case.get_value('EXEROOT')] + [
        build.exeroot for build in builds if build.exeroot is not None
    ]
    try:
        dirs.append(
            os.path.join(
                case.get_value('CIME_OUTPUT_ROOT'),
                case.get_value('CASE'),
                'bld',
            )
        )
    except KeyError:
        pass
    return dirs


def pcd_constant_at(srcroot, commit, name):
    """
    A constant of the Physical Constants Dictionary in E3SM's source at a
    commit

    Parameters
    ----------
    srcroot : str
        E3SM's source, a git repository

    commit : str
        The commit

    name : str
        The constant, such as ``seawater_density_reference``

    Returns
    -------
    value : float
        The constant's value

    Raises
    ------
    ValueError
        If the commit isn't in the repository, has no ``share/pcd.yaml`` or
        its dictionary has no such constant
    """
    filename = 'share/pcd.yaml'
    result = subprocess.run(
        ['git', '-C', srcroot, 'show', f'{commit}:{filename}'],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise ValueError(
            f'Could not read {filename} at commit {commit} in {srcroot}: '
            f'{result.stderr.strip()}'
        )
    pcd = YAML(typ='safe').load(result.stdout)
    for constant_set in pcd['physical_constants_dictionary']['set']:
        for entry in next(iter(constant_set.values()))['entries']:
            if entry['name'] == name:
                return float(entry['value'])
    raise ValueError(
        f'{filename} at commit {commit} in {srcroot} has no constant {name}.'
    )


def job_namelist_value(
    option,
    pcd_name,
    case,
    job_ids,
    saved_namelists,
    case_namelist,
):
    """
    The value of a namelist option every job of an E3SM run ran with, or of
    the constant of the Physical Constants Dictionary that replaced it

    For each job: the option in the namelist saved for the job or, for a
    job without one, in the case's current namelist, which the job is taken
    to have run with.  Where that namelist has no such option, the constant
    in E3SM's source at the commit of the build the job ran, if MPAS-Ocean's
    Registry there defines no such option.  Every job must have the same
    value.

    Parameters
    ----------
    option : str
        The namelist option, such as ``config_density0``

    pcd_name : str
        The constant that replaced it, such as
        ``seawater_density_reference``

    case : polaris.e3sm.analysis.case.E3smCase
        The case

    job_ids : list of str
        The jobs, by their Slurm job IDs

    saved_namelists : dict of str to str
        The namelist saved for each job that has one

    case_namelist : str
        The case's current namelist

    Returns
    -------
    found : polaris.e3sm.analysis.builds.NamelistValue
        The value and where it came from

    Raises
    ------
    ValueError
        If a job's value can't be found, or the jobs' values differ
    """
    values = dict()
    namelists = dict()
    missing = []
    for job_id in job_ids:
        if job_id in saved_namelists:
            namelists[job_id] = saved_namelists[job_id]
            source = 'the saved namelists'
        else:
            namelists[job_id] = case_namelist
            source = f"the case's namelist {case_namelist}"
        try:
            values[job_id] = (
                fortran_float(namelist_option(namelists[job_id], option)),
                source,
            )
        except KeyError:
            missing.append(job_id)
    if missing:
        commits = job_build_commits(case, missing)
        # CIME's SRCROOT may be relative to CIME, such as <source>/cime/..
        srcroot = os.path.realpath(case.get_value('SRCROOT'))
        for job_id in missing:
            commit = commits[job_id]
            if option_in_registry(srcroot, commit, option):
                raise ValueError(
                    f'The namelist {namelists[job_id]} of job {job_id} has no '
                    f"{option}, but MPAS-Ocean's Registry at {commit} in "
                    f'{srcroot}, the build the job ran, defines it, so the '
                    f'value the job ran with is unknown.'
                )
            values[job_id] = (
                pcd_constant_at(srcroot, commit, pcd_name),
                f'{pcd_name} in share/pcd.yaml at {commit[:10]} in {srcroot}',
            )
    distinct = {value for value, _ in values.values()}
    if len(distinct) > 1:
        sources = '; '.join(
            f'job {job_id}: {value:g} from {source}'
            for job_id, (value, source) in values.items()
        )
        raise ValueError(
            f'The jobs analyzed ran with different {option}: {sources}.'
        )
    if not distinct:
        raise ValueError(f'No job is analyzed, so {option} is unknown.')
    by_source: dict = dict()
    for job_id, (_, source) in values.items():
        by_source.setdefault(source, []).append(job_id)
    return NamelistValue(distinct.pop(), by_source)


def describe_namelist_value(option, found):
    """
    A line for a log saying a namelist option's value and where it came
    from: with one source, the job count; with more, the jobs of each

    Parameters
    ----------
    option : str
        The namelist option

    found : polaris.e3sm.analysis.builds.NamelistValue
        Its value and sources

    Returns
    -------
    line : str
        The line
    """
    if len(found.sources) == 1:
        source, jobs = next(iter(found.sources.items()))
        count = f'{len(jobs)} job' + ('' if len(jobs) == 1 else 's')
        return f'{option} = {found.value:g}, from {source} ({count}).'
    parts = '; '.join(
        f'from {source} (jobs {", ".join(jobs)})'
        for source, jobs in found.sources.items()
    )
    return f'{option} = {found.value:g}: {parts}.'


def fortran_float(value):
    """A Fortran real from a namelist, such as ``1026.0d0``, as a float"""
    return float(str(value).strip().strip('\'"').lower().replace('d', 'e'))
