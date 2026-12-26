import os

import gsw
import numpy as np
import xarray as xr
from mpas_tools.io import write_netcdf

from polaris import Step
from polaris.cf import add_cf_conventions, drop_dangling_references
from polaris.ocean.cfsr.cycle import (
    cleanup_staged_cfsr_input,
    format_cfsr_cycle,
    get_cfsr_year_month,
    stage_cfsr_input_at_setup,
)
from polaris.ocean.cfsr.source import read_cfsr_ssh_grid, read_cfsr_ts


class PrepareStep(Step):
    """
    A step for converting a day-1 00Z CFSR/CFSv2 ocean cycle into canonical
    single-precision TEOS-10 hydrography (and optional SSH) on a sorted
    0.5-degree latitude-longitude grid.
    """

    def __init__(self, component, subdir):
        super().__init__(
            component=component,
            name='prepare',
            subdir=subdir,
            ntasks=1,
            min_tasks=1,
        )
        self.default_cached = False
        self._source_filename = 'cfsr_source.grib2'

    @property
    def output_filename(self) -> str:
        """
        The name of the prepared CFSR file for the configured year and month.
        """
        year, month = get_cfsr_year_month(self.config)
        cycle = format_cfsr_cycle(year, month)
        return f'cfsr_combined_{cycle}.nc'

    def setup(self):
        """
        Declare output files for the configured cycle.
        """
        super().setup()
        self.add_output_file(filename=self.output_filename)
        self.add_cf_check(self.output_filename)

    def process_inputs_and_outputs(self):
        """
        Stage and validate the CFSR source file on the login node during setup.
        """
        if not self.cached:
            self._source_filename = stage_cfsr_input_at_setup(self)
        super().process_inputs_and_outputs()

    def run(self):
        """
        Convert CFSR potential temperature, practical salinity, and optional
        SSH onto a sorted [-180, 180) x [-90, 90) TEOS-10 NetCDF dataset.
        """
        logger = self.logger
        year, month = get_cfsr_year_month(self.config)
        cycle = format_cfsr_cycle(year, month)
        include_ssh = self.config.getboolean('cfsr', 'include_ssh')

        source_path = self._find_staged_source()
        logger.info(
            f'Preparing CFSR hydrography for {year:04d}-{month:02d} '
            f'from {source_path}'
        )

        depth, src_lat, src_lon, temp_pt, salt_sp, src_meta = read_cfsr_ts(
            source_path
        )
        lat_sorted, lon_sorted, temp_sorted = _sort_and_roll_3d(
            src_lat, src_lon, temp_pt
        )
        _, _, salt_sorted = _sort_and_roll_3d(src_lat, src_lon, salt_sp)

        ct, sa = _to_canonical_teos10(
            depth=depth,
            lat=lat_sorted,
            lon=lon_sorted,
            potential_temp=temp_sorted,
            practical_salinity=salt_sorted,
        )

        ds_out = _build_coord_dataset(
            depth=depth, lat=lat_sorted, lon=lon_sorted
        )
        ds_out['ct_an'] = xr.DataArray(
            data=ct.astype(np.float32),
            dims=('depth', 'lat', 'lon'),
            attrs={
                'standard_name': 'sea_water_conservative_temperature',
                'long_name': 'conservative temperature',
                'units': 'degC',
            },
        )
        ds_out['sa_an'] = xr.DataArray(
            data=sa.astype(np.float32),
            dims=('depth', 'lat', 'lon'),
            attrs={
                'standard_name': 'sea_water_absolute_salinity',
                'long_name': 'absolute salinity',
                'units': 'g kg-1',
            },
        )

        has_ssh = 0
        if include_ssh:
            ssh_lat, ssh_lon, ssh_vals, ssh_meta = read_cfsr_ssh_grid(
                source_path, source_time_metadata=src_meta
            )
            ssh_lat_s, ssh_lon_s, ssh_3d = _sort_and_roll_3d(
                ssh_lat, ssh_lon, ssh_vals[np.newaxis, :, :]
            )
            if not (
                np.allclose(ssh_lat_s, lat_sorted)
                and np.allclose(ssh_lon_s, lon_sorted)
            ):
                raise ValueError(
                    'CFSR surface SSH grid does not match subsurface T/S grid.'
                )
            ds_out['ssh'] = xr.DataArray(
                data=ssh_3d[0].astype(np.float32),
                dims=('lat', 'lon'),
                attrs={
                    'standard_name': 'sea_surface_height_above_geoid',
                    'long_name': 'sea surface height',
                    'units': 'm',
                },
            )
            ds_out.attrs.update(ssh_meta)
            has_ssh = 1

        ds_out.attrs['year'] = year
        ds_out.attrs['month'] = month
        ds_out.attrs['cfsr_cycle'] = cycle
        ds_out.attrs['has_ssh'] = has_ssh
        ds_out.attrs.update(src_meta)

        ds_out = add_cf_conventions(drop_dangling_references(ds_out))
        write_netcdf(ds_out, self.output_filename)
        cleanup_staged_cfsr_input(self, local_filename=self._source_filename)
        logger.info(f'Wrote {self.output_filename}')

    def _find_staged_source(self) -> str:
        for candidate in (
            self._source_filename,
            'cfsr_source.grib2',
            'cfsr_source.nc',
        ):
            if os.path.exists(candidate):
                return candidate
        raise FileNotFoundError(
            'Staged CFSR source file not found in step work directory.'
        )


def _sort_and_roll_3d(
    lat: np.ndarray, lon: np.ndarray, data: np.ndarray
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    lat_order = np.argsort(lat)
    lat_sorted = lat[lat_order]

    lon_180 = np.mod(lon + 180.0, 360.0) - 180.0
    lon_order = np.argsort(lon_180)
    lon_sorted = lon_180[lon_order]

    out = data[:, lat_order, :][:, :, lon_order]
    return lat_sorted, lon_sorted, out


def _to_canonical_teos10(
    depth: np.ndarray,
    lat: np.ndarray,
    lon: np.ndarray,
    potential_temp: np.ndarray,
    practical_salinity: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    lon_2d, lat_2d = np.meshgrid(lon, lat)
    ct = np.full(potential_temp.shape, np.nan, dtype=np.float64)
    sa = np.full(practical_salinity.shape, np.nan, dtype=np.float64)

    for k in range(depth.size):
        pt_k = potential_temp[k]
        sp_k = practical_salinity[k]
        mask = np.isfinite(pt_k) & np.isfinite(sp_k)
        if not mask.any():
            continue
        p_dbar = gsw.p_from_z(-float(depth[k]), lat_2d[mask])
        sa_k = gsw.SA_from_SP(sp_k[mask], p_dbar, lon_2d[mask], lat_2d[mask])
        ct_k = gsw.CT_from_pt(sa_k, pt_k[mask])
        sa[k][mask] = sa_k
        ct[k][mask] = ct_k

    return ct, sa


def _build_coord_dataset(
    depth: np.ndarray, lat: np.ndarray, lon: np.ndarray
) -> xr.Dataset:
    lat_bnds = _regular_bounds(lat, min_bound=-90.0, max_bound=90.0)
    lon_bnds = _regular_bounds(lon, min_bound=-180.0, max_bound=180.0)
    depth_bnds = _depth_bounds(depth)

    ds = xr.Dataset(
        coords={
            'depth': (
                'depth',
                depth.astype(np.float32),
                {
                    'standard_name': 'depth',
                    'long_name': 'depth',
                    'units': 'm',
                    'positive': 'down',
                    'axis': 'Z',
                    'bounds': 'depth_bnds',
                },
            ),
            'lat': (
                'lat',
                lat.astype(np.float32),
                {
                    'standard_name': 'latitude',
                    'long_name': 'latitude',
                    'units': 'degrees_north',
                    'axis': 'Y',
                    'bounds': 'lat_bnds',
                },
            ),
            'lon': (
                'lon',
                lon.astype(np.float32),
                {
                    'standard_name': 'longitude',
                    'long_name': 'longitude',
                    'units': 'degrees_east',
                    'axis': 'X',
                    'bounds': 'lon_bnds',
                },
            ),
        }
    )
    ds['depth_bnds'] = (('depth', 'nbounds'), depth_bnds.astype(np.float32))
    ds['lat_bnds'] = (('lat', 'nbounds'), lat_bnds.astype(np.float32))
    ds['lon_bnds'] = (('lon', 'nbounds'), lon_bnds.astype(np.float32))
    return ds


def _regular_bounds(
    centers: np.ndarray, min_bound: float, max_bound: float
) -> np.ndarray:
    edges = np.empty(centers.size + 1, dtype=np.float64)
    if centers.size == 1:
        edges[0] = min_bound
        edges[1] = max_bound
    else:
        mid = 0.5 * (centers[:-1] + centers[1:])
        edges[1:-1] = mid
        edges[0] = max(min_bound, centers[0] - 0.5 * (centers[1] - centers[0]))
        edges[-1] = min(
            max_bound, centers[-1] + 0.5 * (centers[-1] - centers[-2])
        )
    return np.column_stack([edges[:-1], edges[1:]])


def _depth_bounds(depth: np.ndarray) -> np.ndarray:
    edges = np.empty(depth.size + 1, dtype=np.float64)
    edges[0] = 0.0
    if depth.size == 1:
        edges[1] = 2.0 * depth[0]
    else:
        edges[1:-1] = 0.5 * (depth[:-1] + depth[1:])
        edges[-1] = depth[-1] + 0.5 * (depth[-1] - depth[-2])
    return np.column_stack([edges[:-1], edges[1:]])
