import time
from typing import Any, Dict

from polaris.mesh.planar import compute_planar_hex_nx_ny
from polaris.ocean.convergence import get_resolution_for_task
from polaris.ocean.convergence.forward import ConvergenceForward


class Forward(ConvergenceForward):
    """
    A step for performing forward ocean component runs as part of drying slope
    test cases.

    Attributes
    ----------
    resolution : float
        The resolution of the test case in km
    """

    def __init__(
        self,
        component,
        name,
        refinement_factor,
        subdir,
        init,
        damping_coeff,
        coord_type,
        method,
        refinement='both',
        drag_type='constant_and_rayleigh',
    ):
        """
        Create a new test case

        Parameters
        ----------
        component : polaris.Component
            The component the step belongs to

        subdir : str
            The subdirectory that the step belongs to

        init : polaris.Step
            The step which generates the mesh and initial condition

        damping_coeff : float
            the vertical coordinate type

        coord_type : str
            the vertical coordinate type

        method : str, optional
            The type of wetting and drying algorithm to use

        drag_type : str, optional
            The bottom drag type to apply as a namelist option
        """
        options: Dict[str, Any] = dict()
        if coord_type == 'single_layer':
            options['config_disable_thick_sflux'] = True
            options['config_disable_vel_hmix'] = True

        if method == 'ramp':
            options['config_zero_drying_velocity_ramp'] = True

        options['config_implicit_bottom_drag_type'] = drag_type
        # for drag types not specified here, defaults are used or given in
        # forward.yaml
        if drag_type == 'constant':
            options['config_implicit_constant_bottom_drag_coeff'] = 3.0e-3
        elif drag_type == 'constant_and_rayleigh':
            # update the damping coefficient to the requested value *after*
            # loading forward.yaml
            options['config_Rayleigh_damping_coeff'] = damping_coeff

        options['config_tidal_forcing_model'] = 'monochromatic'
        super().__init__(
            component=component,
            name=name,
            subdir=subdir,
            refinement_factor=refinement_factor,
            mesh=init,
            init=init,
            package='polaris.tasks.ocean.drying_slope',
            yaml_filename='forward.yaml',
            graph_target=f'{init.path}/culled_graph.info',
            output_filename='output.nc',
            init_filename='initial_state.nc',
            forcing=True,
            options={'mpas-ocean': options},
            validate_vars=['layerThickness', 'normalVelocity'],
        )
        self.add_input_file(
            filename='initial_state.nc',
            work_dir_target=f'{init.path}/initial_state.nc',
        )

    def setup(self):
        """
        TEMP: symlink initial condition to name hard-coded in Omega
        """
        config = self.config
        self.resolution = get_resolution_for_task(
            config, self.refinement_factor, refinement=self.refinement
        )
        super().setup()
        model = config.get('ocean', 'model')
        # TODO: remove as soon as Omega no longer hard-codes this file
        if model == 'omega':
            self.add_input_file(filename='OmegaMesh.nc', target='init.nc')

    def compute_cell_count(self):
        """
        Compute the approximate number of cells in the mesh, used to constrain
        resources

        Returns
        -------
        cell_count : int or None
            The approximate number of cells in the mesh
        """
        section = self.config['drying_slope_barotropic']
        lx = section.getfloat('lx')
        ly = section.getfloat('ly')
        nx, ny = compute_planar_hex_nx_ny(lx, ly, self.resolution)
        cell_count = nx * ny
        return cell_count

    def dynamic_model_config(self, at_setup):
        """
        Set the model time step from config options at setup and runtime

        Parameters
        ----------
        at_setup : bool
            Whether this method is being run during setup of the step, as
            opposed to at runtime
        """
        config = self.config
        section = config['drying_slope_barotropic']
        replacements = self.replacements or {}
        replacements.update(
            tidal_min=section.getfloat('right_bottom_depth') + 0.5,
            tidal_baseline=section.getfloat('right_tidal_height'),
        )
        self.replacements = replacements
        super().dynamic_model_config(at_setup=at_setup)
        options = dict()
        section = config['drying_slope']
        time_integrator = config.get('convergence_forward', 'time_integrator')
        options['config_time_integrator'] = time_integrator

        if time_integrator == 'RK4':
            dt_per_km = section.getfloat('rk4_dt_per_km')
        if time_integrator == 'split_explicit':
            dt_per_km = section.getfloat('split_dt_per_km')
            # btr_dt is also proportional to resolution
            btr_dt_per_km = config.getfloat('drying_slope', 'btr_dt_per_km')
            btr_dt = btr_dt_per_km * self.resolution
            options['config_btr_dt'] = time.strftime(
                '%H:%M:%S', time.gmtime(btr_dt)
            )
            self.btr_dt = btr_dt
        dt = dt_per_km * self.resolution
        # https://stackoverflow.com/a/1384565/7728169
        options['config_dt'] = time.strftime('%H:%M:%S', time.gmtime(dt))
        self.dt = dt

        section = self.config['drying_slope_barotropic']
        thin_film_thickness = section.getfloat('thin_film_thickness')

        options['config_drying_min_cell_height'] = thin_film_thickness
        options['config_zero_drying_velocity_ramp_hmin'] = thin_film_thickness
        options['config_zero_drying_velocity_ramp_hmax'] = (
            thin_film_thickness * 10.0
        )
        self.add_model_config_options(options=options)
