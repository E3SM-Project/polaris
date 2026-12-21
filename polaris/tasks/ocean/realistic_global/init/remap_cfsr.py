import os

import xarray as xr
from mpas_tools.io import write_netcdf

from polaris import Step
from polaris.cf import add_cf_conventions, drop_dangling_references


class RemapCfsrStep(Step):
    """
    A step for applying the CFSR mapping weights built by
    :py:class:`.CfsrMapStep`, remapping the extrapolated CFSR hydrography
    product (and optional SSH) from the 0.5-degree latitude-longitude grid
    to MPAS cell centers.
    """

    output_filename = 'cfsr_on_mesh.nc'

    def __init__(self, component, subdir, extrapolate_step, cfsr_map_step):
        super().__init__(
            component=component,
            name='remap_cfsr',
            subdir=subdir,
            ntasks=1,
            min_tasks=1,
        )
        self.extrapolate_step = extrapolate_step
        self.cfsr_map_step = cfsr_map_step
        self.add_dependency(cfsr_map_step, name='cfsr_map')
        self.add_output_file(self.output_filename)
        self.add_cf_check(self.output_filename)

    def setup(self):
        """
        Declare the extrapolated CFSR input file.
        """
        super().setup()
        self.add_input_file(
            filename='cfsr_extrap.nc',
            work_dir_target=os.path.join(
                self.extrapolate_step.path,
                self.extrapolate_step.output_filename,
            ),
        )

    def run(self):
        """
        Remap CFSR CT, SA, and optional SSH to MPAS cell centers.
        """
        logger = self.logger
        remapper = self.dependencies['cfsr_map'].remapper

        variable_list = ['ct_an', 'sa_an']
        ssh_mode = (
            self.config.get('realistic_global_init', 'cfsr_ssh_mode').strip()
            if self.config.has_option('realistic_global_init', 'cfsr_ssh_mode')
            else 'cfsr'
        )
        with xr.open_dataset('cfsr_extrap.nc', decode_times=False) as ds_in:
            if ssh_mode == 'cfsr' and 'ssh' in ds_in:
                variable_list.append('ssh')

        remapper.ncremap(
            in_filename='cfsr_extrap.nc',
            out_filename='cfsr_on_mesh_raw.nc',
            variable_list=variable_list,
            logger=logger,
        )

        with xr.open_dataset('cfsr_on_mesh_raw.nc') as ds_raw:
            ds_out = self._postprocess_remapped_output(ds_raw.load())
        ds_out = add_cf_conventions(drop_dangling_references(ds_out))
        write_netcdf(ds_out, self.output_filename)

    @staticmethod
    def _postprocess_remapped_output(ds):
        if 'ncol' in ds.dims:
            ds = ds.rename({'ncol': 'nCells'})

        keep_vars = [v for v in ('ct_an', 'sa_an', 'ssh') if v in ds]
        ds_out = ds[keep_vars]

        if 'depth' in ds.coords and 'depth' not in ds_out.coords:
            ds_out = ds_out.assign_coords(depth=ds['depth'])

        for var in keep_vars:
            ds_out[var].attrs = ds[var].attrs

        return ds_out
