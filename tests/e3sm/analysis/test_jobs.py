import gzip
from datetime import datetime

from polaris.e3sm.analysis.calendar import month_start_days
from polaris.e3sm.analysis.jobs import Job, job_running_at, read_jobs

YEAR = 365.0


def _cpl_log(path, restart_date, stamps, compress=True):
    """A coupler log that reads a restart, if given, and stamps dates"""
    lines = ['(seq_infodata_Init)  read rpointer file rpointer.drv']
    if restart_date is not None:
        lines.append(
            '(seq_infodata_Init)  restart file from rpointer= '
            f'case.cpl.r.{restart_date}-00000.nc'
        )
    for stamp in stamps:
        lines.append(
            f' tStamp_write: model date =   {stamp}       0 wall clock = '
            '2026-12-07 11:23:34 avg dt =    53.12 dt =    53.12'
        )
    text = '\n'.join(lines) + '\n'
    if compress:
        with gzip.open(path, 'wt') as log:
            log.write(text)
    else:
        path.write_text(text)
    return str(path)


def test_jobs_start_at_the_restart_they_read(tmp_path):
    """The first job reads no restart and starts with the case; the next
    starts at its restart and ends at its last stamp, in a log not yet
    compressed"""
    logs = [
        _cpl_log(tmp_path / 'cpl.log.11.261207-112221.gz', None, ['01020101']),
        _cpl_log(
            tmp_path / 'cpl.log.12.261207-171119',
            '0102-01-01',
            ['01020102', '01030622'],
            compress=False,
        ),
    ]

    jobs = read_jobs(logs, case_start=100 * YEAR)

    assert jobs == [
        Job(
            '11',
            100 * YEAR,
            101 * YEAR,
            datetime(2026, 12, 7, 11, 22, 21).astimezone(),
        ),
        Job(
            '12',
            101 * YEAR,
            month_start_days(103, 6) + 21.0,
            datetime(2026, 12, 7, 17, 11, 19).astimezone(),
        ),
    ]
    assert job_running_at(jobs, 100 * YEAR) is jobs[0]
    assert job_running_at(jobs, 101 * YEAR) is jobs[1]
    assert job_running_at(jobs, 110 * YEAR) is None
