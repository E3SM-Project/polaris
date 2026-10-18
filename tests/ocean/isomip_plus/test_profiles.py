import logging

import numpy as np
import pytest
import xarray as xr
from numpy.testing import assert_allclose

from polaris.config import PolarisConfigParser
from polaris.ocean.eos import (
    compute_jm_density,
    compute_jm_pressure_from_depth,
)
from polaris.tasks.ocean.isomip_plus.init import Init

# a test's own coefficient for the mushy freezing point, not MPAS-Ocean's
AZ1_LIQ = -20.0


def _get_config(tmp_path):
    """The task's config, with a default namelist the test writes"""
    config = PolarisConfigParser()
    config.add_from_package('polaris.ocean.eos', 'teos10.cfg')
    config.add_from_package(
        'polaris.tasks.ocean.isomip_plus', 'isomip_plus.cfg'
    )
    config.set('ocean', 'model', 'mpas-ocean')
    namelist = tmp_path / 'namelist.ocean.forward'
    namelist.write_text(
        '&eos\n'
        "    config_eos_type = 'jm'\n"
        '    config_open_ocean_freezing_temperature_coeff_0 = 0.0\n'
        '    config_open_ocean_freezing_temperature_coeff_S = 0.0\n'
        '    config_open_ocean_freezing_temperature_coeff_p = 0.0\n'
        '    config_open_ocean_freezing_temperature_coeff_pS = 0.0\n'
        f'    config_open_ocean_freezing_temperature_coeff_mushy_az1_liq = '
        f'{AZ1_LIQ}\n'
        '/\n'
    )
    config.set('namelists', 'forward', str(namelist))
    return config


def _get_init_step(config):
    step = Init.__new__(Init)
    step.config = config
    step.logger = logging.getLogger('test_profiles')
    return step


def _get_ds(max_depth=720.0):
    ds = xr.Dataset()
    z_mid = -np.linspace(0.0, max_depth, 25).reshape((1, 1, 25))
    ds['zMid'] = (('Time', 'nCells', 'nVertLevels'), z_mid)
    return ds


def _freezing(salinity):
    return salinity / (AZ1_LIQ * (1.0 - salinity / 1e3))


def test_warm_surface_at_freezing_point(tmp_path):
    config = _get_config(tmp_path)
    config.set('isomip_plus', 'warm_top_temp', 'freezing')
    step = _get_init_step(config)
    temperature, salinity = step._get_profiles(_get_ds(), 'warm')
    top_sal = config.getfloat('isomip_plus', 'warm_top_sal')
    assert_allclose(salinity.values[0, 0, 0], top_sal)
    assert_allclose(temperature.values[0, 0, 0], _freezing(top_sal))
    bot_temp = config.getfloat('isomip_plus', 'warm_bot_temp')
    assert_allclose(temperature.values[0, 0, -1], bot_temp)


def test_density_matched_cold_profile(tmp_path):
    """COLD has WARM's in-situ jm density at each depth, at a constant
    temperature at the surface freezing point, so it is never below its
    freezing point"""
    config = _get_config(tmp_path)
    config.set('isomip_plus', 'warm_top_temp', 'freezing')
    config.set('isomip_plus', 'cold_profile', 'density_matched')
    step = _get_init_step(config)
    # deeper than the sea floor, as zMid can be in partial cells
    ds = _get_ds(max_depth=1000.0)
    cold_temp, cold_sal = step._get_profiles(ds, 'cold')
    warm_temp, warm_sal = step._get_profiles(ds, 'warm')

    top_sal = config.getfloat('isomip_plus', 'warm_top_sal')
    assert_allclose(cold_temp.values, _freezing(top_sal))
    assert_allclose(cold_sal.values[0, 0, 0], top_sal)

    pressure = compute_jm_pressure_from_depth(-ds.zMid.values)
    assert_allclose(
        compute_jm_density(cold_temp.values, cold_sal.values, pressure),
        compute_jm_density(warm_temp.values, warm_sal.values, pressure),
        rtol=0.0,
        atol=1e-9,
    )
    # cold water must be fresher than warm water to be as dense
    assert np.all(cold_sal.values[0, 0, 1:] < warm_sal.values[0, 0, 1:])
    assert np.all(cold_sal.values >= top_sal)
    assert np.all(_freezing(cold_sal.values) <= cold_temp.values)


def test_linear_cold_profile(tmp_path):
    config = _get_config(tmp_path)
    config.set('isomip_plus', 'cold_profile', 'linear')
    config.set('isomip_plus', 'cold_top_temp', '-1.5')
    config.set('isomip_plus', 'cold_bot_temp', '-1.0')
    config.set('isomip_plus', 'cold_top_sal', '33.0')
    config.set('isomip_plus', 'cold_bot_sal', '34.0')
    config.set('vertical_grid', 'bottom_depth', '720.0')
    step = _get_init_step(config)
    temperature, salinity = step._get_profiles(_get_ds(), 'cold')
    assert_allclose(temperature.values[0, 0, [0, -1]], [-1.5, -1.0])
    assert_allclose(salinity.values[0, 0, [0, -1]], [33.0, 34.0])


def test_density_matched_cold_profile_needs_jm(tmp_path):
    config = _get_config(tmp_path)
    config.set('isomip_plus', 'cold_profile', 'density_matched')
    config.set('ocean', 'eos_type', 'linear')
    step = _get_init_step(config)
    with pytest.raises(ValueError, match='jm'):
        step._get_profiles(_get_ds(), 'cold')
