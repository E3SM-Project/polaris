import logging
import os

import numpy as np
import xarray as xr

from polaris.tasks.e3sm.analysis.misomip.conservation import (
    OceanVolumeBudget,
    _exchange_residual_caption,
)
from polaris.tasks.e3sm.analysis.misomip.diagnostics import (
    DAILY_VOLUME_FILENAME,
    MONTHLY_VOLUME_FILENAME,
)
from polaris.viz.time_series import Series, plot_time_series

#: The start of each month of year 2, in days since 0001-01-01
MONTH_STARTS = 365.0 + np.array(
    [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334, 365], dtype=float
)


def _monthly_volume(tidal):
    """Twelve months whose budgets close but for a residual of 1 m3 in
    March, with the tidal forcing measured where given"""
    count = len(tidal)
    ds = xr.Dataset()
    ds['monthStart'] = ('Time', MONTH_STARTS[:count])
    ds['monthEnd'] = ('Time', MONTH_STARTS[1 : count + 1])
    melt = np.full(count, 3.0e9)
    frazil = np.full(count, -1.0e9)
    outflow = np.full(count, 5.0e9)
    interior_change = melt + 3 * frazil - outflow
    interior_change[2] += 1.0
    forced_change = outflow + frazil + np.nan_to_num(np.asarray(tidal))
    for name, values in [
        ('interiorVolumeChange', interior_change),
        ('forcedVolumeChange', forced_change),
        ('interiorMeltVolume', melt),
        ('forcedMeltVolume', np.zeros(count)),
        ('interiorStripFrazilVolume', frazil),
        ('interiorIceFrazilVolume', frazil),
        ('interiorWetFrazilVolume', frazil),
        ('forcedFrazilVolume', frazil),
        ('outflow', outflow),
        ('tidalForcingVolume', np.asarray(tidal, dtype=float)),
    ]:
        ds[name] = ('Time', values)
    return ds


class _Budget(OceanVolumeBudget):
    """The step, without its component, keeping its products' titles"""

    def __init__(self, filename):
        self.logger = logging.getLogger(__name__)
        self.products: dict[str, str] = {}
        self.filenames = [filename]

    def add_product(self, plot, group, gallery, title, data=None, **facets):
        self.products[os.path.splitext(plot)[0]] = title


def _run(tmp_path, ds, filename=MONTHLY_VOLUME_FILENAME):
    """Run the step on a monthly or daily budget, returning its products"""
    step = _Budget(filename)
    cwd = os.getcwd()
    os.chdir(tmp_path)
    try:
        ds.to_netcdf(filename)
        step.run()
    finally:
        os.chdir(cwd)
    return step.products


def _daily_volume(tidal):
    """Days of year 2 whose budgets close but for a residual of 300 m3 on
    the second, with the tidal forcing measured where given"""
    count = len(tidal)
    ds = xr.Dataset()
    ds['dayStart'] = ('Time', 365.0 + np.arange(count, dtype=float))
    ds['dayEnd'] = ('Time', 366.0 + np.arange(count, dtype=float))
    melt = np.full(count, 4.0e6)
    frazil = np.full(count, -1.0e6)
    change = melt + 4 * frazil + np.asarray(tidal, dtype=float)
    change[1] += 300.0
    for name, values in [
        ('volumeChange', change),
        ('meltVolume', melt),
        ('interiorStripFrazilVolume', frazil),
        ('interiorIceFrazilVolume', frazil),
        ('interiorWetFrazilVolume', frazil),
        ('forcedFrazilVolume', frazil),
        ('tidalForcingVolume', np.asarray(tidal, dtype=float)),
    ]:
        ds[name] = ('Time', values)
    return ds


def test_the_whole_ocean_budget_starts_with_its_first_measured_month(
    tmp_path,
):
    tidal = [np.nan, np.nan] + [2.0e9] * 10
    products = _run(tmp_path, _monthly_volume(tidal))

    assert (
        'Ocean volume budget, summed from 0002-03.'
        in (products['volume_budget_total'])
    )
    ds = xr.open_dataset(tmp_path / 'volume_budget_total.nc')
    np.testing.assert_allclose(ds.residual, [np.nan, np.nan, 1.0] + [0.0] * 9)


def test_without_a_measured_month_the_whole_ocean_is_not_plotted(tmp_path):
    products = _run(tmp_path, _monthly_volume([np.nan] * 12))

    assert 'volume_budget_total' not in products
    assert 'interior_volume_budget_total' in products


def test_a_month_without_the_tidal_forcing_after_the_first_is_left_out(
    tmp_path,
):
    tidal = [2.0e9] * 12
    tidal[5] = np.nan
    products = _run(tmp_path, _monthly_volume(tidal))

    assert '(1 of 12 months left out)' in products['volume_budget_total']


def test_the_caption_gives_the_largest_monthly_residual(tmp_path):
    products = _run(tmp_path, _monthly_volume([2.0e9] * 12))

    caption = products['interior_volume_budget_total']
    # 1 m3 in March, beside the transport of 5e9 m3
    assert '1e-09 km³, in 0002-03, 2e-10 of the largest term' in caption


def test_without_its_frazil_the_interior_budget_is_not_plotted(tmp_path):
    ds = _monthly_volume([2.0e9] * 12).drop_vars('interiorWetFrazilVolume')
    products = _run(tmp_path, ds)

    assert products == {}


def test_the_exchange_s_largest_residual_leaves_out_the_initial_start():
    values = xr.DataArray(
        [[10.0, -10.0, 5.0], [10.0, -9.0, 1.0], [8.0, -8.0, 0.0]],
        dims=('Time', 'component'),
        coords=dict(component=['ocn', 'glc', '*SUM*']),
    )
    dates = ['0001-02-01_00000', '0001-03-01_00000', '0001-04-01_00000']

    caption = _exchange_residual_caption(values, dates, 0, 'GW')

    assert 'Its largest is 1 GW, in the budget ending 0001-03-01,' in caption
    assert '0.1 of the larger column then' in caption
    assert "apart from the budget with the run's start" in caption


def test_a_residual_gets_its_own_panel(tmp_path):
    time = np.arange(10.0)
    lines = [Series(time, time, 'a'), Series(time, -time, 'b')]
    residual = [Series(time, 1e-6 * np.sin(time), 'residual')]

    plot_time_series(
        lines,
        str(tmp_path / 'plot.png'),
        'y',
        residual=residual,
        residual_ylabel='residual (y)',
    )
    plot_time_series(
        lines,
        str(tmp_path / 'zoomed.png'),
        'y',
        zoom=True,
        residual=residual,
    )
    plot_time_series(
        lines,
        str(tmp_path / 'symlog.png'),
        'y',
        residual=[Series(time, 10.0**time * np.sin(time), 'residual')],
        residual_linthresh=1.0,
    )

    assert (tmp_path / 'plot.png').exists()
    assert (tmp_path / 'zoomed.png').exists()
    assert (tmp_path / 'symlog.png').exists()


def test_an_exchange_that_sums_to_zero_says_so():
    values = xr.DataArray(
        [[10.0, -10.0, 0.0], [8.0, -8.0, -0.0]],
        dims=('Time', 'component'),
        coords=dict(component=['ocn', 'glc', '*SUM*']),
    )
    dates = ['0001-02-01_00000', '0001-03-01_00000']

    caption = _exchange_residual_caption(values, dates, None, 'GW')

    assert 'It is zero in every budget' in caption


def test_the_daily_budget_starts_with_its_first_day_with_every_term(
    tmp_path,
):
    tidal = [np.nan, np.nan] + [1.0e7] * 5
    products = _run(tmp_path, _daily_volume(tidal), DAILY_VOLUME_FILENAME)

    caption = products['daily_volume_budget_total']
    assert caption.startswith(
        'Ocean volume budget, daily, summed from 0002-01-03.'
    )
    # the 300 m3 on the second day is before the first with every term
    assert 'Its largest in a day is 0 m³' in caption


def test_the_daily_caption_gives_the_largest_residual_in_m3(tmp_path):
    products = _run(
        tmp_path, _daily_volume([1.0e7] * 7), DAILY_VOLUME_FILENAME
    )

    caption = products['daily_volume_budget_total']
    # 300 m3 on the second day, beside the tidal forcing of 1e7 m3
    assert 'Its largest in a day is 300 m³, on 0002-01-02, 3e-05 of the' in (
        caption
    )
    ds = xr.open_dataset(tmp_path / 'daily_volume_budget_total.nc')
    np.testing.assert_allclose(ds.residual, [0.0, 300.0] + [0.0] * 5)


def test_a_day_missing_a_term_after_the_first_is_left_out(tmp_path):
    tidal = [1.0e7] * 7
    tidal[4] = np.nan
    products = _run(tmp_path, _daily_volume(tidal), DAILY_VOLUME_FILENAME)

    assert '(1 of 7 days left out)' in products['daily_volume_budget_total']


def test_without_the_tidal_forcing_the_daily_budget_is_not_plotted(
    tmp_path,
):
    ds = _daily_volume([1.0e7] * 7).drop_vars('tidalForcingVolume')
    products = _run(tmp_path, ds, DAILY_VOLUME_FILENAME)

    assert products == {}
