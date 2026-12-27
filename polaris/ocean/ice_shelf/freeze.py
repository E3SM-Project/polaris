import polaris.namelist

# The prefixes of MPAS-Ocean's namelist options for the coefficients of its
# freezing temperature in ice-shelf cavities and outside them
MPAS_OCEAN_COEFF_PREFIXES = {
    'cavity': 'config_land_ice_cavity_freezing_temperature_coeff_',
    'open_ocean': 'config_open_ocean_freezing_temperature_coeff_',
}

# The coefficients of each formulation.  Outside cavities, MPAS-Ocean adds a
# mushy (liquidus) term with ``az1_liq``.
MPAS_OCEAN_COEFFS = {
    'cavity': ('0', 'S', 'p', 'pS'),
    'open_ocean': ('0', 'S', 'p', 'pS', 'mushy_az1_liq'),
}


def compute_freezing_temperature(
    config, salinity, pressure, location='cavity'
):
    """
    Get the freezing temperature using the same formulation as the ocean
    model.  Only MPAS-Ocean is currently supported, with the coefficients
    read from the default namelist of the MPAS-Ocean build.  Omega uses
    TEOS-10 for the freezing temperature, which is not yet supported.

    Parameters
    ----------
    config : polaris.config.PolarisConfigParser
        Config options with ``ocean`` and ``namelists`` sections

    salinity : xarray.DataArray or float
        The salinity (PSU)

    pressure : xarray.DataArray or float
        The pressure (Pa)

    location : {'cavity', 'open_ocean'}, optional
        Whether to use the formulation in ice-shelf cavities, where melting
        and freezing at the ice-shelf base use it, or outside them, where
        MPAS-Ocean's frazil parameterization uses it

    Returns
    -------
    freezing_temp : xarray.DataArray or float
        The freezing temperature (C)
    """
    if location not in MPAS_OCEAN_COEFFS:
        raise ValueError(f'Unexpected location: {location}')
    model = config.get('ocean', 'model')
    if model == 'mpas-ocean':
        return _compute_mpas_ocean_freezing_temperature(
            config, salinity, pressure, location
        )
    elif model == 'omega':
        raise NotImplementedError(
            'The freezing temperature is not yet supported for Omega, which '
            'uses TEOS-10.'
        )
    else:
        raise ValueError(f'Unexpected ocean model: {model}')


def _compute_mpas_ocean_freezing_temperature(
    config, salinity, pressure, location
):
    """
    Get the freezing temperature with MPAS-Ocean's coefficients
    """
    coeffs = _get_mpas_ocean_coeffs(config, location)
    freezing_temp = (
        coeffs['0']
        + coeffs['S'] * salinity
        + coeffs['p'] * pressure
        + coeffs['pS'] * pressure * salinity
    )
    if location == 'open_ocean':
        freezing_temp = freezing_temp + salinity / (
            coeffs['mushy_az1_liq'] * (1.0 - salinity / 1e3)
        )
    return freezing_temp


def _get_mpas_ocean_coeffs(config, location):
    """
    Read the coefficients of the freezing temperature from MPAS-Ocean's
    default namelist
    """
    namelist_filename = config.get('namelists', 'forward')
    namelist = polaris.namelist.ingest(namelist_filename)
    options = dict()
    for record in namelist.values():
        options.update(record)
    prefix = MPAS_OCEAN_COEFF_PREFIXES[location]
    coeffs = dict()
    for coeff in MPAS_OCEAN_COEFFS[location]:
        option = f'{prefix}{coeff}'
        if option not in options:
            raise ValueError(
                f'{option} is not in the MPAS-Ocean namelist '
                f'{namelist_filename}'
            )
        coeffs[coeff] = float(options[option])
    return coeffs
