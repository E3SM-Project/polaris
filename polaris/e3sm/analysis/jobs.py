"""
The jobs of an E3SM run, read from their logs, and the records of a stream
that a job writes at its start with values that are wrong or that it erases

A job of an E3SM run starts from the restart the coupler reads, or from the
case's start, and its logs are named for its LID: its Slurm job ID and the
time it started, ``<job ID>.<yymmdd-HHMMSS>``.  A stream whose
clobber mode is ``truncate`` erases the record the previous job wrote at the
time a job starts, and, if the stream writes on startup, replaces it with a
record whose fluxes have not been computed.  A stream that overwrites keeps
the previous job's record unless it writes on startup.
"""

import gzip
import os
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from polaris.e3sm.analysis.calendar import month_start_days

#: The restart the coupler reads at the start of a job
_RESTART_READ = re.compile(
    r'restart file from rpointer=\s*\S+\.cpl\.r\.'
    r'(\d+)-(\d+)-(\d+)-(\d+)\.nc'
)

#: The model date and seconds the coupler stamps as a job runs, and the
#: wall clock when it did
_TIME_STAMP = re.compile(
    r'tStamp_write: model date =\s*(\d+)\s+(\d+)'
    r'(?:\s+wall clock =\s*(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d))?'
)

#: A stream a model's log describes, and the lines that follow
_STREAM = re.compile(r'-----\s+found stream "(\w+)" in \S+\s+-----')
_CLOBBER = re.compile(r'clobber mode:\s*(\w+)')

#: The clobber modes that erase a stream's file when a job opens it
ERASING_MODES = ('truncate', 'replace_files')


@dataclass
class Job:
    """
    One job of an E3SM run

    Attributes
    ----------
    job_id : str
        The Slurm job ID in the names of the job's logs

    start : float
        The model time the job starts at, in days since 0001-01-01

    end : float
        The last model time the coupler stamped, in days since 0001-01-01

    wall_start : datetime.datetime
        When the job started, in the machine's time zone, from its LID

    wall_end : datetime.datetime or None
        The wall clock of the coupler's last stamp, in the machine's time
        zone, or None if no stamp has one
    """

    job_id: str
    start: float
    end: float
    wall_start: datetime
    wall_end: Optional[datetime] = None


def log_job_id(filename):
    """
    Get the job ID in the name of a log, such as ``1342817`` in
    ``cpl.log.1342817.261207-171119.gz``

    Parameters
    ----------
    filename : str
        The log

    Returns
    -------
    job_id : str
        The job ID
    """
    return os.path.basename(filename).split('.')[2]


def log_wall_start(filename):
    """
    Get when a job started from the LID in the name of its log, such as
    2026-12-07 17:11:19 in ``cpl.log.1342817.261207-171119``

    Parameters
    ----------
    filename : str
        The log

    Returns
    -------
    wall_start : datetime.datetime
        The time, in the machine's time zone
    """
    stamp = os.path.basename(filename).split('.')[3]
    return datetime.strptime(stamp, '%y%m%d-%H%M%S').astimezone()


def read_jobs(cpl_logs, case_start):
    """
    Read the jobs of an E3SM run from its coupler logs

    Parameters
    ----------
    cpl_logs : list of str
        The coupler logs, in the order the jobs ran

    case_start : float
        The model time the case starts at, in days since 0001-01-01, where
        a job starts that reads no restart

    Returns
    -------
    jobs : list of Job
        The jobs, in the order they ran
    """
    jobs = []
    for filename in cpl_logs:
        start = case_start
        end = None
        wall_end = None
        for line in _read_lines(filename):
            match = _RESTART_READ.search(line)
            if match is not None:
                year, month, day, seconds = (int(g) for g in match.groups())
                start = _days(year, month, day, seconds)
                continue
            match = _TIME_STAMP.search(line)
            if match is not None:
                date, seconds = (int(g) for g in match.groups()[:2])
                end = _days(
                    date // 10000, (date // 100) % 100, date % 100, seconds
                )
                if match.group(3) is not None:
                    wall_end = _wall_clock(match.group(3))
        jobs.append(
            Job(
                job_id=log_job_id(filename),
                start=start,
                end=start if end is None else end,
                wall_start=log_wall_start(filename),
                wall_end=wall_end,
            )
        )
    return jobs


def job_running_at(jobs, day):
    """
    Get the job that last ran through a model time

    Parameters
    ----------
    jobs : list of Job
        The jobs, in the order they ran

    day : float
        The model time, in days since 0001-01-01

    Returns
    -------
    job : Job or None
        The last job that started at or before the time and ran past it,
        or None if no job did
    """
    running = [job for job in jobs if job.start <= day < job.end]
    return running[-1] if running else None


def job_reaching(jobs, day):
    """
    Get the job that last ran up to a model time from before it, and so
    computed the state and fluxes at that time

    Parameters
    ----------
    jobs : list of Job
        The jobs, in the order they ran

    day : float
        The model time, in days since 0001-01-01

    Returns
    -------
    job : Job or None
        The last job that started before the time and ran to it or past
        it, or None if no job did
    """
    reaching = [
        job for job in jobs if job.start < day - 1e-6 and job.end >= day - 1e-6
    ]
    return reaching[-1] if reaching else None


def wall_time_at(cpl_log, day):
    """
    Get when a job's model time reached a time, from the wall clock the
    coupler stamps

    Parameters
    ----------
    cpl_log : str
        The job's coupler log

    day : float
        The model time, in days since 0001-01-01

    Returns
    -------
    wall_time : datetime.datetime or None
        The wall clock of the first stamp at or after the time, in the
        machine's time zone, or None if the job didn't reach it
    """
    for line in _read_lines(cpl_log):
        match = _TIME_STAMP.search(line)
        if match is None or match.group(3) is None:
            continue
        date, seconds = int(match.group(1)), int(match.group(2))
        stamped = _days(
            date // 10000, (date // 100) % 100, date % 100, seconds
        )
        if stamped >= day - 1e-6:
            return _wall_clock(match.group(3))
    return None


def read_clobber_modes(model_logs, stream_name):
    """
    Read a stream's clobber mode in each job from the model's logs

    Parameters
    ----------
    model_logs : list of str
        The model's logs, such as ``ocn.log.*``

    stream_name : str
        The stream, such as ``globalStatsOutput``

    Returns
    -------
    modes : dict of str to str
        The clobber mode by job ID, for the jobs whose log describes the
        stream
    """
    modes = dict()
    for filename in model_logs:
        in_stream = False
        for line in _read_lines(filename):
            match = _STREAM.search(line)
            if match is not None:
                in_stream = match.group(1) == stream_name
                continue
            if in_stream:
                match = _CLOBBER.search(line)
                if match is not None:
                    modes[log_job_id(filename)] = match.group(1)
                    break
    return modes


def read_namelist_flag(filename, option):
    """
    Read a logical option from a namelist or a log that prints one

    Parameters
    ----------
    filename : str
        The namelist or log

    option : str
        The option, matched without regard to case

    Returns
    -------
    value : bool or None
        The option's value, or None if the file doesn't give it
    """
    pattern = re.compile(
        rf'^\s*{re.escape(option)}\s*=\s*\.?(true|false|t|f)\.?',
        re.IGNORECASE,
    )
    for line in _read_lines(filename):
        match = pattern.search(line)
        if match is not None:
            return match.group(1).lower() in ('true', 't')
    return None


def startup_record_days(
    jobs, modes, writes_on_startup, stream_name, start=None, end=None
):
    """
    Get the times of the records of a stream that a job left wrong or
    erased at its start

    A record at a job's start is wrong or missing if the job erased the
    stream's file there, or if it overwrites and writes on startup, unless
    a later job ran through that time and wrote the record again.

    Parameters
    ----------
    jobs : list of Job
        The jobs, in the order they ran

    modes : dict of str to str
        The stream's clobber mode by job ID

    writes_on_startup : dict of str to bool
        Whether the stream writes on startup by job ID, for the jobs known

    stream_name : str
        The stream, for messages

    start, end : float, optional
        The period, in days since 0001-01-01, outside which job starts are
        left out

    Returns
    -------
    days : list of float
        The times, in days since 0001-01-01, in order

    Raises
    ------
    ValueError
        If a job's clobber mode isn't known, or a job overwrites and
        whether it writes on startup isn't known
    """
    days = set()
    for index, job in enumerate(jobs):
        rewritten = any(
            later.start < job.start <= later.end for later in jobs[index + 1 :]
        )
        outside = (start is not None and job.start < start) or (
            end is not None and job.start > end
        )
        if rewritten or outside:
            continue
        if job.job_id not in modes:
            raise ValueError(
                f'The log of job {job.job_id} does not give the clobber '
                f'mode of {stream_name}, so its record at the job start '
                f'cannot be checked.'
            )
        mode = modes[job.job_id]
        if mode in ERASING_MODES:
            days.add(job.start)
        elif mode == 'overwrite':
            if job.job_id not in writes_on_startup:
                raise ValueError(
                    f'Job {job.job_id} overwrites {stream_name}, but no '
                    f'namelist of that job says whether it writes on '
                    f"startup, which would replace the previous job's "
                    f'record at the job start.'
                )
            if writes_on_startup[job.job_id]:
                days.add(job.start)
        else:
            raise ValueError(
                f'Job {job.job_id} writes {stream_name} with clobber mode '
                f'{mode}, whose records at a job start are not known.'
            )
    return sorted(days)


def check_jobs_cover(jobs, start, end):
    """
    Check that the jobs ran through a period, so that every job start in it
    is known

    Parameters
    ----------
    jobs : list of Job
        The jobs

    start, end : float
        The period, in days since 0001-01-01

    Raises
    ------
    ValueError
        If part of the period is in no job
    """
    covered = start
    for job in sorted(jobs, key=lambda job: job.start):
        if job.start > covered:
            break
        covered = max(covered, job.end)
    if covered < end:
        raise ValueError(
            f'The coupler logs cover the run only through day {covered:g} '
            f'of the period from day {start:g} to {end:g}, so the job '
            f'starts after it are not known.  Are logs missing?'
        )


def _days(year, month, day, seconds):
    """A date as days since 0001-01-01"""
    return month_start_days(year, month) + (day - 1) + seconds / 86400.0


def _wall_clock(stamp):
    """A wall clock the coupler stamps, in the machine's time zone"""
    return datetime.strptime(stamp, '%Y-%m-%d %H:%M:%S').astimezone()


def _read_lines(filename):
    """The lines of a log, compressed or not"""
    opener = gzip.open if filename.endswith('.gz') else open
    with opener(filename, 'rt', errors='replace') as log:
        return log.readlines()
