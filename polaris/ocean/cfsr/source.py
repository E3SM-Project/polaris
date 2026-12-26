import os
from collections.abc import Iterable
from typing import Any

import numpy as np
import xarray as xr

GRIB_EXTENSIONS = ('.grb2', '.grb', '.grib2', '.grib')


def open_cfsr_dataset(path: str) -> xr.Dataset:
    """
    Open a CFSR/CFSv2 GRIB2 or NetCDF subsurface ocean dataset.
    """
    ext = os.path.splitext(path)[1].lower()
    if ext in GRIB_EXTENSIONS:
        return xr.open_dataset(
            path,
            engine='cfgrib',
            backend_kwargs={
                'filter_by_keys': {'typeOfLevel': 'depthBelowSea'},
                'indexpath': '',
                'read_keys': ['startStep', 'endStep'],
            },
        )
    return xr.open_dataset(path)


def read_cfsr_ts(
    path: str,
    temp_var: str = 'avg_pt',
    salt_var: str = 's',
    depth_name: str | None = None,
    lat_name: str | None = None,
    lon_name: str | None = None,
    time_index: int = 0,
) -> tuple[
    np.ndarray,
    np.ndarray,
    np.ndarray,
    np.ndarray,
    np.ndarray,
    dict[str, str],
]:
    """
    Read 3D potential temperature (degC) and practical salinity (PSU) from a
    CFSR/CFSv2 GRIB2 or NetCDF file.

    Returns
    -------
    depth : numpy.ndarray
        1D positive-downward physical depths in meters, sorted ascending.
    lat : numpy.ndarray
        1D source latitudes in degrees.
    lon : numpy.ndarray
        1D source longitudes in degrees.
    temp : numpy.ndarray
        3D potential temperature ``(depth, lat, lon)`` in degC.
    salt : numpy.ndarray
        3D practical salinity ``(depth, lat, lon)`` in PSU.
    metadata : dict of {str: str}
        Source time and step metadata for matching surface SSH records.
    """
    with open_cfsr_dataset(path) as ds_src:
        all_names = set(ds_src.coords) | set(ds_src.variables)
        resolved_depth = depth_name or guess_name(
            ['depthBelowSea', 'depth', 'lev', 'level', 'isobaricInhPa'],
            all_names,
            'source depth coordinate',
        )
        resolved_lat = lat_name or guess_name(
            ['latitude', 'lat', 'gridlat_0'],
            all_names,
            'source latitude coordinate',
        )
        resolved_lon = lon_name or guess_name(
            ['longitude', 'lon', 'gridlon_0'],
            all_names,
            'source longitude coordinate',
        )
        resolved_temp_var = (
            guess_name(
                ['avg_pt', 'pt'], ds_src.data_vars, 'source temperature'
            )
            if temp_var == 'avg_pt' and 'avg_pt' not in ds_src
            else temp_var
        )
        z_t, lat, lon, temp = prepare_source_3d(
            ds=ds_src,
            var_name=resolved_temp_var,
            depth_name=resolved_depth,
            lat_name=resolved_lat,
            lon_name=resolved_lon,
            time_index=time_index,
            field_kind='temperature',
        )
        z_s, _, _, salt = prepare_source_3d(
            ds=ds_src,
            var_name=salt_var,
            depth_name=resolved_depth,
            lat_name=resolved_lat,
            lon_name=resolved_lon,
            time_index=time_index,
            field_kind='salinity',
        )
        if not np.allclose(z_t, z_s):
            raise ValueError(
                'Temperature and salinity source depths do not match.'
            )
        metadata = _collect_time_metadata(
            ds_src, resolved_temp_var, time_index
        )
    return z_t, lat, lon, temp, salt, metadata


def read_cfsr_ssh_grid(
    path: str,
    ssh_var: str | None = None,
    lat_name: str | None = None,
    lon_name: str | None = None,
    time_index: int = 0,
    source_time_metadata: dict[str, str] | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, dict[str, str]]:
    """
    Read 2D positive-up sea surface height (m) on the source lat-lon grid.
    """
    ext = os.path.splitext(path)[1].lower()
    options: dict[str, Any] = {}
    if ext in GRIB_EXTENSIONS:
        options = {
            'engine': 'cfgrib',
            'backend_kwargs': {
                'filter_by_keys': {
                    'typeOfLevel': 'surface',
                    'shortName': ssh_var or 'sshg',
                },
                'indexpath': '',
                'read_keys': ['startStep', 'endStep'],
            },
        }
    with xr.open_dataset(path, **options) as source:
        name = ssh_var or guess_name(
            ['sshg', 'ssh', 'zos'], source.data_vars, 'source SSH'
        )
        if name not in source:
            raise ValueError(f'Source SSH variable {name!r} is missing.')
        field = _select_time_slice(source[name], time_index)
        if source_time_metadata is not None:
            _verify_ssh_time_metadata(field, source_time_metadata)
        resolved_lat = lat_name or guess_name(
            ['latitude', 'lat', 'gridlat_0'], source.variables, 'SSH latitude'
        )
        resolved_lon = lon_name or guess_name(
            ['longitude', 'lon', 'gridlon_0'],
            source.variables,
            'SSH longitude',
        )
        scale = _ssh_length_scale(field)
        values = field.transpose(resolved_lat, resolved_lon).values.astype(
            float
        )
        values = np.where(np.isfinite(values), values * scale, np.nan)
        latitude = source[resolved_lat].values.astype(float)
        longitude = source[resolved_lon].values.astype(float)
        if latitude.ndim != 1 or longitude.ndim != 1:
            raise ValueError('Source SSH latitude/longitude must be 1D.')
        units = str(field.attrs.get('units', '')).strip().lower()
        metadata = {
            'cfsr_ssh_source_variable': name,
            'cfsr_ssh_source_units': units,
            'cfsr_ssh_source_description': str(
                field.attrs.get(
                    'long_name', field.attrs.get('standard_name', name)
                )
            ),
        }
        for key in ('GRIB_stepType', 'GRIB_startStep', 'GRIB_endStep'):
            if key in field.attrs:
                metadata[f'cfsr_ssh_{key}'] = str(field.attrs[key])
    return latitude, longitude, values, metadata


def prepare_source_3d(
    ds: xr.Dataset,
    var_name: str,
    depth_name: str,
    lat_name: str,
    lon_name: str,
    time_index: int,
    field_kind: str,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """
    Extract and unit-normalize a 3D ``(depth, lat, lon)`` source field.
    """
    if var_name not in ds:
        raise ValueError(f'Variable {var_name!r} not found in source dataset.')
    var = ds[var_name]
    if depth_name not in var.dims:
        raise ValueError(
            f'Variable {var_name!r} does not include depth dimension '
            f'{depth_name!r}. Variable dims: {var.dims}'
        )
    if lat_name not in var.dims or lon_name not in var.dims:
        raise ValueError(
            f'Variable {var_name!r} must include {lat_name!r} and '
            f'{lon_name!r}. Variable dims: {var.dims}'
        )
    var = _select_time_slice(var, time_index).transpose(
        depth_name, lat_name, lon_name
    )
    coordinate = ds[depth_name]
    if (
        var.attrs.get('GRIB_typeOfLevel') == 'depthBelowSea'
        and coordinate.attrs.get('units') == '1'
    ):
        coordinate = coordinate.assign_attrs(units='m', positive='down')
    depth = physical_depth(coordinate)
    lat = ds[lat_name].values.astype(float)
    lon = ds[lon_name].values.astype(float)
    if lat.ndim != 1 or lon.ndim != 1:
        raise ValueError('Source lat/lon must be 1D.')
    data = convert_source_units(
        var.values.astype(float), var.attrs.get('units'), field_kind
    )
    if np.any(np.diff(depth) <= 0.0):
        order = np.argsort(depth)
        depth = depth[order]
        data = data[order, :, :]
    return depth, lat, lon, data


def physical_depth(coordinate: xr.DataArray) -> np.ndarray:
    """
    Convert a 1D vertical coordinate to increasing nonnegative depth in meters.
    """
    standard = str(coordinate.attrs.get('standard_name', '')).lower()
    if (
        'formula_terms' in coordinate.attrs
        or 'sigma' in standard
        or 'ocean_s_coordinate' in standard
    ):
        raise ValueError(
            'Sigma/hybrid coordinates require conversion to physical depth '
            'before interpolation.'
        )
    units = str(coordinate.attrs.get('units', 'm')).strip().lower()
    factors = {
        'm': 1.0,
        'meter': 1.0,
        'meters': 1.0,
        'metre': 1.0,
        'metres': 1.0,
        'cm': 0.01,
        'centimeters': 0.01,
        'mm': 0.001,
        'km': 1000.0,
    }
    if units not in factors:
        raise ValueError(
            f'Unsupported physical depth units {units!r}; sigma and pressure '
            'coordinates require conversion.'
        )
    depth = coordinate.values.astype(float) * factors[units]
    positive = str(coordinate.attrs.get('positive', 'down')).lower()
    if positive not in ('up', 'down'):
        raise ValueError('Depth positive attribute must be up or down.')
    if positive == 'up':
        depth = -depth
    if (
        depth.ndim != 1
        or np.any(~np.isfinite(depth))
        or np.any(depth < 0.0)
        or np.unique(depth).size != depth.size
    ):
        raise ValueError(
            'Depth must contain unique finite nonnegative physical depths '
            'after unit/sign conversion.'
        )
    return depth


def convert_source_units(
    data: np.ndarray, units: str | None, field_kind: str
) -> np.ndarray:
    """
    Convert source temperature to degC or source salinity to PSU.
    """
    norm = '' if units is None else units.strip().lower()
    if field_kind == 'temperature' and norm in ('k', 'kelvin'):
        return data - 273.15
    if field_kind == 'salinity' and norm in (
        'kg kg**-1',
        'kg/kg',
        'kg kg-1',
    ):
        return data * 1000.0
    return data


def guess_name(
    candidates: Iterable[str], available: Iterable[Any], label: str
) -> str:
    """
    Return the first candidate name present in ``available``.
    """
    available_set = {str(item) for item in available}
    for name in candidates:
        if name in available_set:
            return name
    joined = ', '.join(sorted(available_set))
    raise ValueError(f'Could not infer {label}. Available names: {joined}')


def _select_time_slice(var: xr.DataArray, time_index: int) -> xr.DataArray:
    if time_index < 0:
        raise ValueError('Time index must be nonnegative.')
    for tdim in ('time', 'Time', 'valid_time', 'initial_time0_hours'):
        if tdim in var.dims:
            if time_index >= var.sizes[tdim]:
                raise ValueError(
                    f'time_index={time_index} out of range for {tdim} '
                    f'size={var.sizes[tdim]}'
                )
            return var.isel({tdim: time_index})
    return var


def _collect_time_metadata(
    ds_src: xr.Dataset, temp_var: str, time_index: int
) -> dict[str, str]:
    metadata: dict[str, str] = {}
    for key in ('GRIB_stepType', 'GRIB_startStep', 'GRIB_endStep'):
        if key in ds_src[temp_var].attrs:
            metadata[f'cfsr_source_{key}'] = str(ds_src[temp_var].attrs[key])
    for name in ('time', 'step', 'valid_time'):
        if name in ds_src:
            coord = _select_time_slice(ds_src[name], time_index)
            metadata[f'cfsr_source_{name}'] = str(coord.values)
    return metadata


def _verify_ssh_time_metadata(
    field: xr.DataArray, expected_meta: dict[str, str]
) -> None:
    for coord_name in ('time', 'step', 'valid_time'):
        expected = expected_meta.get(f'cfsr_source_{coord_name}')
        if expected is not None:
            if (
                coord_name not in field.coords
                or str(field[coord_name].values) != expected
            ):
                raise ValueError(
                    f'Source SSH and T/S {coord_name} do not match.'
                )
    for key in ('GRIB_stepType', 'GRIB_startStep', 'GRIB_endStep'):
        expected = expected_meta.get(f'cfsr_source_{key}')
        if expected is not None and str(field.attrs.get(key)) != expected:
            raise ValueError(f'Source SSH and T/S {key} do not match.')


def _ssh_length_scale(field: xr.DataArray) -> float:
    units = str(field.attrs.get('units', '')).strip().lower()
    scales = {
        'm': 1.0,
        'meter': 1.0,
        'meters': 1.0,
        'metre': 1.0,
        'metres': 1.0,
        'cm': 0.01,
        'mm': 0.001,
    }
    if units not in scales:
        raise ValueError('Source SSH must declare length units (m, cm or mm).')
    if str(field.attrs.get('positive', 'up')).lower() != 'up':
        raise ValueError('Source SSH must use positive-up heights.')
    return scales[units]
