import gzip
from datetime import datetime

import pytest

from polaris.e3sm.analysis.calendar import month_start_days
from polaris.e3sm.analysis.jobs import (
    Job,
    check_jobs_cover,
    job_reaching,
    job_running_at,
    read_clobber_modes,
    read_jobs,
    read_namelist_flag,
    startup_record_days,
    wall_time_at,
)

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
            datetime(2026, 12, 7, 11, 23, 34).astimezone(),
        ),
        Job(
            '12',
            101 * YEAR,
            month_start_days(103, 6) + 21.0,
            datetime(2026, 12, 7, 17, 11, 19).astimezone(),
            datetime(2026, 12, 7, 11, 23, 34).astimezone(),
        ),
    ]
    assert job_running_at(jobs, 100 * YEAR) is jobs[0]
    assert job_running_at(jobs, 101 * YEAR) is jobs[1]
    assert job_running_at(jobs, 110 * YEAR) is None
    # the job that computed a time ran up to it from before it, so the
    # first time of a job is the previous job's
    assert job_reaching(jobs, 100 * YEAR) is None
    assert job_reaching(jobs, 101 * YEAR) is jobs[0]
    assert job_reaching(jobs, 101 * YEAR + 1.0) is jobs[1]
    assert job_reaching(jobs, 110 * YEAR) is None
    # the wall clock of the first stamp at or after a time
    assert wall_time_at(logs[1], 101 * YEAR + 0.5) == (
        datetime(2026, 12, 7, 11, 23, 34).astimezone()
    )
    assert wall_time_at(logs[1], 110 * YEAR) is None


def test_clobber_modes_and_flags_come_from_each_job_s_files(tmp_path):
    log = tmp_path / 'ocn.log.12.261207-171119'
    log.write_text(
        ' -----  found stream "restart" in streams.ocean  -----\n'
        '         clobber mode:       overwrite\n'
        '\n'
        ' -----  found stream "globalStatsOutput" in streams.ocean  -----\n'
        '         filename interval:  00-01-00_00:00:00\n'
        '         clobber mode:       truncate\n'
    )
    namelist = tmp_path / 'mpaso_in.12'
    namelist.write_text(' config_am_globalstats_write_on_startup = .false.\n')

    assert read_clobber_modes([str(log)], 'globalStatsOutput') == {
        '12': 'truncate'
    }
    assert (
        read_namelist_flag(
            str(namelist), 'config_AM_globalStats_write_on_startup'
        )
        is False
    )
    assert read_namelist_flag(str(log), 'config_am_other') is None


def test_a_job_start_is_bad_unless_a_later_job_ran_through_it():
    """A job that erases the stream's file leaves its start bad; a later
    job that ran through that start wrote the record again; a job that
    overwrites without writing on startup keeps the record"""
    jobs = [
        _job('1', 0.0, 2 * YEAR),
        # failed, then run through again by job 4
        _job('2', 2 * YEAR, 2 * YEAR + 100.0),
        _job('3', 0.0, 0.0),
        _job('4', 0.0, 4 * YEAR),
        _job('5', 4 * YEAR, 6 * YEAR),
        _job('6', 6 * YEAR, 8 * YEAR),
    ]
    modes = {job.job_id: 'truncate' for job in jobs}
    modes['6'] = 'overwrite'

    days = startup_record_days(jobs, modes, {'6': False}, 'globalStats')

    assert days == [0.0, 4 * YEAR]


def test_a_job_that_overwrites_and_writes_on_startup_is_bad():
    jobs = [_job('1', 0.0, YEAR), _job('2', YEAR, 2 * YEAR)]
    modes = {'1': 'overwrite', '2': 'overwrite'}

    days = startup_record_days(
        jobs, modes, {'1': False, '2': True}, 'globalStats'
    )

    assert days == [YEAR]


def test_overwriting_without_a_namelist_of_the_job_is_an_error():
    """Whether the job wrote on startup can't be assumed"""
    jobs = [_job('1', 0.0, YEAR), _job('2', YEAR, 2 * YEAR)]
    modes = {'1': 'truncate', '2': 'overwrite'}

    with pytest.raises(ValueError, match='no namelist of that job'):
        startup_record_days(jobs, modes, {}, 'globalStats')
    # a job start outside the period analyzed isn't checked
    assert startup_record_days(
        jobs, modes, {}, 'globalStats', start=0.0, end=0.5 * YEAR
    ) == [0.0]


def test_a_job_without_its_clobber_mode_is_an_error():
    with pytest.raises(ValueError, match='does not give the clobber mode'):
        startup_record_days([_job('1', 0.0, YEAR)], {}, {}, 'globalStats')


def test_logs_that_leave_a_gap_are_an_error():
    jobs = [_job('1', 0.0, YEAR), _job('3', 2 * YEAR, 3 * YEAR)]

    check_jobs_cover(jobs, 0.0, YEAR)
    with pytest.raises(ValueError, match='Are logs missing'):
        check_jobs_cover(jobs, 0.0, 3 * YEAR)


def _job(job_id, start, end):
    """A job whose wall-clock start doesn't matter"""
    return Job(job_id, start, end, datetime(2026, 12, 7).astimezone())
