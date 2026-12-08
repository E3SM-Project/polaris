import logging
import os
from datetime import datetime
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
import xarray as xr

from polaris.e3sm.analysis.calendar import month_start_days, xtime_to_days
from polaris.e3sm.analysis.jobs import Job
from polaris.tasks.e3sm.analysis.misomip.diagnostics import (
    RunDiagnostics,
    file_span,
    records_between,
    select_records,
    subset_files,
)

YEARLY = '0001-00-00_00:00:00'
MONTHLY = '0000-01-00_00:00:00'


def _history(path, months, thickness=None, written=None):
    """A file of MALI's history with records at the starts of months, given
    as (year, month), last changed at a wall-clock time"""
    xtime = [f'{year:04d}-{month:02d}-01_00:00:00' for year, month in months]
    if thickness is None:
        thickness = np.arange(len(months), dtype=float)
    ds = xr.Dataset()
    ds['xtime'] = ('Time', np.array(xtime, dtype='S64'))
    ds['thickness'] = (
        ('Time', 'nCells'),
        np.repeat(np.asarray(thickness, dtype=float)[:, None], 3, axis=1),
    )
    ds.to_netcdf(path)
    if written is not None:
        stamp = written.timestamp()
        os.utime(path, (stamp, stamp))
    return str(path)


def _wall(hour):
    """A wall-clock time on 2026-12-08"""
    return datetime(2026, 12, 8, hour).astimezone()


def _months(first, count):
    """The (year, month) of count months from the first"""
    year, month = first
    months = []
    for _ in range(count):
        months.append((year, month))
        year, month = (year, month + 1) if month < 12 else (year + 1, 1)
    return months


#: Two jobs: the first from 0050-01-01 to 0050-07-01, the second from there
#: to 0051-07-01
JOBS = [
    Job(
        '1',
        month_start_days(50, 1),
        month_start_days(50, 7),
        _wall(1),
        _wall(2),
    ),
    Job(
        '2',
        month_start_days(50, 7),
        month_start_days(51, 7),
        _wall(3),
        _wall(4),
    ),
]


def test_a_file_s_name_and_interval_give_its_times():
    """A file's span starts at the date in its name and lasts its
    stream's filename_interval, crossing years if the name is mid-year"""
    start, end = file_span('run.mali.hist.0050-07-01_00000.nc', YEARLY)
    assert (start, end) == (month_start_days(50, 7), month_start_days(51, 7))
    start, end = file_span(
        'run.mali.hist.am.globalStats.0050-12-01.nc', MONTHLY
    )
    assert (start, end) == (month_start_days(50, 12), month_start_days(51, 1))
    _, end = file_span('run.mali.hist.0050-01-01_00000.nc', 'none')
    assert end == np.inf


def test_files_that_neither_overlap_nor_cross_a_year_are_not_read(tmp_path):
    """Files named for the start of each year are assigned to their years
    by name, without being opened"""
    names = [
        str(tmp_path / 'run.mali.hist.0050-01-01_00000.nc'),
        str(tmp_path / 'run.mali.hist.0051-01-01_00000.nc'),
    ]

    records, resolved = select_records(names, YEARLY, JOBS)

    assert resolved == 0
    assert all(record.days is None for record in records)
    assert records_between(
        records, month_start_days(50, 1), month_start_days(51, 1)
    ) == [(names[0], None)]


def test_a_job_started_mid_year_splits_its_file_between_years(tmp_path):
    """The second job starts on 0050-07-01 and names its file for that
    date, so its records go to two years, and its record on startup is
    left out for the first job's"""
    first = _history(
        tmp_path / 'run.mali.hist.0050-01-01_00000.nc',
        _months((50, 1), 7),
        written=_wall(2),
    )
    second = _history(
        tmp_path / 'run.mali.hist.0050-07-01_00000.nc',
        _months((50, 7), 12),
        thickness=100.0 + np.arange(12),
        written=_wall(4),
    )

    records, resolved = select_records([second, first], YEARLY, JOBS)

    assert resolved == 1
    year_50 = records_between(
        records, month_start_days(50, 1), month_start_days(51, 1)
    )
    assert year_50[0] == (first, None)
    assert year_50[1][0] == second
    np.testing.assert_array_equal(year_50[1][1], np.arange(1, 6))
    year_51 = records_between(
        records, month_start_days(51, 1), month_start_days(52, 1)
    )
    assert year_51[0][0] == second
    np.testing.assert_array_equal(year_51[0][1], np.arange(6, 12))

    subset_dir = str(tmp_path / 'subsets')
    filenames = subset_files(year_50, subset_dir)
    assert filenames[0] == first
    assert filenames[1].startswith(subset_dir)
    with xr.open_dataset(filenames[1], decode_times=False) as ds:
        np.testing.assert_array_equal(
            xtime_to_days(ds.xtime.values),
            [month_start_days(50, month) for month in range(8, 13)],
        )
        np.testing.assert_array_equal(
            ds.thickness.values[:, 0], 100.0 + np.arange(1, 6)
        )
    # written once and reused
    changed = os.stat(filenames[1]).st_mtime_ns
    assert subset_files(year_50, subset_dir) == filenames
    assert os.stat(filenames[1]).st_mtime_ns == changed


def test_a_record_outside_its_file_s_span_raises(tmp_path):
    """A file read whose records aren't at the times its name gives breaks
    the assumption the others are assigned by"""
    first = _history(
        tmp_path / 'run.mali.hist.0050-01-01_00000.nc',
        _months((49, 12), 2),
    )
    second = _history(
        tmp_path / 'run.mali.hist.0050-07-01_00000.nc',
        _months((50, 7), 2),
    )

    with pytest.raises(ValueError, match='outside the times its name'):
        select_records([first, second], YEARLY, JOBS)


def test_a_record_no_file_of_its_job_holds_raises(tmp_path):
    """The first job computed the record at 0050-07-01, but both files
    holding it were last changed while the second ran"""
    first = _history(
        tmp_path / 'run.mali.hist.0050-01-01_00000.nc',
        _months((50, 1), 7),
        written=_wall(4),
    )
    second = _history(
        tmp_path / 'run.mali.hist.0050-07-01_00000.nc',
        _months((50, 7), 2),
        written=_wall(4),
    )

    with pytest.raises(ValueError, match='0050-07-01_00:00:00'):
        select_records([first, second], YEARLY, JOBS)


def test_records_of_one_job_that_differ_raise(tmp_path):
    """Two files the first job wrote hold its record at 0050-07-01 with
    different values; with the same values, either is kept"""
    first = _history(
        tmp_path / 'run.mali.hist.0050-01-01_00000.nc',
        _months((50, 1), 7),
        written=_wall(2),
    )
    second = _history(
        tmp_path / 'run.mali.hist.0050-07-01_00000.nc',
        _months((50, 7), 1),
        thickness=[99.0],
        written=_wall(2),
    )

    with pytest.raises(ValueError, match='different values'):
        select_records([first, second], YEARLY, JOBS)

    _history(
        tmp_path / 'run.mali.hist.0050-07-01_00000.nc',
        _months((50, 7), 1),
        thickness=[6.0],
        written=_wall(2),
    )
    records, resolved = select_records([first, second], YEARLY, JOBS)
    assert resolved == 1
    assert records_between(
        records, month_start_days(50, 1), month_start_days(51, 1)
    ) == [(first, None)]


def test_each_year_gets_mali_s_records_in_it(tmp_path):
    """The diagnostics give each year its history and daily output by the
    times of their records, and the last year the daily record at its
    end"""
    history = [
        _history(
            tmp_path / 'run.mali.hist.0050-01-01_00000.nc',
            _months((50, 1), 7),
            written=_wall(2),
        ),
        _history(
            tmp_path / 'run.mali.hist.0050-07-01_00000.nc',
            _months((50, 7), 12),
            written=_wall(4),
        ),
    ]
    daily = [
        str(
            tmp_path
            / f'run.mali.hist.daily.{year:04d}-{month:02d}-01_00000.nc'
        )
        for year, month in _months((50, 1), 25)
    ]
    step: Any = SimpleNamespace(
        landice_filenames=history,
        landice_daily_filenames=daily,
        landice_intervals=dict(history=YEARLY, daily=MONTHLY),
        monthly_filenames=[
            f'monthly/run.mpaso.hist.am.timeSeriesStatsMonthly.'
            f'{year:04d}-{month:02d}-01.nc'
            for year, month in _months((50, 1), 24)
        ],
        logger=logging.getLogger(__name__),
    )

    by_year = RunDiagnostics._landice_years(
        step, str(tmp_path / 'cache'), JOBS
    )

    assert by_year[50]['landice'][0] == history[0]
    assert len(by_year[50]['landice']) == 2
    assert len(by_year[51]['landice']) == 1
    assert by_year[51]['landice'][0].startswith(str(tmp_path / 'cache'))
    assert by_year[50]['landice_daily'] == daily[:12]
    assert by_year[50]['landice_daily_context'] == []
    assert by_year[51]['landice_daily'] == daily[12:24]
    assert by_year[51]['landice_daily_context'] == [daily[24]]
