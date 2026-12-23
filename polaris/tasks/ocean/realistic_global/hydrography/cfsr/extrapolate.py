import numpy as np
import xarray as xr
from mpas_tools.io import write_netcdf

from polaris import Step
from polaris.cf import add_cf_conventions, drop_dangling_references
from polaris.ocean.cfsr.cycle import format_cfsr_cycle, get_cfsr_year_month
from polaris.tasks.ocean.realistic_global.hydrography.extrapolate import (
    coarsen_topography_to_grid,
    extrap_2d_fields,
    extrap_horiz_dataset,
    extrap_vert_dataset,
    make_3d_ocean_mask,
)


class ExtrapolateStep(Step):
    """
    A step for extrapolating CFSR hydrography (and optional surface SSH) into
    missing ocean, land, and grounded-ice regions.
    """

    def __init__(self, component, subdir, prepare_step, combine_topo_step):
        super().__init__(
            component=component,
            name='extrapolate',
            subdir=subdir,
            ntasks=1,
            min_tasks=1,
        )
        self.prepare_step = prepare_step
        self.combine_topo_step = combine_topo_step
        self.default_cached = False

    @property
    def output_filename(self) -> str:
        """
        The name of the extrapolated CFSR product for the configured cycle.
        """
        year, month = get_cfsr_year_month(self.config)
        cycle = format_cfsr_cycle(year, month)
        return f'cfsr_0.5_{cycle}_extrap.nc'

    def setup(self):
        """
        Set up input and output files for the configured CFSR cycle.
        """
        super().setup()
        self.add_input_file(
            filename='cfsr.nc',
            work_dir_target=(
                f'{self.prepare_step.path}/{self.prepare_step.output_filename}'
            ),
        )
        self.add_input_file(
            filename='topography_0.25.nc',
            work_dir_target=(
                f'{self.combine_topo_step.path}/'
                f'{self.combine_topo_step.combined_filename}'
            ),
        )
        self.add_output_file(filename=self.output_filename)
        self.add_cf_check(self.output_filename)

    def run(self):
        """
        Coarsen cached 0.25-degree topography to the CFSR grid and extrapolate
        3D tracers and optional 2D SSH.
        """
        logger = self.logger
        threshold = self.config.getfloat('cfsr', 'extrap_threshold')

        logger.info('Coarsening 0.25-degree topography to the CFSR grid')
        self._build_cfsr_topography_and_mask()

        logger.info('Horizontally extrapolating within the ocean mask')
        extrap_horiz_dataset(
            in_filename='cfsr.nc',
            out_filename='cfsr_extrap_ocean_horiz.nc',
            use_ocean_mask=True,
            threshold=threshold,
            logger=logger,
        )

        logger.info('Vertically extrapolating within the ocean mask')
        extrap_vert_dataset(
            in_filename='cfsr_extrap_ocean_horiz.nc',
            out_filename='cfsr_extrap_ocean.nc',
            use_ocean_mask=True,
        )

        logger.info('Horizontally extrapolating into land and grounded ice')
        extrap_horiz_dataset(
            in_filename='cfsr_extrap_ocean.nc',
            out_filename='cfsr_extrap_horiz.nc',
            use_ocean_mask=False,
            threshold=threshold,
            logger=logger,
        )

        logger.info('Vertically extrapolating into land and grounded ice')
        extrap_vert_dataset(
            in_filename='cfsr_extrap_horiz.nc',
            out_filename='cfsr_extrap.nc',
            use_ocean_mask=False,
        )

        self._write_product(in_filename='cfsr_extrap.nc', threshold=threshold)
        logger.info(f'Wrote {self.output_filename}')

    @staticmethod
    def _build_cfsr_topography_and_mask() -> None:
        with xr.open_dataset('cfsr.nc', decode_times=False) as ds_cfsr:
            target_lat = ds_cfsr.lat.values
            target_lon = ds_cfsr.lon.values
        with xr.open_dataset('topography_0.25.nc') as ds_topo_fine:
            ds_topo = coarsen_topography_to_grid(
                ds_topo=ds_topo_fine,
                target_lat=target_lat,
                target_lon=target_lon,
            )
            write_netcdf(ds_topo, 'topography.nc')

        make_3d_ocean_mask(
            hydro_filename='cfsr.nc',
            topo_filename='topography.nc',
            out_filename='ocean_mask.nc',
        )

    def _write_product(self, in_filename: str, threshold: float) -> None:
        year, month = get_cfsr_year_month(self.config)
        cycle = format_cfsr_cycle(year, month)
        with xr.open_dataset(in_filename, decode_times=False) as ds:
            ds_out = ds.load()

        if 'ssh' in ds_out:
            with xr.open_dataset('topography.nc') as ds_topo:
                ocean_2d = (ds_topo.ocean_mask.values >= 0.5) & (
                    ds_topo.base_elevation.values < 0.0
                )
            ssh_ocean = extrap_2d_fields(
                fields={'ssh': ds_out['ssh'].values},
                ocean_mask=ocean_2d,
                threshold=threshold,
            )['ssh']
            ssh_full = extrap_2d_fields(
                fields={'ssh': ssh_ocean},
                ocean_mask=None,
                threshold=threshold,
            )['ssh']
            ds_out['ssh'] = xr.DataArray(
                data=ssh_full.astype(np.float32),
                dims=ds_out['ssh'].dims,
                attrs=dict(ds_out['ssh'].attrs),
            )

        for field_name in ('ct_an', 'sa_an'):
            ds_out[field_name] = ds_out[field_name].astype(np.float32)

        ds_out.attrs['year'] = year
        ds_out.attrs['month'] = month
        ds_out.attrs['cfsr_cycle'] = cycle
        ds_out.attrs['has_ssh'] = 1 if 'ssh' in ds_out else 0
        ds_out = add_cf_conventions(drop_dangling_references(ds_out))
        write_netcdf(ds_out, self.output_filename)
