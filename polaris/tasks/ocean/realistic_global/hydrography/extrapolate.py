import numpy as np
import xarray as xr
from mpas_tools.io import write_netcdf
from scipy.signal import convolve2d

from polaris.cf import add_cf_conventions, drop_dangling_references


def make_3d_ocean_mask(
    hydro_filename: str,
    topo_filename: str = 'topography.nc',
    out_filename: str = 'ocean_mask.nc',
) -> None:
    """
    Build a 3D ocean mask on a regular lat-lon hydrography grid.
    """
    with xr.open_dataset(topo_filename) as ds_topo:
        with xr.open_dataset(hydro_filename, decode_times=False) as ds_hydro:
            ds_out = xr.Dataset()
            for var in ('lon', 'lat', 'depth'):
                ds_out[var] = ds_hydro[var]
                ds_out[f'{var}_bnds'] = ds_hydro[f'{var}_bnds']

            z_top = -ds_hydro.depth_bnds.isel(nbounds=0)
            ocean_mask = ds_topo.ocean_mask
            ocean_mask_3d = (
                (ds_topo.base_elevation <= z_top) & (ocean_mask >= 0.5)
            ).transpose('depth', 'lat', 'lon')
            ds_out['ocean_mask'] = ocean_mask_3d.astype(np.int8)

    write_netcdf(ds_out, out_filename)


def coarsen_topography_to_grid(
    ds_topo: xr.Dataset,
    target_lat: np.ndarray,
    target_lon: np.ndarray,
) -> xr.Dataset:
    """
    Coarsen or interpolate a regular lat-lon ``combine_topo`` dataset onto
    ``(target_lat, target_lon)``.
    """
    n_lat = target_lat.size
    n_lon = target_lon.size
    src_lat = ds_topo.lat.values
    src_lon = ds_topo.lon.values

    if (
        src_lat.size % n_lat == 0
        and src_lon.size % n_lon == 0
        and src_lat.size >= n_lat
        and src_lon.size >= n_lon
    ):
        fy = src_lat.size // n_lat
        fx = src_lon.size // n_lon
        if (
            fy == 1
            and fx == 1
            and np.allclose(src_lat, target_lat)
            and np.allclose(src_lon, target_lon)
        ):
            return ds_topo[
                ['base_elevation', 'ice_draft', 'ocean_mask']
            ].copy()

        weights = np.cos(np.deg2rad(src_lat)).reshape(n_lat, fy, 1, 1)
        weights = np.maximum(weights, 1.0e-12)
        ds_out = xr.Dataset(
            coords={'lat': ('lat', target_lat), 'lon': ('lon', target_lon)}
        )
        for name in ('base_elevation', 'ice_draft', 'ocean_mask'):
            if name not in ds_topo:
                continue
            arr = (
                ds_topo[name]
                .transpose('lat', 'lon')
                .values.astype(float)
                .reshape(n_lat, fy, n_lon, fx)
            )
            coarsened = (arr * weights).sum(axis=(1, 3)) / (
                weights.sum(axis=(1, 3)) * fx
            )
            ds_out[name] = (
                ('lat', 'lon'),
                coarsened,
                dict(ds_topo[name].attrs),
            )
        return ds_out

    ds_interp = xr.Dataset(
        coords={'lat': ('lat', target_lat), 'lon': ('lon', target_lon)}
    )
    for name in ('base_elevation', 'ice_draft'):
        if name in ds_topo:
            ds_interp[name] = ds_topo[name].interp(
                lat=target_lat,
                lon=target_lon,
                kwargs={'fill_value': 'extrapolate'},
            )
    if 'ocean_mask' in ds_topo:
        ds_interp['ocean_mask'] = ds_topo['ocean_mask'].interp(
            lat=target_lat,
            lon=target_lon,
            method='nearest',
            kwargs={'fill_value': 'extrapolate'},
        )
    return ds_interp


def extrap_horiz_dataset(
    in_filename: str,
    out_filename: str,
    use_ocean_mask: bool,
    threshold: float,
    logger,
    field_names: tuple[str, ...] = ('ct_an', 'sa_an'),
    mask_filename: str = 'ocean_mask.nc',
) -> None:
    """
    Extrapolate 3D fields horizontally on each depth level.
    """
    ds_out = load_in_double_precision(in_filename, field_names=field_names)

    ocean_mask = None
    if use_ocean_mask:
        with xr.open_dataset(mask_filename) as ds_mask:
            ocean_mask = ds_mask.ocean_mask.values.astype(bool)

    ndepth = ds_out.sizes['depth']
    for depth_index in range(ndepth):
        logger.info(f'  Horizontal fill for depth {depth_index + 1}/{ndepth}')
        level_mask = (
            ocean_mask[depth_index, :, :] if ocean_mask is not None else None
        )
        ds_level = extrap_level_dataset(
            ds_level=ds_out.isel(depth=depth_index),
            ocean_mask=level_mask,
            threshold=threshold,
            field_names=field_names,
        )
        for field_name in field_names:
            ds_out[field_name][depth_index, :, :] = ds_level[field_name]

    ds_out = add_cf_conventions(drop_dangling_references(ds_out))
    write_netcdf(ds_out, out_filename)


def extrap_vert_dataset(
    in_filename: str,
    out_filename: str,
    use_ocean_mask: bool,
    field_names: tuple[str, ...] = ('ct_an', 'sa_an'),
    mask_filename: str = 'ocean_mask.nc',
) -> None:
    """
    Extrapolate 3D fields vertically downward from shallower depths.
    """
    ds_out = load_in_double_precision(in_filename, field_names=field_names)

    ocean_mask = None
    if use_ocean_mask:
        with xr.open_dataset(mask_filename) as ds_mask:
            ocean_mask = ds_mask.ocean_mask.values.astype(bool)

    ndepth = ds_out.sizes['depth']
    for field_name in field_names:
        field = ds_out[field_name].values
        for depth_index in range(1, ndepth):
            mask = np.isnan(field[depth_index, :, :])
            if ocean_mask is not None:
                mask = np.logical_and(mask, ocean_mask[depth_index, :, :])
            field[depth_index, :, :][mask] = field[depth_index - 1, :, :][mask]

    ds_out = add_cf_conventions(drop_dangling_references(ds_out))
    write_netcdf(ds_out, out_filename)


def extrap_level_dataset(
    ds_level: xr.Dataset,
    ocean_mask: np.ndarray | None,
    threshold: float,
    field_names: tuple[str, ...] = ('ct_an', 'sa_an'),
) -> xr.Dataset:
    """
    Extrapolate one horizontal level in ``ds_level`` across missing cells.
    """
    fields = {
        name: ds_level[name].values.astype(np.float64, copy=True)
        for name in field_names
    }
    filled = extrap_2d_fields(
        fields=fields, ocean_mask=ocean_mask, threshold=threshold
    )
    for name, values in filled.items():
        ds_level[name] = (ds_level[name].dims, values)
    return ds_level


def extrap_2d_fields(
    fields: dict[str, np.ndarray],
    ocean_mask: np.ndarray | None,
    threshold: float,
) -> dict[str, np.ndarray]:
    """
    Extrapolate one or more co-located 2D ``(lat, lon)`` fields horizontally.
    """
    kernel = get_extrap_kernel()
    first_field = next(iter(fields.values()))
    valid = np.isfinite(first_field)
    for values in fields.values():
        valid = np.logical_and(valid, np.isfinite(values))
    orig_mask = valid.copy()
    invalid_after_fill = (
        np.logical_not(np.logical_or(valid, ocean_mask))
        if ocean_mask is not None
        else None
    )

    work = {
        name: arr.astype(np.float64, copy=True) for name, arr in fields.items()
    }
    nlon = first_field.shape[1]
    lon_with_halo = np.array([nlon - 2, nlon - 1] + list(range(nlon)) + [0, 1])
    lon_no_halo = list(range(2, nlon + 2))

    prev_fill_count = 0
    while True:
        valid_weight_sum = extrap_with_halo(
            field=valid.astype(float),
            kernel=kernel,
            valid=valid,
            lon_with_halo=lon_with_halo,
            lon_no_halo=lon_no_halo,
        )
        if invalid_after_fill is not None:
            valid_weight_sum[invalid_after_fill] = 0.0

        new_valid = valid_weight_sum > threshold
        fill_mask = np.logical_and(new_valid, np.logical_not(orig_mask))
        fill_count = int(np.count_nonzero(fill_mask))
        if fill_count == prev_fill_count:
            break

        for field_values in work.values():
            field_extrap = extrap_with_halo(
                field=field_values,
                kernel=kernel,
                valid=valid,
                lon_with_halo=lon_with_halo,
                lon_no_halo=lon_no_halo,
            )
            field_values[fill_mask] = (
                field_extrap[fill_mask] / valid_weight_sum[fill_mask]
            )

        valid = new_valid
        prev_fill_count = fill_count

    if invalid_after_fill is not None:
        for field_values in work.values():
            field_values[invalid_after_fill] = np.nan
    return work


def get_extrap_kernel() -> np.ndarray:
    """
    Build the 3x3 Gaussian-like horizontal averaging kernel.
    """
    coordinates = np.arange(-1, 2)
    x, y = np.meshgrid(coordinates, coordinates)
    return np.exp(-0.5 * (x**2 + y**2))


def load_in_double_precision(
    filename: str, field_names: tuple[str, ...] = ('ct_an', 'sa_an')
) -> xr.Dataset:
    """
    Load a hydrography dataset with ``field_names`` promoted to ``float64``.
    """
    with xr.open_dataset(filename, decode_times=False) as ds:
        ds_loaded = ds.load()
    for field_name in field_names:
        if field_name in ds_loaded:
            ds_loaded[field_name] = ds_loaded[field_name].astype(np.float64)
    return ds_loaded


def extrap_with_halo(
    field: np.ndarray,
    kernel: np.ndarray,
    valid: np.ndarray,
    lon_with_halo: np.ndarray,
    lon_no_halo: list[int],
) -> np.ndarray:
    """
    Convolve a 2D field with ``kernel`` using a periodic longitude halo.
    """
    masked_field = field.copy()
    masked_field[np.logical_not(valid)] = 0.0
    field_with_halo = masked_field[:, lon_with_halo]
    field_extrap = convolve2d(field_with_halo, kernel, mode='same')
    return field_extrap[:, lon_no_halo]
