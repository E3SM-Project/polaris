import numpy as np
import xarray as xr

# The valid ranges of potential temperature (C) and salinity (PSU), to which
# MPAS-Ocean limits the tracers before evaluating the equation of state
JM_TMIN = -2.0
JM_TMAX = 40.0
JM_SMIN = 0.0
JM_SMAX = 42.0


def compute_jm_density(
    temperature: xr.DataArray | np.ndarray | float,
    salinity: xr.DataArray | np.ndarray | float,
    pressure: xr.DataArray | np.ndarray | float,
) -> xr.DataArray | np.ndarray | float:
    """
    Compute the in-situ density of seawater with MPAS-Ocean's
    Jackett-McDougall (``jm``) equation of state: the UNESCO density at the
    surface and the bulk modulus of Jackett and McDougall (1995), Table A1,
    as in ``mpas_ocn_equation_of_state_jm.F``

    Parameters
    ----------
    temperature : float, numpy.ndarray or xarray.DataArray
        Potential temperature (C), limited to the valid range as in
        MPAS-Ocean

    salinity : float, numpy.ndarray or xarray.DataArray
        Practical salinity (PSU), limited to the valid range as in
        MPAS-Ocean

    pressure : float, numpy.ndarray or xarray.DataArray
        Pressure (bar), for example from
        :py:func:`polaris.ocean.eos.compute_jm_pressure_from_depth()`

    Returns
    -------
    density : float, numpy.ndarray or xarray.DataArray
        In-situ density (kg m^-3)
    """
    tq = np.clip(temperature, JM_TMIN, JM_TMAX)
    sq = np.clip(salinity, JM_SMIN, JM_SMAX)
    pk = pressure
    pk2 = pk * pk
    sqr = np.sqrt(sq)
    t2 = tq * tq

    # the surface (p = 0) density from the UNESCO equations
    work1 = (
        0.824493
        - 4.0899e-3 * tq
        + (7.6438e-5 - 8.2467e-7 * tq + 5.3875e-9 * t2) * t2
    )
    work2 = sqr * (-5.72466e-3 + 1.0227e-4 * tq - 1.6546e-6 * t2)
    work0 = -1.120083e-6 + 6.536332e-9 * tq
    rhosfc = (
        6.793952e-2 * tq
        + (-9.095290e-3 + 1.001685e-4 * tq + work0 * t2) * t2
        + (4.8314e-4 * sq + work1 + work2) * sq
    )

    # the bulk modulus at pressure p from Jackett and McDougall
    work3 = (
        5.284855e1
        - 3.101089e-1 * tq
        + (6.283263e-3 - 5.084188e-5 * tq) * t2
        + pk * (6.704388e-3 - 1.847318e-4 * tq + 2.059331e-7 * t2)
        + pk2 * (-2.040237e-6 + 6.128773e-8 * tq + 6.207323e-10 * t2)
    )
    work4 = sqr * (
        3.886640e-1 + 9.085835e-3 * tq - 4.619924e-4 * t2 + 1.480266e-4 * pk
    )
    bulk_mod = (
        1.965933e4
        + 1.444304e2 * tq
        + (-1.706103 + 9.648704e-3 * tq - 4.190253e-5 * t2) * t2
        + pk
        * (
            3.186519
            + 2.212276e-2 * tq
            + (-2.984642e-4 + 1.956415e-6 * tq) * t2
        )
        + pk2 * (2.102898e-4 - 1.202016e-5 * tq + 1.394680e-7 * t2)
        + sq * (work3 + work4)
    )

    return (999.842594 + rhosfc) * bulk_mod / (bulk_mod - pk)


def compute_jm_pressure_from_depth(
    depth: xr.DataArray | np.ndarray | float,
) -> xr.DataArray | np.ndarray | float:
    """
    Compute the pressure (bar) at which MPAS-Ocean's ``jm`` equation of state
    evaluates density at a given depth, as for its reference pressure and for
    ``config_eos_jm_pressure_from_zMid``.  Negative depths (above sea level)
    are treated as zero.

    Parameters
    ----------
    depth : float, numpy.ndarray or xarray.DataArray
        Depth (m), positive down, such as ``-zMid``

    Returns
    -------
    pressure : float, numpy.ndarray or xarray.DataArray
        Pressure (bar)
    """
    depth = np.maximum(depth, 0.0)
    return (
        0.059808 * (np.exp(-0.025 * depth) - 1.0)
        + 0.100766 * depth
        + 2.28405e-7 * depth**2
    )
