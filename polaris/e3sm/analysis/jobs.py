"""
The jobs of an E3SM run, read from their logs

A job of an E3SM run starts from the restart the coupler reads, or from the
case's start, and its logs are named for its LID: its Slurm job ID and the
time it started, ``<job ID>.<yymmdd-HHMMSS>``.
"""

import gzip
import os
import re
from dataclasses import dataclass
from datetime import datetime

from polaris.e3sm.analysis.calendar import month_start_days

#: The restart the coupler reads at the start of a job
_RESTART_READ = re.compile(
    r'restart file from rpointer=\s*\S+\.cpl\.r\.'
    r'(\d+)-(\d+)-(\d+)-(\d+)\.nc'
)

#: The model date and seconds the coupler stamps as a job runs
_TIME_STAMP = re.compile(r'tStamp_write: model date =\s*(\d+)\s+(\d+)')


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
    """

    job_id: str
    start: float
    end: float
    wall_start: datetime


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
        for line in _read_lines(filename):
            match = _RESTART_READ.search(line)
            if match is not None:
                year, month, day, seconds = (int(g) for g in match.groups())
                start = _days(year, month, day, seconds)
                continue
            match = _TIME_STAMP.search(line)
            if match is not None:
                date, seconds = (int(g) for g in match.groups())
                end = _days(
                    date // 10000, (date // 100) % 100, date % 100, seconds
                )
        jobs.append(
            Job(
                job_id=log_job_id(filename),
                start=start,
                end=start if end is None else end,
                wall_start=log_wall_start(filename),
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


def _days(year, month, day, seconds):
    """A date as days since 0001-01-01"""
    return month_start_days(year, month) + (day - 1) + seconds / 86400.0


def _read_lines(filename):
    """The lines of a log, compressed or not"""
    opener = gzip.open if filename.endswith('.gz') else open
    with opener(filename, 'rt', errors='replace') as log:
        return log.readlines()
