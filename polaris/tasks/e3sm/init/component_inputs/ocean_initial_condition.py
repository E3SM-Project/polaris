import os

import xarray as xr
from mpas_tools.io import write_netcdf

from polaris import Step
from polaris.tasks.e3sm.init.component_inputs.ocean_mesh import (
    _add_ref_layer_thickness,
    _add_zmid,
)


class OceanInitialConditionStep(Step):
    """
    A step for staging the MPAS-Ocean initial condition.

    When ``forward_step`` is provided (WOA23 climatology workflow), stages the
    final dynamic-adjustment stage's restart.  When ``forward_step`` is
    ``None`` (CFSR synoptic workflow), skips dynamic adjustment and combines
    ``initial_state``'s ``mesh.nc`` and ``init.nc`` directly into a
    self-contained E3SM initial condition.
    """

    def __init__(
        self,
        component,
        subdir,
        forward_step=None,
        check_step=None,
        restart_filename=None,
        init_step=None,
        name='ocean_initial_condition',
    ):
        super().__init__(component=component, name=name, subdir=subdir)
        self.forward_step = forward_step
        self.check_step = check_step
        self.restart_filename = restart_filename
        self.init_step = init_step

        if forward_step is not None:
            if check_step is None or restart_filename is None:
                raise ValueError(
                    'forward_step requires check_step and restart_filename.'
                )
            self.add_input_file(
                filename='restart.nc',
                work_dir_target=os.path.join(
                    os.path.dirname(forward_step.path), restart_filename
                ),
            )
            self.add_dependency(forward_step, forward_step.name)
            self.add_dependency(check_step, check_step.name)
        else:
            if init_step is None:
                raise ValueError(
                    'OceanInitialConditionStep requires init_step when '
                    'forward_step is None.'
                )
            for filename in ('mesh.nc', 'init.nc'):
                self.add_input_file(
                    filename=filename,
                    work_dir_target=os.path.join(init_step.path, filename),
                )

        self.add_output_file(filename='ocean_initial_condition.nc')

    def run(self):
        """
        Stage either the adjusted restart or the unadjusted initial state.
        """
        super().run()

        if self.forward_step is not None:
            with xr.open_dataset('restart.nc') as ds_in:
                ds_out = ds_in.load()
        else:
            with xr.open_dataset('mesh.nc') as ds_mesh:
                ds_out = ds_mesh.load()
            with xr.open_dataset('init.nc') as ds_init:
                ds_out = ds_out.merge(ds_init.load())
            if (
                'refBottomDepth' in ds_out
                and 'refLayerThickness' not in ds_out
            ):
                ds_out = _add_ref_layer_thickness(ds_out)
            if 'zMid' not in ds_out:
                ds_out = _add_zmid(ds_out)
            for attr in list(ds_out.attrs):
                if attr.startswith('config_'):
                    ds_out.attrs.pop(attr)

        if 'xtime' in ds_out:
            ds_out = ds_out.drop_vars('xtime')

        write_netcdf(ds_out, 'ocean_initial_condition.nc')
