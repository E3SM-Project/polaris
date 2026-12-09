import numpy as np
import pytest
import xarray as xr

from polaris.tasks.e3sm.analysis.misomip.comparison import (
    daily_melt,
    daily_melt_missing,
)


def _exchange(starts, melt=True):
    """A run's daily exchange with a day on each start"""
    starts = np.array(starts, dtype=float)
    ds = xr.Dataset(
        dict(
            dayStart=('Time', starts),
            dayEnd=('Time', starts + 1.0),
        )
    )
    if melt:
        ds['totalMeltFlux'] = ('Time', 1.0e6 + starts)
    return ds


def test_both_runs_with_daily_means_are_compared():
    exchange = dict(e3sm=_exchange([0.0]), standalone=_exchange([0.0]))

    assert daily_melt_missing(exchange) is None


@pytest.mark.parametrize(
    'exchange, run',
    [
        (dict(e3sm=_exchange([0.0])), 'standalone run wrote'),
        (
            dict(e3sm=_exchange([0.0]), standalone=_exchange([0.0], False)),
            'standalone run wrote',
        ),
        (dict(), 'standalone and E3SM runs wrote'),
    ],
)
def test_a_run_without_daily_means_of_melt_is_not_compared(exchange, run):
    reason = daily_melt_missing(exchange)

    assert reason is not None
    assert run in reason
    assert 'landIceFreshwaterFlux' in reason


def test_each_day_once_at_its_middle():
    # the day starting at 31 is in two years' files
    times, values = daily_melt(_exchange([30.0, 31.0, 31.0, 32.0]))

    assert times == pytest.approx(1.0 + np.array([30.5, 31.5, 32.5]) / 365.0)
    assert values.values == pytest.approx(1.0e6 + np.array([30, 31, 32]))
