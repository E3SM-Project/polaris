import numpy as np
import pytest
import xarray as xr

from polaris.constants import get_constant
from polaris.tasks.e3sm.analysis.misomip.diagnostics import (
    _leave_out_startup_records,
    _restoring_cells,
    _snapshot_volumes,
    compute_daily_volume_budget,
    compute_monthly_volume_budget,
)

REF_DENSITY = 1026.0
AREA = 1.0e6
TENDENCY = 1.0e-9


def _mesh():
    """Four cells, the last two tidally forced"""
    ds_init = xr.Dataset()
    ds_init['areaCell'] = ('nCells', np.full(4, AREA))
    return ds_init


def _means(starts, ends, pressure=None, tendency=False):
    """Daily means with melt in the first cell, frazil everywhere and, if
    asked, a tidal tendency in the two tidally forced cells"""
    count = len(ends)
    ds = xr.Dataset()
    ds['xtime_startDaily'] = ('Time', np.array(starts))
    ds['xtime_endDaily'] = ('Time', np.array(ends))
    melt = np.zeros((count, 4))
    melt[:, 0] = 1.0e-5
    ds['landIceFreshwaterFlux'] = (('Time', 'nCells'), melt)
    ds['frazilIceFreshwaterFlux'] = (
        ('Time', 'nCells'),
        np.full((count, 4), -1.0e-7),
    )
    if tendency:
        values = np.zeros((count, 4, 2))
        values[:, 2:, :] = TENDENCY
        ds['tidalLayerThicknessTendency'] = (
            ('Time', 'nCells', 'nVertLevels'),
            values,
        )
    if pressure is not None:
        ds['landIcePressure'] = (
            ('Time', 'nCells'),
            np.outer(pressure, [1.0, 0.0, 0.0, 0.0]),
        )
    return ds


def _stats(times, volumes):
    ds = xr.Dataset()
    ds['xtime'] = ('Time', np.array(times))
    ds['volumeCellGlobal'] = ('Time', np.array(volumes))
    return ds


STARTS = ['0001-01-01_00:00:00', '0001-01-02_00:00:00']
ENDS = ['0001-01-02_00:00:00', '0001-01-03_00:00:00']


def test_a_day_s_volume_change_needs_the_volume_at_both_its_ends():
    """A segment writes no statistics at its start, so its first day has
    no change"""
    ds = compute_daily_volume_budget(
        _means(STARTS, ENDS),
        _stats(ENDS, [5.0e12, 5.0e12 + 3.0e7]),
        _mesh(),
        REF_DENSITY,
    )
    np.testing.assert_allclose(ds.dayStart, [0.0, 1.0])
    np.testing.assert_allclose(ds.dayEnd, [1.0, 2.0])
    np.testing.assert_allclose(ds.volumeChange, [np.nan, 3.0e7])
    np.testing.assert_array_equal(ds.volumeEndsFromSnapshots, [0, 0])


def test_a_snapshot_gives_the_volume_where_the_statistics_have_none():
    """The snapshot at the start of a segment fills in the volume the
    statistics lack there, and never replaces a volume they have"""
    ds = compute_daily_volume_budget(
        _means(STARTS, ENDS),
        _stats(ENDS, [5.0e12, 5.0e12 + 3.0e7]),
        _mesh(),
        REF_DENSITY,
        snapshot_days=np.array([0.0, 1.0]),
        snapshot_volumes=np.array([5.0e12 - 2.0e7, 1.0]),
    )
    np.testing.assert_allclose(ds.volumeChange, [2.0e7, 3.0e7])
    np.testing.assert_array_equal(ds.volumeEndsFromSnapshots, [1, 0])


def test_melt_is_a_volume_at_the_reference_density():
    ds = compute_daily_volume_budget(
        _means(STARTS, ENDS),
        _stats(ENDS, [0.0, 0.0]),
        _mesh(),
        REF_DENSITY,
    )
    expected = 86400.0 * AREA * 1.0e-5 / REF_DENSITY
    np.testing.assert_allclose(ds.meltVolume, [expected, expected])
    # frazil's freshwater flux is only the frazil under the ice, so it is
    # never the budget's frazil
    assert 'frazilVolume' not in ds


def test_the_tidal_tendency_of_a_thickness_source_is_its_term():
    ds = compute_daily_volume_budget(
        _means(STARTS, ENDS, tendency=True),
        _stats(ENDS, [0.0, 0.0]),
        _mesh(),
        REF_DENSITY,
        'thickness_source',
    )
    expected = 86400.0 * TENDENCY * AREA * 4
    np.testing.assert_allclose(ds.tidalForcingInflow, [expected, expected])
    assert ds.tidalForcingInflow.long_name == (
        'volume added by the tidal forcing'
    )
    assert ds.attrs['tidal_forcing_type'] == 'thickness_source'


def test_a_day_without_the_tidal_tendency_has_no_term():
    """Before a run writes the tendency, its days have no term rather than
    none added"""
    ds_means = _means(STARTS, ENDS, tendency=True)
    values = ds_means.tidalLayerThicknessTendency.values.copy()
    values[0] = np.nan
    ds_means['tidalLayerThicknessTendency'] = (
        ('Time', 'nCells', 'nVertLevels'),
        values,
    )
    ds = compute_daily_volume_budget(
        ds_means,
        _stats(ENDS, [0.0, 0.0]),
        _mesh(),
        REF_DENSITY,
        'thickness_source',
    )
    expected = 86400.0 * TENDENCY * AREA * 4
    np.testing.assert_allclose(ds.tidalForcingInflow, [np.nan, expected])


def test_direct_tidal_forcing_has_no_term():
    """Forcing that sets the thickness directly leaves the tendency at
    zero, so the budget has no tidal term"""
    ds = compute_daily_volume_budget(
        _means(STARTS, ENDS, tendency=True),
        _stats(ENDS, [0.0, 0.0]),
        _mesh(),
        REF_DENSITY,
        'direct',
    )
    assert 'tidalForcingInflow' not in ds
    assert ds.attrs['tidal_forcing_type'] == 'direct'


def test_without_tidal_forcing_there_is_no_tidal_term():
    ds = compute_daily_volume_budget(
        _means(STARTS, ENDS),
        _stats(ENDS, [0.0, 0.0]),
        _mesh(),
        REF_DENSITY,
    )
    assert 'tidalForcingInflow' not in ds
    assert ds.attrs['tidal_forcing_type'] == 'none'


def test_the_load_changes_only_between_days_that_follow_each_other():
    starts = STARTS + ['0001-01-05_00:00:00']
    ends = ENDS + ['0001-01-06_00:00:00']
    pressure = [1.0e5, 3.0e5, 4.0e5]
    ds = compute_daily_volume_budget(
        _means(starts, ends, pressure=pressure),
        _stats(ends, [0.0, 0.0, 0.0]),
        _mesh(),
        REF_DENSITY,
    )
    gravity = get_constant('standard_acceleration_of_gravity')
    load = AREA * np.array(pressure) / (REF_DENSITY * gravity)
    np.testing.assert_allclose(ds.landIceLoad, load)
    np.testing.assert_allclose(
        ds.landIceLoadChange, [np.nan, load[1] - load[0], np.nan]
    )


def test_a_day_run_again_is_counted_once():
    starts = STARTS + [STARTS[1]]
    ends = ENDS + [ENDS[1]]
    ds = compute_daily_volume_budget(
        _means(starts, ends),
        _stats(ENDS, [0.0, 2.0e7]),
        _mesh(),
        REF_DENSITY,
    )
    assert ds.sizes['Time'] == 2
    assert ds.volumeChange.values[1] == pytest.approx(2.0e7)


def _with_frazil_tendency(ds_means, value, first_day_missing=False):
    """Add a frazil thickness tendency in every layer of every cell"""
    count = ds_means.sizes['Time']
    values = np.full((count, 4, 2), value)
    if first_day_missing:
        values[0] = np.nan
    ds_means['frazilLayerThicknessTendency'] = (
        ('Time', 'nCells', 'nVertLevels'),
        values,
    )
    return ds_means


def _stats_with_frazil(rates):
    """Hourly statistics through the two days, with the volume at the end
    of each day and frazil's sampled volume rate, a constant each day"""
    times = []
    frazil = []
    for day, rate in enumerate(rates):
        for hour in range(1, 25):
            days = day + hour / 24.0
            whole = int(np.floor(days + 1e-9))
            hours = int(round(24 * (days - whole)))
            times.append(f'0001-01-{whole + 1:02d}_{hours:02d}:00:00')
            frazil.append(rate)
    ds = _stats(times, np.zeros(len(times)))
    ds['frazilLayerThicknessTendencySum'] = ('Time', np.array(frazil))
    return ds


def test_frazil_is_the_daily_mean_of_its_sampled_volume_rate():
    """The global statistic includes open-ocean frazil, which its
    freshwater flux leaves out"""
    ds = compute_daily_volume_budget(
        _means(STARTS, ENDS),
        _stats_with_frazil([-2.0, -3.0]),
        _mesh(),
        REF_DENSITY,
    )
    np.testing.assert_allclose(
        ds.frazilVolume, [-2.0 * 86400.0, -3.0 * 86400.0]
    )
    np.testing.assert_array_equal(ds.frazilSamples, [24, 24])
    assert 'frazilVolumeFromMeans' not in ds


def test_a_day_without_samples_has_no_frazil():
    ds_stats = _stats_with_frazil([-2.0, -3.0])
    ds_stats = ds_stats.isel(Time=slice(24, None))
    ds = compute_daily_volume_budget(
        _means(STARTS, ENDS), ds_stats, _mesh(), REF_DENSITY
    )
    assert np.isnan(ds.frazilVolume.values[0])
    np.testing.assert_array_equal(ds.frazilSamples, [0, 24])


def test_the_daily_means_of_the_tendency_are_kept_to_check_the_samples():
    ds = compute_daily_volume_budget(
        _with_frazil_tendency(
            _means(STARTS, ENDS), -2.0e-10, first_day_missing=True
        ),
        _stats_with_frazil([-2.0, -3.0]),
        _mesh(),
        REF_DENSITY,
    )
    expected = 86400.0 * -2.0e-10 * AREA * 4 * 2
    np.testing.assert_allclose(ds.frazilVolumeFromMeans, [np.nan, expected])
    np.testing.assert_allclose(
        ds.frazilVolume, [-2.0 * 86400.0, -3.0 * 86400.0]
    )


def _interior_mesh():
    """Four cells, the last two tidally forced, and five edges: inside the
    interior, out of it, into it, inside the forced cells and on the
    boundary of the mesh"""
    ds_mesh = xr.Dataset()
    ds_mesh['areaCell'] = ('nCells', np.full(4, AREA))
    ds_mesh['cellsOnEdge'] = (
        ('nEdges', 'TWO'),
        np.array([[1, 2], [2, 3], [4, 1], [3, 4], [1, 0]]),
    )
    ds_mesh['dvEdge'] = ('nEdges', np.array([1.0, 2.0, 3.0, 4.0, 5.0]))
    interior = np.array([True, True, False, False])
    return ds_mesh, interior


def _monthly_means():
    """January of year 2, with melt and frazil in every cell, a fill value
    in an invalid layer, a land-ice fraction over the second cell, which is
    not in the land-ice mask, and a thickness flux on every edge"""
    ds = xr.Dataset()
    ds['xtime_startMonthly'] = ('Time', np.array(['0002-01-01_00:00:00']))
    ds['xtime_endMonthly'] = ('Time', np.array(['0002-02-01_00:00:00']))
    ds['landIceFreshwaterFlux'] = (
        ('Time', 'nCells'),
        np.array([[1.0e-5, 2.0e-5, 4.0e-5, 8.0e-5]]),
    )
    ds['landIceFraction'] = (('Time', 'nCells'), np.array([[0.0, 1, 0, 0]]))
    frazil = np.full((1, 4, 2), -1.0e-9)
    frazil[0, 1, 1] = -1.0e34
    ds['frazilLayerThicknessTendency'] = (
        ('Time', 'nCells', 'nVertLevels'),
        frazil,
    )
    flux = np.full((1, 5, 2), 0.5)
    flux[0, 2, 1] = 1.0e34
    ds['normalLayerThicknessFlux'] = (
        ('Time', 'nEdges', 'nVertLevels'),
        flux,
    )
    return ds


JANUARY = 31.0 * 86400.0


#: The land-ice mask: only the first cell is under land ice
LAND_ICE_MASK = np.array([1, 0, 0, 0])


def _monthly_budget(
    days,
    interior_volumes,
    forced_volumes,
    ds_means=None,
    restoring=None,
    land_ice_mask=LAND_ICE_MASK,
):
    ds_mesh, interior = _interior_mesh()
    if ds_means is None:
        ds_means = _monthly_means()
    return compute_monthly_volume_budget(
        ds_means,
        np.array(days),
        np.array(interior_volumes),
        np.array(forced_volumes),
        ds_mesh,
        interior,
        REF_DENSITY,
        restoring,
        land_ice_mask,
    )


def test_the_outflow_counts_only_edges_shared_with_the_forced_cells():
    ds_volume = _monthly_budget([365.0, 396.0], [10.0, 13.0], [5.0, 9.0])
    # out across edge 1 (2 m wide, both layers) and in across edge 2
    # (3 m wide, the valid layer only)
    expected = JANUARY * (2.0 * 1.0 - 3.0 * 0.5)
    assert ds_volume.outflow.values[0] == pytest.approx(expected)
    assert ds_volume.interiorVolumeChange.values[0] == pytest.approx(3.0)
    assert ds_volume.forcedVolumeChange.values[0] == pytest.approx(4.0)


def test_melt_and_frazil_are_split_by_region():
    """Frazil is its thickness tendency, split into the forced cells, the
    interior under land ice, by the land-ice mask as in the ocean's frazil
    and not by the fraction, and the fully wet interior"""
    ds_volume = _monthly_budget([365.0, 396.0], [10.0, 13.0], [5.0, 9.0])
    assert ds_volume.interiorMeltVolume.values[0] == pytest.approx(
        JANUARY * (1.0e-5 + 2.0e-5) * AREA / REF_DENSITY
    )
    assert ds_volume.forcedMeltVolume.values[0] == pytest.approx(
        JANUARY * (4.0e-5 + 8.0e-5) * AREA / REF_DENSITY
    )
    # the first cell is under land ice; the second's invalid layer is a fill
    assert ds_volume.interiorIceFrazilVolume.values[0] == pytest.approx(
        JANUARY * -2.0e-9 * AREA
    )
    assert ds_volume.interiorWetFrazilVolume.values[0] == pytest.approx(
        JANUARY * -1.0e-9 * AREA
    )
    assert ds_volume.forcedFrazilVolume.values[0] == pytest.approx(
        JANUARY * -4.0e-9 * AREA
    )
    assert 'interiorStripFrazilVolume' not in ds_volume


def test_frazil_in_the_restoring_strip_is_its_own_region():
    """A restored cell outside the forced cells is in the strip, not in the
    fully wet interior; the forced cells stay their own region, restored or
    not"""
    restoring = np.array([False, True, True, True])
    ds_volume = _monthly_budget(
        [365.0, 396.0], [10.0, 13.0], [5.0, 9.0], restoring=restoring
    )
    assert ds_volume.interiorStripFrazilVolume.values[0] == pytest.approx(
        JANUARY * -1.0e-9 * AREA
    )
    assert ds_volume.interiorWetFrazilVolume.values[0] == pytest.approx(0.0)
    assert ds_volume.interiorIceFrazilVolume.values[0] == pytest.approx(
        JANUARY * -2.0e-9 * AREA
    )
    assert ds_volume.forcedFrazilVolume.values[0] == pytest.approx(
        JANUARY * -4.0e-9 * AREA
    )


def test_a_cell_is_restored_where_either_tracer_is_at_any_level(tmp_path):
    temperature = np.zeros((1, 4, 2))
    temperature[0, 1, 1] = 1.0e-4
    salinity = np.zeros((1, 4, 2))
    salinity[0, 2, 0] = 1.0e-4
    ds = xr.Dataset()
    dims = ('Time', 'nCells', 'nVertLevels')
    ds['temperatureInteriorRestoringRate'] = (dims, temperature)
    ds['salinityInteriorRestoringRate'] = (dims, salinity)
    filename = str(tmp_path / 'restoring.nc')
    ds.to_netcdf(filename)
    np.testing.assert_array_equal(
        _restoring_cells(filename), [False, True, True, False]
    )


def test_a_restart_gives_the_volume_where_no_snapshot_does(tmp_path):
    """A run that continues another starts from a restart, with no snapshot
    at its start; a restart at a snapshot's time adds nothing"""
    mask = xr.Dataset()
    mask['tidalInputMask'] = ('nCells', np.array([0.0, 0.0, 1.0, 1.0]))
    mask_filename = str(tmp_path / 'mask.nc')
    mask.to_netcdf(mask_filename)
    ds_init = _mesh()
    ds_init['layerThickness'] = (('nCells', 'nVertLevels'), np.ones((4, 2)))

    def state(xtime, thickness):
        ds = xr.Dataset()
        ds['xtime'] = xr.DataArray(np.array(xtime, dtype='S64'))
        ds['layerThickness'] = (
            ('nCells', 'nVertLevels'),
            np.full((4, 2), thickness),
        )
        return ds

    snapshot = state('0101-02-01_00:00:00', 3.0).expand_dims('Time')
    snapshot_filename = str(tmp_path / 'snapshot.nc')
    snapshot.to_netcdf(snapshot_filename)
    _, days, volumes = _snapshot_volumes(
        ds_init,
        [snapshot_filename],
        mask_filename,
        [state('0101-01-01_00:00:00', 2.0), state('0101-02-01_00:00:00', 5.0)],
    )
    np.testing.assert_allclose(days, [0.0, 36531.0, 36500.0])
    # the interior's and the forced cells' volumes: two cells, two layers
    np.testing.assert_allclose(
        volumes[:, 0], AREA * 4.0 * np.array([1.0, 3.0, 2.0])
    )


def test_without_the_land_ice_mask_frazil_is_not_split():
    ds_volume = _monthly_budget(
        [365.0, 396.0], [10.0, 13.0], [5.0, 9.0], land_ice_mask=None
    )
    assert 'interiorIceFrazilVolume' not in ds_volume
    assert 'interiorWetFrazilVolume' not in ds_volume
    assert 'forcedFrazilVolume' not in ds_volume


def test_a_month_without_the_frazil_tendency_has_no_frazil():
    ds_means = _monthly_means().drop_vars('frazilLayerThicknessTendency')
    ds_volume = _monthly_budget(
        [365.0, 396.0], [10.0, 13.0], [5.0, 9.0], ds_means
    )
    assert 'forcedFrazilVolume' not in ds_volume
    assert 'interiorWetFrazilVolume' not in ds_volume


def test_a_month_without_the_volume_at_its_end_has_no_change():
    ds_volume = _monthly_budget([365.0], [10.0], [5.0])
    assert np.isnan(ds_volume.interiorVolumeChange.values[0])
    assert np.isnan(ds_volume.forcedVolumeChange.values[0])
    assert ds_volume.monthEnd.values[0] == 396.0


def test_a_job_start_keeps_only_the_state_in_its_record():
    """The record a job writes on startup has the right volume but fluxes
    it hasn't computed, so the fluxes are missing there, and the day's
    frazil is the mean of the samples that remain"""
    ds_stats = xr.Dataset()
    ds_stats['xtime'] = (
        'Time',
        np.array(
            [
                '0002-01-01_00:00:00',
                '0002-01-01_12:00:00',
                '0002-01-02_00:00:00',
            ]
        ),
    )
    ds_stats['volumeCellGlobal'] = ('Time', np.array([1.0, 2.0, 3.0]))
    ds_stats['frazilLayerThicknessTendencySum'] = (
        'Time',
        np.array([0.0, 4.0, 6.0]),
    )
    ds_stats['netFreshwaterInput'] = ('Time', np.array([-1.0, 1.0, 1.0]))
    messages: list = []

    ds = _leave_out_startup_records(ds_stats, [365.0], messages)

    np.testing.assert_array_equal(ds.volumeCellGlobal, [1.0, 2.0, 3.0])
    np.testing.assert_array_equal(
        ds.frazilLayerThicknessTendencySum, [np.nan, 4.0, 6.0]
    )
    np.testing.assert_array_equal(ds.netFreshwaterInput, [np.nan, 1.0, 1.0])
    assert len(messages) == 1
    assert _leave_out_startup_records(ds_stats, [], []) is ds_stats


def test_the_measured_tidal_forcing_is_kept_in_the_months_with_it():
    ds_means = xr.concat(
        [_monthly_means(), _monthly_means()], dim='Time', data_vars='all'
    )
    ds_means['xtime_startMonthly'] = (
        'Time',
        np.array(['0002-01-01_00:00:00', '0002-02-01_00:00:00']),
    )
    ds_means['xtime_endMonthly'] = (
        'Time',
        np.array(['0002-02-01_00:00:00', '0002-03-01_00:00:00']),
    )
    tendency = np.zeros((2, 4, 2))
    tendency[1, 2:, :] = TENDENCY
    tendency[0] = np.nan
    ds_means['tidalDirectLayerThicknessTendency'] = (
        ('Time', 'nCells', 'nVertLevels'),
        tendency,
    )
    ds_volume = _monthly_budget(
        [365.0, 396.0, 424.0], [10.0, 13.0, 14.0], [5.0, 9.0, 8.0], ds_means
    )
    expected = 28.0 * 86400.0 * TENDENCY * AREA * 4
    np.testing.assert_allclose(
        ds_volume.tidalForcingVolume, [np.nan, expected]
    )


def test_a_month_without_the_tidal_tendency_has_no_measured_term():
    ds_volume = _monthly_budget([365.0, 396.0], [10.0, 13.0], [5.0, 9.0])
    assert 'tidalForcingVolume' not in ds_volume


def test_frazil_under_the_ice_follows_the_land_ice_mask():
    """The melt plus the frazil under the land ice counts frazil where the
    mask is 1, as the ocean's frazil does, whatever the fraction"""
    from polaris.tasks.e3sm.analysis.misomip.diagnostics import (
        _melt_and_frazil_on_day,
    )

    ds_melt = xr.Dataset()
    ds_melt['xtime_endDaily'] = (
        'Time',
        np.array(['0002-01-01_00:00:00'], dtype='S64'),
    )
    ds_melt['landIceFreshwaterFlux'] = (
        ('Time', 'nCells'),
        np.array([[1.0, 2.0, 0.0]]),
    )
    ds_melt['frazilIceFreshwaterFlux'] = (
        ('Time', 'nCells'),
        np.array([[10.0, 20.0, 30.0]]),
    )
    ds_melt['landIceFraction'] = (
        ('Time', 'nCells'),
        np.array([[0.0, 1.0, 1.0]]),
    )

    flux = _melt_and_frazil_on_day(ds_melt, np.array([1, 0, 1]), 365.0)

    np.testing.assert_allclose(flux.values, [11.0, 2.0, 30.0])


def test_a_day_that_starts_a_job_leaves_out_its_first_step():
    """The daily means of a job's first day start a time step late, so its
    melt covers the rest of the day"""
    starts = ['0001-01-01_00:01:00', '0001-01-02_00:00:00']
    ds = compute_daily_volume_budget(
        _means(starts, ENDS),
        _stats(ENDS, [0.0, 0.0]),
        _mesh(),
        REF_DENSITY,
    )
    rate = AREA * 1.0e-5 / REF_DENSITY
    np.testing.assert_allclose(ds.meltVolume, [86340.0 * rate, 86400.0 * rate])
    np.testing.assert_allclose(ds.dayStart, [0.0, 1.0])


def test_a_month_that_starts_a_job_leaves_out_its_first_step():
    """The monthly means of a job's first month start a time step late,
    so its terms cover the rest of the month"""
    ds_means = _monthly_means()
    ds_means['xtime_startMonthly'] = (
        'Time',
        np.array(['0002-01-01_00:01:00']),
    )
    ds_volume = _monthly_budget(
        [365.0, 396.0], [10.0, 13.0], [5.0, 9.0], ds_means
    )
    assert ds_volume.interiorMeltVolume.values[0] == pytest.approx(
        (JANUARY - 60.0) * (1.0e-5 + 2.0e-5) * AREA / REF_DENSITY
    )
    assert ds_volume.monthStart.values[0] == pytest.approx(365.0)


def test_records_that_start_late_are_noted():
    from polaris.tasks.e3sm.analysis.misomip.diagnostics import (
        _check_record_seconds,
    )

    ds_means = xr.Dataset()
    ds_means['xtime_startMonthly'] = (
        'Time',
        np.array(['0002-01-01_00:01:00', '0002-02-01_00:00:00'], dtype='S64'),
    )
    ds_means['xtime_endMonthly'] = (
        'Time',
        np.array(['0002-02-01_00:00:00', '0002-03-01_00:00:00'], dtype='S64'),
    )
    ds_means['timeMonthly_counter'] = ('Time', np.array([44639, 40320]))
    messages: list[str] = []

    _check_record_seconds(ds_means, 'Monthly', messages)

    assert len(messages) == 1
    assert '0002-01-01 start after midnight' in messages[0]
