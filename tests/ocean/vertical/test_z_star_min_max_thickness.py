"""
Unit tests for holding z-star layers between a minimum thickness and a
maximum factor times their resting thickness, as MPAS-Ocean does with
``config_use_min_max_thickness``
"""

from configparser import ConfigParser

import numpy as np
import xarray as xr

from polaris.ocean.vertical import init_vertical_coord, update_layer_thickness

VERT_LEVELS = 10
MAX_BOTTOM_DEPTH = 720.0
MIN_THICKNESS = 0.05
MAX_THICKNESS_FACTOR = 6.0


def test_layers_held_at_min_thickness():
    """
    Thin columns must have every layer at least the minimum thickness, the
    same column thickness, and the layers MPAS-Ocean would give them
    """
    config = _make_config(use_min_max=True)
    ds = _make_ds(config, _thin_ssh())
    ds_prop = _make_ds(_make_config(use_min_max=False), _thin_ssh())

    thickness = ds.layerThickness.isel(Time=0)
    prop_thickness = ds_prop.layerThickness.isel(Time=0)
    active = _active_mask(ds)

    # the proportional split leaves layers thinner than the minimum
    assert (prop_thickness.where(active) < MIN_THICKNESS).any()
    assert np.logical_or(thickness >= MIN_THICKNESS - 1e-12, ~active).all()
    np.testing.assert_allclose(
        thickness.sum('nVertLevels'), prop_thickness.sum('nVertLevels')
    )
    expected = _mpas_ocean_min_max(
        prop_thickness.fillna(0.0).values,
        ds.restingThickness.isel(Time=0).values,
        ds.minLevelCell.values - 1,
        ds.maxLevelCell.values - 1,
    )
    np.testing.assert_allclose(thickness.fillna(0.0).values, expected)


def test_thick_columns_unchanged():
    """
    Columns in which every layer is already thicker than the minimum must
    be unchanged
    """
    ssh = np.linspace(-250.0, 0.0, 8)
    ds = _make_ds(_make_config(use_min_max=True), ssh)
    ds_prop = _make_ds(_make_config(use_min_max=False), ssh)
    np.testing.assert_array_equal(
        ds.layerThickness.values, ds_prop.layerThickness.values
    )


def test_update_matches_init():
    """
    Updating the SSH must hold layers at the minimum just as initializing
    the coordinate with that SSH does
    """
    config = _make_config(use_min_max=True)
    ds = _make_ds(config, np.linspace(-250.0, 0.0, 8))
    new_ssh = _thin_ssh()
    ds['ssh'] = xr.DataArray(new_ssh, dims=['nCells']).expand_dims(
        dim='Time', axis=0
    )
    update_layer_thickness(config, ds)
    ds_expected = _make_ds(config, new_ssh)
    np.testing.assert_allclose(
        ds.layerThickness.values, ds_expected.layerThickness.values
    )


def _make_config(use_min_max):
    config = ConfigParser()
    config.add_section('vertical_grid')
    config.set('vertical_grid', 'grid_type', 'uniform')
    config.set('vertical_grid', 'vert_levels', str(VERT_LEVELS))
    config.set('vertical_grid', 'bottom_depth', str(MAX_BOTTOM_DEPTH))
    config.set('vertical_grid', 'coord_type', 'z-star')
    config.set('vertical_grid', 'partial_cell_type', 'partial')
    config.set('vertical_grid', 'min_pc_fraction', '0.1')
    config.set('vertical_grid', 'min_vert_levels', '3')
    config.set('vertical_grid', 'min_layer_thickness', '0.0')
    config.set(
        'vertical_grid', 'z_star_use_min_max_thickness', str(use_min_max)
    )
    config.set('vertical_grid', 'z_star_min_thickness', str(MIN_THICKNESS))
    config.set(
        'vertical_grid',
        'z_star_max_thickness_factor',
        str(MAX_THICKNESS_FACTOR),
    )
    return config


def _make_ds(config, ssh):
    """Columns on a sloping bed with partial bottom cells"""
    ds = xr.Dataset()
    ds['bottomDepth'] = xr.DataArray(
        np.linspace(300.0, MAX_BOTTOM_DEPTH - 1.0, ssh.size),
        dims=['nCells'],
    )
    ds['ssh'] = xr.DataArray(ssh, dims=['nCells'])
    init_vertical_coord(config, ds)
    return ds


def _thin_ssh():
    """SSH that leaves columns of 1 to 3 m, with layers of a few cm"""
    bottom_depth = np.linspace(300.0, MAX_BOTTOM_DEPTH - 1.0, 8)
    return -bottom_depth + np.linspace(1.0, 3.0, 8)


def _active_mask(ds):
    z_index = xr.DataArray(np.arange(VERT_LEVELS), dims=['nVertLevels'])
    return np.logical_and(
        z_index >= ds.minLevelCell - 1, z_index <= ds.maxLevelCell - 1
    )


def _mpas_ocean_min_max(thickness, resting_thickness, min_level, max_level):
    """
    A line-by-line port of the min/max thickness loop of MPAS-Ocean's
    ocn_ALE_thickness() for comparison
    """
    thickness = thickness.copy()
    for i_cell in range(thickness.shape[0]):
        k_min = min_level[i_cell]
        k_max = max_level[i_cell]
        prelim = thickness[i_cell, :].copy()
        down = np.zeros(VERT_LEVELS)
        up = np.zeros(VERT_LEVELS)
        remainder = 0.0
        for k in range(k_min, k_max + 1):
            new = max(
                MIN_THICKNESS,
                min(
                    prelim[k] + remainder,
                    MAX_THICKNESS_FACTOR * resting_thickness[i_cell, k],
                ),
            )
            down[k] = new - prelim[k]
            remainder -= down[k]
        prelim += down
        for k in range(k_max - 1, k_min - 1, -1):
            new = max(
                MIN_THICKNESS,
                min(
                    prelim[k] + remainder,
                    MAX_THICKNESS_FACTOR * resting_thickness[i_cell, k],
                ),
            )
            up[k] = new - prelim[k]
            remainder -= up[k]
        up[k_min] += remainder
        thickness[i_cell, :] += down + up
    return thickness
