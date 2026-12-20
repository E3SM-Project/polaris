from configparser import ConfigParser

import numpy as np
import pytest
import xarray as xr
from numpy.testing import assert_allclose, assert_array_equal

from polaris.constants import get_constant
from polaris.ocean.eos.linear import compute_linear_ct_freezing
from polaris.ocean.ice_shelf import (
    compute_freezing_temperature,
    compute_land_ice_draft_from_pressure,
    compute_land_ice_pressure_from_draft,
    compute_land_ice_pressure_from_thickness,
)

# MPAS-Ocean's default coefficients of its freezing temperature
MPAS_OCEAN_DEFAULT_COEFFS = {
    'land_ice_cavity': {
        '0': 6.22e-2,
        'S': -5.63e-2,
        'p': -7.43e-8,
        'pS': -1.74e-10,
    },
    'open_ocean': {
        '0': 0.0,
        'S': 0.0,
        'p': 0.0,
        'pS': 0.0,
        'mushy_az1_liq': -18.48,
    },
}


def test_pressure_from_draft():
    gravity = get_constant('standard_acceleration_of_gravity')
    draft = xr.DataArray(np.array([-100.0, -10.0, 0.0, 5.0]))
    mask = xr.DataArray(np.array([1, 0, 1, 1]))
    pressure = compute_land_ice_pressure_from_draft(
        draft, mask, ref_density=1028.0
    )
    expected = np.array([1028.0 * gravity * 100.0, 0.0, 0.0, 0.0])
    assert_allclose(pressure.values, expected)


def test_draft_and_pressure_default_to_ice_shelf_seawater_density():
    gravity = get_constant('standard_acceleration_of_gravity')
    rho_sw = get_constant('ice_shelf_seawater_density_reference')
    draft = xr.DataArray(np.array([-200.0]))
    pressure = compute_land_ice_pressure_from_draft(draft, 1)
    assert_allclose(pressure.values, [rho_sw * gravity * 200.0])
    recovered = compute_land_ice_draft_from_pressure(pressure, 1)
    assert_allclose(recovered.values, draft.values)


def test_pressure_from_thickness():
    gravity = get_constant('standard_acceleration_of_gravity')
    thickness = xr.DataArray(np.array([500.0, 0.0, 300.0]))
    mask = xr.DataArray(np.array([1, 1, 0]))
    pressure = compute_land_ice_pressure_from_thickness(
        thickness, mask, land_ice_density=918.0
    )
    assert_allclose(pressure.values, [918.0 * gravity * 500.0, 0.0, 0.0])


def test_pressure_from_thickness_defaults_to_sea_ice_density():
    gravity = get_constant('standard_acceleration_of_gravity')
    rho_ice = get_constant('sea_ice_density_reference')
    thickness = xr.DataArray(np.array([500.0, 0.0]))
    pressure = compute_land_ice_pressure_from_thickness(thickness, 1)
    assert_allclose(pressure.values, [rho_ice * gravity * 500.0, 0.0])


def test_floating_ice_pressure_is_consistent():
    """Floating ice in hydrostatic balance gives the same pressure from its
    thickness and from its draft"""
    rho_ice = 918.0
    rho_sw = 1028.0
    thickness = xr.DataArray(np.array([100.0, 600.0]))
    draft = -rho_ice / rho_sw * thickness
    from_thickness = compute_land_ice_pressure_from_thickness(
        thickness, 1, land_ice_density=rho_ice
    )
    from_draft = compute_land_ice_pressure_from_draft(
        draft, 1, ref_density=rho_sw
    )
    assert_allclose(from_thickness.values, from_draft.values)


def test_draft_from_pressure_inverts_pressure_from_draft():
    draft = xr.DataArray(np.array([-500.0, -20.0, 0.0]))
    pressure = compute_land_ice_pressure_from_draft(
        draft, 1, ref_density=1028.0
    )
    recovered = compute_land_ice_draft_from_pressure(
        pressure, pressure > 0.0, ref_density=1028.0
    )
    assert_allclose(recovered.values, draft.values)


def test_cavity_freezing_temperature_reads_namelist(tmp_path):
    """The cavity freezing temperature is bit-for-bit the formula with the
    coefficients from the namelist"""
    config = _get_freeze_config(tmp_path)
    salinity = xr.DataArray(np.array([0.0, 34.0, 34.0]))
    pressure = xr.DataArray(np.array([0.0, 0.0, 5.0e6]))
    freezing = compute_freezing_temperature(config, salinity, pressure)
    coeffs = MPAS_OCEAN_DEFAULT_COEFFS['land_ice_cavity']
    expected = (
        coeffs['0']
        + coeffs['S'] * salinity
        + coeffs['p'] * pressure
        + coeffs['pS'] * pressure * salinity
    )
    assert_array_equal(freezing.values, expected.values)
    # freezing point decreases with salinity and pressure
    assert freezing.values[1] < freezing.values[0]
    assert freezing.values[2] < freezing.values[1]


def test_open_ocean_freezing_temperature_reads_namelist(tmp_path):
    coeffs = {
        '0': 0.1,
        'S': -0.01,
        'p': -1e-8,
        'pS': -1e-10,
        'mushy_az1_liq': -20.0,
    }
    config = _get_freeze_config(tmp_path, open_ocean=coeffs)
    salinity = xr.DataArray(np.array([0.0, 34.0, 34.0]))
    pressure = xr.DataArray(np.array([0.0, 0.0, 5.0e6]))
    freezing = compute_freezing_temperature(
        config, salinity, pressure, location='open_ocean'
    )
    s = salinity.values
    p = pressure.values
    expected = (
        0.1
        - 0.01 * s
        - 1e-8 * p
        - 1e-10 * p * s
        + s / (-20.0 * (1.0 - s / 1e3))
    )
    assert_allclose(freezing.values, expected)


def test_open_ocean_defaults_match_linear_eos(tmp_path):
    """With MPAS-Ocean's defaults, the open-ocean freezing temperature is
    bit-for-bit the linear EOS's MPAS-Ocean relation"""
    config = _get_freeze_config(tmp_path)
    salinity = xr.DataArray(np.array([0.0, 33.8, 34.7]))
    freezing = compute_freezing_temperature(
        config, salinity, 0.0, location='open_ocean'
    )
    expected = compute_linear_ct_freezing(salinity, model='mpas-ocean')
    assert_array_equal(freezing.values, np.asarray(expected))


@pytest.mark.parametrize(
    'location, missing',
    [('cavity', 'pS'), ('open_ocean', 'mushy_az1_liq')],
)
def test_freezing_temperature_needs_every_coeff(tmp_path, location, missing):
    namelist_location = (
        'land_ice_cavity' if location == 'cavity' else 'open_ocean'
    )
    coeffs = dict(MPAS_OCEAN_DEFAULT_COEFFS[namelist_location])
    coeffs.pop(missing)
    config = _get_freeze_config(tmp_path, **{namelist_location: coeffs})
    with pytest.raises(ValueError, match=missing):
        compute_freezing_temperature(config, 34.0, 0.0, location=location)


def test_freezing_temperature_unexpected_location(tmp_path):
    config = _get_freeze_config(tmp_path)
    with pytest.raises(ValueError, match='location'):
        compute_freezing_temperature(config, 34.0, 0.0, location='sea_ice')


@pytest.mark.parametrize('location', ['cavity', 'open_ocean'])
def test_freezing_temperature_not_supported_for_omega(tmp_path, location):
    config = _get_freeze_config(tmp_path, model='omega')
    with pytest.raises(NotImplementedError):
        compute_freezing_temperature(config, 34.0, 1.0e6, location=location)


def _get_freeze_config(tmp_path, model='mpas-ocean', **coeffs):
    """A config pointing to a default namelist the test writes, with
    MPAS-Ocean's default coefficients unless others are given"""
    namelist = tmp_path / 'namelist.ocean.forward'
    lines = ['&eos\n']
    for location, defaults in MPAS_OCEAN_DEFAULT_COEFFS.items():
        for coeff, value in coeffs.get(location, defaults).items():
            lines.append(
                f'    config_{location}_freezing_temperature_coeff_{coeff} = '
                f'{value!r}\n'
            )
    lines.append('/\n')
    namelist.write_text(''.join(lines))
    config = ConfigParser()
    config.add_section('ocean')
    config.set('ocean', 'model', model)
    config.add_section('namelists')
    config.set('namelists', 'forward', str(namelist))
    return config
