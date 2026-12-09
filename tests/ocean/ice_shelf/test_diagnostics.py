import numpy as np
import pytest
import xarray as xr

from polaris.mpas.time_series_stats import rename_time_series_stats
from polaris.ocean.ice_shelf.diagnostics import (
    compute_flux_sent_to_land_ice,
    compute_grounding_line_band_diagnostics,
    compute_melt_diagnostics,
    compute_melt_rate_by_draft,
    compute_open_ocean_ssh_diagnostics,
    compute_thin_film_diagnostics,
    get_film_columns,
)

#: Four cells: fully floating, half floating, grounded and open ocean
AREA = xr.DataArray([1.0e6, 2.0e6, 3.0e6, 4.0e6], dims='nCells')
FLOATING = xr.DataArray([1.0, 0.5, 0.0, 0.0], dims='nCells')
LAND_ICE = xr.DataArray([1.0, 1.0, 1.0, 0.0], dims='nCells')
DRAFT = xr.DataArray([-400.0, -150.0, -50.0, 0.0], dims='nCells')


def _fluxes(times=1):
    """Fluxes per unit cell area, the same at every time but scaled by the
    time index plus one, so a Time dimension is checked to be kept"""
    scale = xr.DataArray(np.arange(1.0, times + 1.0), dims='Time')
    ds = xr.Dataset()
    ds['landIceFreshwaterFlux'] = scale * xr.DataArray(
        [1.0e-3, 2.0e-3, 0.0, 0.0], dims='nCells'
    )
    ds['landIceBoundaryLayerTemperature'] = xr.DataArray(
        [1.0, 2.0, 0.0, 0.0], dims='nCells'
    )
    ds['landIceInterfaceTemperature'] = xr.DataArray(
        [-2.0, -2.0, 0.0, 0.0], dims='nCells'
    )
    ds['landIceBoundaryLayerSalinity'] = xr.DataArray(
        [34.0, 34.0, 0.0, 0.0], dims='nCells'
    )
    ds['landIceInterfaceSalinity'] = xr.DataArray(
        [30.0, 32.0, 0.0, 0.0], dims='nCells'
    )
    ds['landIceFrictionVelocity'] = xr.DataArray(
        [0.01, 0.02, 0.0, 0.0], dims='nCells'
    )
    return ds


def test_melt_is_averaged_over_the_floating_area():
    """The half-floating cell melts over half its area, so it counts with
    half its area in the mean."""
    ds_diag = compute_melt_diagnostics(
        AREA, _fluxes(times=2), FLOATING, draft=DRAFT
    )

    # 1e-3 * 1e6 + 2e-3 * 2e6 kg s-1, doubled at the second time
    np.testing.assert_allclose(ds_diag.totalMeltFlux, [5.0e3, 1.0e4])
    assert float(ds_diag.floatingArea) == 2.0e6
    # 5 m3 s-1 of freshwater over 2e6 m2 of floating ice
    np.testing.assert_allclose(ds_diag.meanMeltRate, [2.5e-6, 5.0e-6])
    # the drivers are weighted by floating area: 1e6 m2 of each cell
    assert float(ds_diag.meanThermalDriving) == 3.5
    assert float(ds_diag.meanHalineDriving) == 3.0
    assert float(ds_diag.meanFrictionVelocity) == pytest.approx(0.015)
    # only the first cell is deeper than 300 m
    np.testing.assert_allclose(ds_diag.meanMeltRateDeep, [1.0e-6, 2.0e-6])
    # without frazil in the output, there is no frazil flux
    assert 'totalFrazilFlux' not in ds_diag


def test_frazil_is_summed_under_the_ice_shelf_apart_from_melt():
    """Frazil forms in the half-floating cell and in the open ocean; only
    the first counts, and the melt flux is unchanged."""
    ds = _fluxes()
    ds['frazilIceFreshwaterFlux'] = xr.DataArray(
        [0.0, -1.0e-3, 0.0, -5.0e-4], dims='nCells'
    )

    ds_diag = compute_melt_diagnostics(AREA, ds, FLOATING)

    # -1e-3 * 2e6 kg s-1, all of the cell's frazil
    np.testing.assert_allclose(ds_diag.totalFrazilFlux, [-2.0e3])
    np.testing.assert_allclose(ds_diag.totalMeltFlux, [5.0e3])
    assert ds_diag.totalFrazilFlux.attrs['units'] == 'kg s-1'


def test_a_band_cell_misses_the_melt_of_its_nearest_melting_cell():
    """The land-ice model floats half of the second cell, which the ocean
    holds at the film; its nearest melting cell is the third, which melts
    at 2e-3 kg m-2 s-1 per floating area.  The fourth cell floats less
    than the minimum fraction, so it is not in the band."""
    x_cell = xr.DataArray([0.0, 1.8e3, 2.0e3, 10.0e3], dims='nCells')
    y_cell = xr.zeros_like(x_cell)
    melt = xr.DataArray([[1.0e-3, 0.0, 1.0e-3, 0.0]], dims=('Time', 'nCells'))
    ocean = xr.DataArray([1.0, 0.0, 0.5, 0.0], dims='nCells')
    coupled = xr.DataArray([[1.0, 0.5, 0.5, 5.0e-4]], dims=('Time', 'nCells'))

    ds_diag = compute_grounding_line_band_diagnostics(
        AREA, x_cell, y_cell, melt, ocean, coupled, 1.0e-3
    )

    # 2e6 m2 * 0.5 of the second cell
    np.testing.assert_allclose(ds_diag.bandFloatingArea, [1.0e6])
    np.testing.assert_allclose(ds_diag.coupledFloatingArea, [3.502e6])
    np.testing.assert_allclose(
        ds_diag.bandFloatingAreaFraction, [1.0e6 / 3.502e6]
    )
    # 1e6 m2 * 2e-3 kg m-2 s-1, of 4e3 kg s-1 of melt
    np.testing.assert_allclose(ds_diag.bandMissedMeltFlux, [2.0e3])
    np.testing.assert_allclose(ds_diag.bandMissedMeltFraction, [0.5])


def test_the_ocean_sends_melt_less_frazil_where_the_land_ice_floats():
    """The ocean sends its melt less the frazil under the land ice, and keeps
    what falls where the land-ice model floats less than the minimum."""
    ds = _fluxes()
    ds['frazilIceFreshwaterFlux'] = xr.DataArray(
        [-1.0e-4, -1.0e-4, 0.0, -5.0e-4], dims='nCells'
    )
    # the land-ice model floats too little of the half-floating cell
    coupled = xr.DataArray([1.0, 0.0005, 0.0, 0.0], dims='nCells')

    ds_estimated = compute_flux_sent_to_land_ice(
        AREA, ds, LAND_ICE, coupled, min_floating_fraction=0.001
    )

    # (1e-3 - 1e-4) * 1e6 from the floating cell only; the open ocean's
    # frazil is not under the land ice
    np.testing.assert_allclose(ds_estimated.totalFluxSentToLandIce, 900.0)
    assert ds_estimated.totalFluxSentToLandIce.attrs['estimated'] == 1

    ds['landIceFreshwaterFluxNotSentToGlc'] = xr.DataArray(
        [0.0, 1.9e-3, 0.0, 0.0], dims='nCells'
    )
    ds_exact = compute_flux_sent_to_land_ice(
        AREA, ds, LAND_ICE, coupled, min_floating_fraction=0.001
    )

    np.testing.assert_allclose(ds_exact.totalFluxSentToLandIce, 900.0)
    assert ds_exact.totalFluxSentToLandIce.attrs['estimated'] == 0
    np.testing.assert_array_equal(ds_exact.sentFrazilFromFlux, [1])


def test_the_frazil_sent_is_the_mass_the_ocean_forms():
    """Where the frazil's thickness tendency and the density are given, the
    frazil sent is the mass they form, not frazilIceFreshwaterFlux, which
    may hold a stale value."""
    ds = _fluxes()
    ds['frazilIceFreshwaterFlux'] = xr.DataArray(
        [-9.0e-4, -9.0e-4, 0.0, -9.0e-4], dims='nCells'
    )
    # 1e-7 m s-1 * 1000 kg m-3 per layer; the second layer of the floating
    # cell is below the seafloor
    ds['frazilLayerThicknessTendency'] = xr.DataArray(
        [[-1.0e-7, np.nan], [-1.0e-7, -1.0e-7], [0.0, 0.0], [-5e-7, 0.0]],
        dims=('nCells', 'nVertLevels'),
    )
    ds['density'] = xr.full_like(ds.frazilLayerThicknessTendency, 1000.0)
    ds['landIceFreshwaterFluxNotSentToGlc'] = xr.DataArray(
        [0.0, 1.8e-3, 0.0, 0.0], dims='nCells'
    )
    coupled = xr.DataArray([1.0, 0.0005, 0.0, 0.0], dims='nCells')

    ds_diag = compute_flux_sent_to_land_ice(
        AREA, ds, LAND_ICE, coupled, min_floating_fraction=0.001
    )

    # (1e-3 - 1e-4) * 1e6 from the floating cell only
    np.testing.assert_allclose(ds_diag.totalFluxSentToLandIce, 900.0)
    np.testing.assert_array_equal(ds_diag.sentFrazilFromFlux, [0])


def test_melt_is_binned_by_draft():
    ds_bins = compute_melt_rate_by_draft(
        AREA,
        _fluxes().landIceFreshwaterFlux.isel(Time=0),
        FLOATING,
        DRAFT,
        bin_width=100.0,
    )

    np.testing.assert_allclose(ds_bins.draft, [-350.0, -250.0, -150.0, -50.0])
    melt = ds_bins.meanMeltRate.values
    assert melt[0] == pytest.approx(1.0e-6)
    assert np.isnan(melt[1])
    # 4 m3 s-1 over the 1e6 m2 of the half-floating cell
    assert melt[2] == pytest.approx(4.0e-6)
    # the grounded cell's bin has no floating ice
    assert np.isnan(melt[3])


def test_a_thin_film_is_dry_under_grounded_ice_only():
    """Two layers of 1 mm make a column under 4 mm dry.  The grounded cell
    is dry; the open-ocean cell is as thin but is not under ice."""
    ssh = xr.DataArray([-300.0, -100.0, -49.999, 0.1], dims='nCells')
    bottom_depth = xr.DataArray([500.0, 200.0, 50.0, -0.0985], dims='nCells')
    levels = xr.DataArray([10, 10, 2, 2], dims='nCells')

    ds_diag = compute_thin_film_diagnostics(
        AREA, ssh, bottom_depth, levels, LAND_ICE, FLOATING, 1.0e-3
    )

    assert float(ds_diag.dryAreaUnderGroundedIce) == 3.0e6
    assert float(ds_diag.openOceanMeanSsh) == pytest.approx(0.1)


def test_the_film_is_under_grounded_ice_or_dry():
    """The grounded cell holds the film, and so does a floating cell whose
    column is under twice the minimum thickness of its layers"""
    ssh = xr.DataArray([-300.0, -199.999, -49.0, 0.1], dims='nCells')
    bottom_depth = xr.DataArray([500.0, 200.0, 50.0, 500.0], dims='nCells')
    levels = xr.DataArray([10, 10, 2, 10], dims='nCells')

    film = get_film_columns(
        ssh, bottom_depth, levels, LAND_ICE, FLOATING, 1.0e-3
    )

    np.testing.assert_array_equal(film.values, [False, True, True, False])


def test_open_ocean_ssh_is_compared_with_the_height_density_implies():
    """Ice covers the first cell, so the ice front is at 600 km.  The second
    cell is a strip along a side wall, west of the front, and is left out.
    The third is lighter than the restoring region (the fourth) by 1 kg m-3
    in its one active layer of 10 m; the NaN below it is not active."""
    area = xr.DataArray([1.0e6, 1.0e6, 2.0e6, 1.0e6], dims='nCells')
    x_cell = xr.DataArray([600.0e3, 500.0e3, 700.0e3, 795.0e3], dims='nCells')
    ssh = xr.DataArray([[-100.0, 1.0, 0.03, 0.01]], dims=('Time', 'nCells'))
    density = xr.DataArray(
        [
            [
                [1026.0, 1028.0],
                [1020.0, 1020.0],
                [1026.0, np.nan],
                [1027.0, 1028.0],
            ]
        ],
        dims=('Time', 'nCells', 'nVertLevels'),
    )
    thickness = xr.full_like(density, 10.0)
    min_level = xr.DataArray([1, 1, 1, 1], dims='nCells')
    max_level = xr.DataArray([2, 2, 1, 2], dims='nCells')
    land_ice_fraction = xr.DataArray([1.0, 0.0, 0.0, 0.0], dims='nCells')

    ds_diag = compute_open_ocean_ssh_diagnostics(
        area,
        x_cell,
        ssh,
        density,
        thickness,
        min_level,
        max_level,
        land_ice_fraction,
        restoring_x=790.0e3,
        ref_density=1026.0,
    )

    np.testing.assert_allclose(ds_diag.openOceanSshAboveRestoring, [0.02])
    np.testing.assert_allclose(
        ds_diag.openOceanDensityImpliedSsh, [10.0 / 1026.0]
    )
    np.testing.assert_allclose(
        ds_diag.openOceanSshResidual, [0.02 - 10.0 / 1026.0]
    )


def test_monthly_means_take_the_names_of_their_fields():
    ds = xr.Dataset()
    ds['timeMonthly_avg_ssh'] = xr.DataArray([0.0], dims='nCells')
    ds['timeMonthly_avg_activeTracers_temperature'] = xr.DataArray(
        [1.0], dims='nCells'
    )
    ds['xtime_startMonthly'] = xr.DataArray([b'0001-01-01'], dims='Time')

    ds = rename_time_series_stats(ds)

    assert sorted(ds.data_vars) == ['ssh', 'temperature', 'xtime_startMonthly']


def test_monthly_means_that_would_collide_raise():
    ds = xr.Dataset()
    ds['timeMonthly_avg_activeTracers_temperature'] = xr.DataArray([1.0])
    ds['timeMonthly_avg_temperature'] = xr.DataArray([1.0])

    with pytest.raises(ValueError, match='collide'):
        rename_time_series_stats(ds)
