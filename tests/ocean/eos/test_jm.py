import numpy as np
from numpy.testing import assert_allclose

from polaris.ocean.eos import (
    compute_jm_density,
    compute_jm_pressure_from_depth,
)


def test_jm_surface_density_matches_unesco_check_value():
    """At zero pressure, jm is the UNESCO (EOS-80) density, whose check
    value at S = 35 PSU and T = 0 C is 1028.10633 kg/m^3"""
    assert_allclose(compute_jm_density(0.0, 35.0, 0.0), 1028.10633, atol=5e-6)


def test_jm_density_varies_with_tracers_and_pressure():
    rho = compute_jm_density(0.0, 34.0, 50.0)
    assert compute_jm_density(0.0, 34.5, 50.0) > rho
    assert compute_jm_density(1.0, 34.0, 50.0) < rho
    assert compute_jm_density(0.0, 34.0, 60.0) > rho


def test_jm_limits_temperature_to_its_valid_range():
    """MPAS-Ocean evaluates jm at no less than -2 C"""
    assert compute_jm_density(-3.0, 34.0, 0.0) == compute_jm_density(
        -2.0, 34.0, 0.0
    )


def test_jm_pressure_from_depth():
    depth = np.array([-10.0, 0.0, 100.0, 1000.0])
    pressure = np.asarray(compute_jm_pressure_from_depth(depth))
    # zero at and above the sea surface, then about 1 bar per 10 m
    assert_allclose(pressure[:2], 0.0)
    assert np.all(np.diff(pressure[1:]) > 0.0)
    assert_allclose(pressure[2:] / depth[2:], 0.1, rtol=0.03)
