import numpy as np
import xarray as xr
from mpas_tools.io import write_netcdf

from polaris import Step
from polaris.tasks.ocean.realistic_global.hydrography.extrapolate import (
    extrap_horiz_dataset,
    extrap_level_dataset,
    extrap_vert_dataset,
    extrap_with_halo,
    get_extrap_kernel,
    load_in_double_precision,
    make_3d_ocean_mask,
)

from .month import get_month_abbreviation, get_woa23_month


class ExtrapolateStep(Step):
    """
    A step for extrapolating WOA23 into missing ocean, land and ice regions.
    """

    def __init__(self, component, subdir, combine_step, combine_topo_step):
        """
        Create the step.

        Parameters
        ----------
        component : polaris.Component
            The component the step belongs to.

        subdir : str
            The subdirectory for the step.

        combine_step : polaris.Step
            The step that produces the combined WOA23 dataset.

        combine_topo_step : polaris.Step
            The cached ``e3sm/init`` step that produces combined topography on
            the WOA23 grid.
        """
        super().__init__(
            component=component,
            name='extrapolate',
            subdir=subdir,
            ntasks=1,
            min_tasks=1,
        )
        self.combine_step = combine_step
        self.combine_topo_step = combine_topo_step
        # this is an expensive step so cache it by default
        self.default_cached = True

    @property
    def output_filename(self):
        """
        The name of the extrapolated WOA23 file for the configured month.
        """
        month_name = get_month_abbreviation(get_woa23_month(self.config))
        return f'woa23_decav_0.25_{month_name}_extrap.nc'

    def setup(self):
        """
        Set up input and output files for the step.
        """
        super().setup()
        self.add_input_file(
            filename='woa.nc',
            work_dir_target=(
                f'{self.combine_step.path}/{self.combine_step.output_filename}'
            ),
        )
        self.add_input_file(
            filename='topography.nc',
            work_dir_target=(
                f'{self.combine_topo_step.path}/'
                f'{self.combine_topo_step.combined_filename}'
            ),
        )
        self.add_output_file(filename=self.output_filename)
        self.add_cf_check(self.output_filename)

    def run(self):
        """
        Extrapolate WOA23 horizontally and vertically in two stages.
        """
        logger = self.logger
        logger.info('Building a 3D ocean mask on the WOA23 grid')
        self._make_3d_ocean_mask()

        logger.info('Horizontally extrapolating within the ocean mask')
        self._extrap_horiz(
            in_filename='woa.nc',
            out_filename='woa_extrap_ocean_horiz.nc',
            use_ocean_mask=True,
        )

        logger.info('Vertically extrapolating within the ocean mask')
        self._extrap_vert(
            in_filename='woa_extrap_ocean_horiz.nc',
            out_filename='woa_extrap_ocean.nc',
            use_ocean_mask=True,
        )

        logger.info('Horizontally extrapolating into land and grounded ice')
        self._extrap_horiz(
            in_filename='woa_extrap_ocean.nc',
            out_filename='woa_extrap_horiz.nc',
            use_ocean_mask=False,
        )

        logger.info('Vertically extrapolating into land and grounded ice')
        self._extrap_vert(
            in_filename='woa_extrap_horiz.nc',
            out_filename='woa_extrap.nc',
            use_ocean_mask=False,
        )

        self._write_product(in_filename='woa_extrap.nc')
        logger.info(f'Wrote {self.output_filename}')

    def _write_product(self, in_filename):
        """
        Write the extrapolated product in single precision with the month it
        represents.
        """
        with xr.open_dataset(in_filename, decode_times=False) as ds:
            ds_out = ds.load()
        for field_name in ['ct_an', 'sa_an']:
            ds_out[field_name] = ds_out[field_name].astype(np.float32)
        ds_out.attrs['month'] = get_woa23_month(self.config)
        write_netcdf(ds_out, self.output_filename)

    @staticmethod
    def _make_3d_ocean_mask():
        make_3d_ocean_mask(
            hydro_filename='woa.nc',
            topo_filename='topography.nc',
            out_filename='ocean_mask.nc',
        )

    def _extrap_horiz(self, in_filename, out_filename, use_ocean_mask):
        extrap_horiz_dataset(
            in_filename=in_filename,
            out_filename=out_filename,
            use_ocean_mask=use_ocean_mask,
            threshold=self.config.getfloat('woa23', 'extrap_threshold'),
            logger=self.logger,
        )

    def _extrap_vert(self, in_filename, out_filename, use_ocean_mask):
        extrap_vert_dataset(
            in_filename=in_filename,
            out_filename=out_filename,
            use_ocean_mask=use_ocean_mask,
        )

    @staticmethod
    def _extrap_level(ds_level, ocean_mask, threshold):
        return extrap_level_dataset(
            ds_level=ds_level,
            ocean_mask=ocean_mask,
            threshold=threshold,
        )

    @staticmethod
    def _get_kernel():
        return get_extrap_kernel()


def _load_in_double_precision(filename):
    return load_in_double_precision(filename)


def _extrap_with_halo(field, kernel, valid, lon_with_halo, lon_no_halo):
    return extrap_with_halo(field, kernel, valid, lon_with_halo, lon_no_halo)
