import os

import xarray as xr
from mpas_tools.io import write_netcdf

from polaris import Step
from polaris.tasks.ocean.realistic_global.init.remap_shortwave_extinction import (  # noqa: E501
    OMEGA_VAR_NAMES,
    SHORTWAVE_EXTINCTION_COEFFS_FILENAME,
)

#: The fields Omega reads from its initial state at startup.
STATE_VARS = [
    'NormalVelocity',
    'PseudoThickness',
    'SurfacePressure',
    'Temperature',
    'Salinity',
]

#: The shortwave extinction coefficients Omega's ``ShortwaveExtinctionIn``
#: stream reads.
EXTINCTION_VARS = list(OMEGA_VAR_NAMES.values())


class OmegaInitialConditionStep(Step):
    """
    A step for building the Omega initial condition from either the final
    dynamic-adjustment restart (WOA23) or ``initial_state`` directly (CFSR).
    """

    def __init__(
        self,
        component,
        subdir,
        init_step,
        forward_step=None,
        check_step=None,
        extinction_step=None,
        restart_filename=None,
        name='ocean_initial_condition',
    ):
        if extinction_step is None:
            raise ValueError(
                'OmegaInitialConditionStep requires extinction_step.'
            )
        super().__init__(component=component, name=name, subdir=subdir)
        self.init_step = init_step
        self.forward_step = forward_step
        self.check_step = check_step
        self.extinction_step = extinction_step

        for filename in ['mesh.nc', 'vert_coord.nc']:
            self.add_input_file(
                filename=filename,
                work_dir_target=os.path.join(init_step.path, filename),
            )
        self.add_input_file(
            filename=SHORTWAVE_EXTINCTION_COEFFS_FILENAME,
            work_dir_target=os.path.join(
                extinction_step.path, SHORTWAVE_EXTINCTION_COEFFS_FILENAME
            ),
        )
        if forward_step is not None:
            if check_step is None or restart_filename is None:
                raise ValueError(
                    'forward_step requires check_step and restart_filename.'
                )
            self._state_filename = 'restart.nc'
            self.add_input_file(
                filename=self._state_filename,
                work_dir_target=os.path.normpath(
                    os.path.join(forward_step.path, restart_filename)
                ),
            )
            self.add_dependency(forward_step, forward_step.name)
            self.add_dependency(check_step, check_step.name)
        else:
            self._state_filename = 'init.nc'
            self.add_input_file(
                filename=self._state_filename,
                work_dir_target=os.path.join(init_step.path, 'init.nc'),
            )
        self.add_output_file(filename='ocean_initial_condition.nc')

    def run(self):
        """
        Merge the mesh, vertical coordinate, ocean state, and shortwave
        extinction coefficients.
        """
        super().run()
        with xr.open_dataset('mesh.nc') as ds_mesh:
            ds_out = ds_mesh.load()
        with xr.open_dataset('vert_coord.nc') as ds_vert:
            ds_out = ds_out.merge(ds_vert.load())
        with xr.open_dataset(self._state_filename) as ds_state_in:
            missing = [var for var in STATE_VARS if var not in ds_state_in]
            if missing:
                raise ValueError(
                    f'The ocean state file has no {", ".join(missing)}.'
                )
            ds_state = ds_state_in[STATE_VARS].load()

        ds_state = ds_state.drop_vars('time', errors='ignore')
        ds_out = ds_out.merge(ds_state)

        with xr.open_dataset(SHORTWAVE_EXTINCTION_COEFFS_FILENAME) as ds_ext:
            missing = [var for var in EXTINCTION_VARS if var not in ds_ext]
            if missing:
                raise ValueError(
                    f'{SHORTWAVE_EXTINCTION_COEFFS_FILENAME} has no '
                    f'{", ".join(missing)}.'
                )
            ds_out = ds_out.merge(ds_ext[EXTINCTION_VARS].load())

        for attr in list(ds_out.attrs):
            if attr.startswith('config_') or attr == 'SimulationTime':
                ds_out.attrs.pop(attr)

        write_netcdf(ds_out, 'ocean_initial_condition.nc')
