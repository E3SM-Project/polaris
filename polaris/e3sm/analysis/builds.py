import os
import re
import subprocess
from dataclasses import dataclass
from datetime import datetime

from ruamel.yaml import YAML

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

#: The format of the time stamp CIME appends to the copy of a build's
#: ``GIT_LOG``, the time the build started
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
    and the copy of each build's ``GIT_LOG`` that CIME names with the time
    the build started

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
        If ``CaseStatus`` has no start of a job or no build before it, or
        no build directory has the build's ``GIT_LOG``
    """
    builds, job_starts = read_case_status(case.case_dir)
    # a build directory before the case's first recorded change is CIME's
    # default, and the case's own is the latest
    candidates = [case.get_value('EXEROOT')] + [
        build.exeroot for build in builds if build.exeroot is not None
    ]
    try:
        candidates.append(
            os.path.join(
                case.get_value('CIME_OUTPUT_ROOT'),
                case.get_value('CASE'),
                'bld',
            )
        )
    except KeyError:
        pass
    commits = dict()
    for job_id in job_ids:
        if job_id not in job_starts:
            raise ValueError(
                f'{case.case_dir}/CaseStatus records no start of job '
                f'{job_id}, so the build it ran is unknown.'
            )
        before = [
            build for build in builds if build.finished <= job_starts[job_id]
        ]
        if not before:
            raise ValueError(
                f'{case.case_dir}/CaseStatus records no successful build '
                f'before job {job_id}.'
            )
        build = before[-1]
        name = f'GIT_LOG.{build.started.strftime(_GIT_LOG_FORMAT)}'
        dirs = [build.exeroot] if build.exeroot else candidates
        paths = [
            os.path.join(directory, name)
            for directory in dirs
            if os.path.isfile(os.path.join(directory, name))
        ]
        if not paths:
            raise ValueError(
                f'No build directory of {case.case_dir} has {name}, the '
                f'record of the build that job {job_id} ran (searched '
                f'{", ".join(dirs)}).'
            )
        with open(paths[0], encoding='utf-8') as git_log:
            commits[job_id] = git_log.readline().split()[0]
    return commits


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

    For each job: the option in the namelist saved for the job; where that
    namelist has no such option, the constant in E3SM's source at the
    commit of the build the job ran; and for a job without a saved namelist,
    the option in the case's current namelist, which the job is taken to
    have run with.  Every job must have the same value.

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
    commits = None
    for job_id in job_ids:
        if job_id in saved_namelists:
            filename = saved_namelists[job_id]
            try:
                values[job_id] = (
                    fortran_float(namelist_option(filename, option)),
                    'the saved namelists',
                )
                continue
            except KeyError:
                pass
            if commits is None:
                commits = job_build_commits(
                    case,
                    [job for job in job_ids if job in saved_namelists],
                )
            srcroot = case.get_value('SRCROOT')
            commit = commits[job_id]
            values[job_id] = (
                pcd_constant_at(srcroot, commit, pcd_name),
                f'{pcd_name} in share/pcd.yaml at {commit} in {srcroot}',
            )
            continue
        try:
            values[job_id] = (
                fortran_float(namelist_option(case_namelist, option)),
                f"the case's namelist {case_namelist}",
            )
        except KeyError as error:
            raise ValueError(
                f"Job {job_id} has no saved namelist, and the case's "
                f'namelist {case_namelist} has no {option}, so the value '
                f'the job ran with is unknown.'
            ) from error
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
