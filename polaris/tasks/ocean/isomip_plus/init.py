import numpy as np
import xarray as xr
from mpas_tools.io import open_dataset, write_netcdf
from mpas_tools.logging import LoggingContext
from mpas_tools.mesh.conversion import cull
from mpas_tools.mesh.creation.sort_mesh import sort_mesh
from mpas_tools.mesh.cull import cull_dataset

from polaris.constants import get_constant
from polaris.coriolis import add_coriolis_to_dataset
from polaris.model_step import make_graph_file
from polaris.ocean.eos import (
    compute_jm_density,
    compute_jm_pressure_from_depth,
)
from polaris.ocean.ice_shelf import (
    compute_freezing_temperature,
    compute_land_ice_draft_from_pressure,
)
from polaris.ocean.model import OceanIOStep
from polaris.ocean.vertical import init_vertical_coord, update_layer_thickness
from polaris.tasks.ocean.isomip_plus.mesh.xy import add_isomip_plus_xy

# the profiles used for the initial condition and for restoring in each
# experiment
PROFILES = {
    'ocean0': {'init': 'warm', 'restoring': 'warm'},
    'ocean1': {'init': 'cold', 'restoring': 'warm'},
    'ocean2': {'init': 'warm', 'restoring': 'cold'},
    'inception': {'init': 'warm', 'restoring': 'warm'},
    'wetting': {'init': 'warm', 'restoring': 'warm'},
    'drying': {'init': 'warm', 'restoring': 'warm'},
}


class Init(OceanIOStep):
    """
    A step for creating the mesh, initial condition and forcing for an
    ISOMIP+ task

    Attributes
    ----------
    experiment : str
        The ISOMIP+ experiment

    thin_film : bool
        Whether a thin film is present under grounded ice, as it is for
        experiments with time-varying geometry
    """

    def __init__(
        self, component, indir, culled_mesh, topo, experiment, thin_film
    ):
        """
        Create the step

        Parameters
        ----------
        component : polaris.Component
            The component the step belongs to

        indir : str
            The directory the step is in, to which ``name`` will be appended

        culled_mesh : polaris.Step
            The shared step that culled the mesh to the ISOMIP+ domain

        topo : polaris.Step
            The shared step that produced the task's topography on the culled
            mesh

        experiment : str
            The ISOMIP+ experiment

        thin_film : bool
            Whether a thin film is present under grounded ice, as it is for
            experiments with time-varying geometry
        """
        super().__init__(component=component, name='init', indir=indir)
        if experiment not in PROFILES:
            raise ValueError(f'Unexpected experiment {experiment}')
        self.experiment = experiment
        self.thin_film = thin_film

        self.add_input_file(
            filename='culled_mesh.nc',
            work_dir_target=f'{culled_mesh.path}/culled_mesh.nc',
        )
        self.add_input_file(
            filename='topography.nc',
            work_dir_target=f'{topo.path}/topography_remapped.nc',
        )
        self.add_output_file(filename='forcing.nc')
        if thin_film:
            self.add_output_file(filename='land_ice_forcing.nc')

    def setup(self):
        """
        Add the files the ocean model will read as outputs
        """
        super().setup()
        self.add_output_files_for_ocean_model_input(
            graph_filename='culled_graph.info'
        )

    def run(self):
        """
        Run this step of the task
        """
        config = self.config
        ds_mesh, ds_topo = self._cull_mesh()
        # the model files take their metadata from the ocean model's
        # attributes, not from those of the remapped topography
        ds_topo = ds_topo.drop_attrs()

        ds_mesh = add_coriolis_to_dataset(config, ds_mesh)
        mesh_filename = self.get_horiz_mesh_filename()
        self.write_horiz_mesh_dataset(ds_mesh, mesh_filename, config)
        make_graph_file(
            mesh_filename=mesh_filename, graph_filename='culled_graph.info'
        )

        if 'Time' in ds_topo.dims:
            ds_topo_init = ds_topo.isel(Time=0)
        else:
            ds_topo_init = ds_topo

        ds = self._compute_geometry(ds_mesh, ds_topo_init)
        init_vertical_coord(config, ds)
        # partial cells may have moved the bed, so the SSH is set from the
        # bed again
        self._set_ssh_from_bed(ds)
        self._compute_state(ds)

        self.write_vert_coord_dataset(
            ds, self.get_vert_coord_filename(), config
        )
        # the protocol's profiles are potential temperature and practical
        # salinity, MPAS-Ocean's own convention, whatever the EOS
        self.write_initial_state_dataset(
            ds,
            self.get_init_filename(),
            config,
            tracer_convention='mpas-ocean',
        )

        self._write_forcing(ds)
        if self.thin_film:
            self._write_land_ice_forcing(ds_topo)

    def _cull_mesh(self):
        """
        Remove cells that never hold ocean from the mesh and topography:
        cells without enough floating ice or open ocean, then columns too
        thin for wetting and drying and cells left without ocean neighbors.
        With a thin film, all cells are kept.
        """
        logger = self.logger
        ds_base = open_dataset('culled_mesh.nc')
        ds_topo = open_dataset('topography.nc')

        if self.thin_film:
            logger.info(
                f'Keeping all {ds_base.sizes["nCells"]} cells, with a thin '
                f'film under grounded ice'
            )
            return ds_base, ds_topo

        min_ocean_fraction = self.config.getfloat(
            'isomip_plus', 'min_ocean_fraction'
        )
        ocean_fraction = (
            ds_topo.landIceFloatingFraction + ds_topo.openOceanFraction
        )
        # NaN fractions compare as False, so cells without data are removed
        keep = ocean_fraction >= min_ocean_fraction
        logger.info(
            f'Keeping {int(keep.sum())} of {ds_base.sizes["nCells"]} cells '
            f'that hold ocean'
        )
        ds_mesh, ds_topo = self._cull_cells(ds_base, ds_topo, keep)

        # wetting and drying holds each active layer at its minimum
        # thickness, so a column thinner than that would start out partly
        # dry.  Treat such columns as grounded, along with cells left with
        # no ocean neighbors.
        too_thin = self._find_too_thin_columns(ds_mesh, ds_topo)
        n_cells = ds_mesh.sizes['nCells']
        cells_on_cell = ds_mesh.cellsOnCell.values - 1
        edge_index = np.arange(cells_on_cell.shape[1])
        valid = np.logical_and(
            edge_index[np.newaxis, :]
            < ds_mesh.nEdgesOnCell.values[:, np.newaxis],
            np.logical_and(cells_on_cell >= 0, cells_on_cell < n_cells),
        )
        neighbors = np.where(valid, cells_on_cell, 0)
        kept_neighbor = np.logical_and(valid, ~too_thin[neighbors])
        stranded = np.logical_and(~too_thin, ~kept_neighbor.any(axis=1))
        logger.info(
            f'Removing {int(too_thin.sum())} cells with columns too thin for '
            f'wetting and drying and {int(stranded.sum())} cells left '
            f'without ocean neighbors'
        )
        remove = np.logical_or(too_thin, stranded)
        if remove.any():
            keep = xr.DataArray(~remove, dims=('nCells',))
            ds_mesh, ds_topo = self._cull_cells(ds_mesh, ds_topo, keep)

        return ds_mesh, ds_topo

    def _cull_cells(self, ds_base, ds_topo, keep):
        """
        Cull the cells that are not kept from the mesh and topography
        """
        ds_mask = xr.Dataset()
        ds_mask['regionCellMasks'] = xr.where(keep, 0, 1).expand_dims(
            dim='nRegions', axis=1
        )

        with LoggingContext(name=__name__, logger=self.logger) as logger:
            ds_mesh = cull(ds_base, dsMask=ds_mask, logger=logger, dir='.')

        # sort the cell, edge and vertex indices for better performances
        ds_mesh = sort_mesh(ds_mesh)
        add_isomip_plus_xy(ds_mesh)

        ds_topo = cull_dataset(
            ds=ds_topo, ds_base_mesh=ds_base, ds_culled_mesh=ds_mesh
        )
        return ds_mesh, ds_topo

    def _find_too_thin_columns(self, ds_mesh, ds_topo):
        """
        Find the columns with less than the minimum thickness of wetting
        and drying in each active layer
        """
        if 'Time' in ds_topo.dims:
            ds_topo = ds_topo.isel(Time=0)
        ds = self._compute_geometry(ds_mesh, ds_topo)
        init_vertical_coord(self.config, ds)
        self._set_ssh_from_bed(ds)
        layer_thickness = self.config.getfloat(
            'isomip_plus', 'thin_film_layer_thickness'
        )
        level_count = ds.maxLevelCell - ds.minLevelCell + 1
        column_thickness = ds.ssh.isel(Time=0) + ds.bottomDepth
        return (column_thickness < layer_thickness * level_count).values

    def _compute_geometry(self, ds_mesh, ds_topo):
        """
        Compute the land-ice masks and fractions, pressure and bottom depth,
        and the SSH that init_vertical_coord() starts from
        """
        config = self.config
        section = config['isomip_plus']
        mask_variable = config.get('ssh_adjustment', 'mask_variable')

        ds = ds_mesh.copy()

        land_ice_fraction, floating_fraction, land_ice_mask = (
            self._mask_land_ice_fractions(ds_topo)
        )
        floating_mask = np.logical_and(land_ice_mask, floating_fraction > 0.0)

        ds['landIceMask'] = land_ice_mask.astype(int)
        ds['landIceFloatingMask'] = floating_mask.astype(int)
        ds['landIceFraction'] = land_ice_fraction
        ds['landIceFloatingFraction'] = floating_fraction
        ds['landIceGroundedFraction'] = ds_topo.landIceGroundedFraction
        ds['landIcePressure'] = ds_topo.landIcePressure

        min_ssh_adjust_fraction = section.getfloat(
            'min_ssh_adjust_land_ice_fraction'
        )
        ssh_adjust_mask = ds_topo.landIceFraction > min_ssh_adjust_fraction
        ds[mask_variable] = ssh_adjust_mask.astype(int)

        ds['bottomDepth'] = -ds_topo.bedrockTopography
        # init_vertical_coord() adds the Time dimension to ssh.  A thin film
        # is one layer thick until _set_ssh_from_bed() knows the layers.
        ds['ssh'] = self._get_ssh_from_bed(ds.landIcePressure, ds.bottomDepth)

        for var in [
            'landIceMask',
            'landIceFloatingMask',
            'landIceFraction',
            'landIceFloatingFraction',
            'landIceGroundedFraction',
            'landIcePressure',
        ]:
            ds[var] = ds[var].expand_dims(dim='Time', axis=0)

        return ds

    def _set_ssh_from_bed(self, ds):
        """
        Set the SSH, the draft and the thin-film mask from the bed that
        init_vertical_coord() leaves, and update the layer thicknesses to
        match
        """
        logger = self.logger
        land_ice_pressure = ds.landIcePressure.isel(Time=0)
        draft = self._draft_from_pressure(land_ice_pressure)
        if self.thin_film:
            # grounded ice is heavier than the water it would displace, so
            # the draft computed from its pressure is below the bed
            thin_film_mask = draft <= -ds.bottomDepth
            ds['thinFilmMask'] = thin_film_mask.astype(int)
            logger.info(
                f'{int(thin_film_mask.sum())} cells have a thin film under '
                f'grounded ice'
            )

        level_count = ds.maxLevelCell - ds.minLevelCell + 1
        ssh = self._get_ssh_from_bed(
            land_ice_pressure, ds.bottomDepth, level_count
        )
        raised = ssh > draft
        logger.info(
            f'Raised the SSH above the draft in {int(raised.sum())} cells '
            f'to keep the minimum column thickness'
        )
        ds['ssh'] = ssh
        update_layer_thickness(self.config, ds)
        ds['landIceDraft'] = ds.ssh

    def _get_ssh_from_bed(
        self, land_ice_pressure, bottom_depth, level_count=1
    ):
        """
        Get the SSH where ice with the prescribed pressure would float,
        raised where needed to keep the minimum column thickness above the
        bed.  With a thin film, that is the thin-film layer thickness in each
        of the ``level_count`` active layers, the column at which MPAS-Ocean
        caps the land-ice pressure in grounded cells.
        """
        section = self.config['isomip_plus']
        if self.thin_film:
            layer_thickness = section.getfloat('thin_film_layer_thickness')
            min_column_thickness = layer_thickness * level_count
        else:
            min_column_thickness = section.getfloat('min_column_thickness')
        draft = self._draft_from_pressure(land_ice_pressure)
        return np.maximum(draft, -bottom_depth + min_column_thickness)

    def _mask_land_ice_fractions(self, ds_topo):
        """
        Get the land-ice fractions, set to zero outside of the land-ice mask,
        and the mask itself
        """
        min_land_ice_fraction = self.config.getfloat(
            'isomip_plus', 'min_land_ice_fraction'
        )
        land_ice_fraction = ds_topo.landIceFraction
        land_ice_mask = land_ice_fraction > min_land_ice_fraction
        land_ice_fraction = land_ice_fraction.where(land_ice_mask, 0.0)
        floating_fraction = ds_topo.landIceFloatingFraction.where(
            land_ice_mask, 0.0
        )
        return land_ice_fraction, floating_fraction, land_ice_mask

    def _draft_from_pressure(self, land_ice_pressure):
        """
        Get the draft of floating ice with the given land-ice pressure
        """
        return compute_land_ice_draft_from_pressure(
            land_ice_pressure=land_ice_pressure,
            modify_mask=land_ice_pressure > 0.0,
        )

    def _compute_state(self, ds):
        """
        Compute the initial temperature, salinity and velocity
        """
        profile = PROFILES[self.experiment]['init']
        temperature, salinity = self._get_profiles(ds, profile)

        if self.thin_film:
            # thin-film cells hold fresh water at the freezing point
            thin_film_mask = ds.thinFilmMask == 1
            salinity = xr.where(thin_film_mask, 0.0, salinity)
            freezing_temp = compute_freezing_temperature(
                config=self.config,
                salinity=salinity,
                pressure=ds.landIcePressure,
            )
            temperature = xr.where(thin_film_mask, freezing_temp, temperature)
            temperature = temperature.transpose(
                'Time', 'nCells', 'nVertLevels'
            )
            salinity = salinity.transpose('Time', 'nCells', 'nVertLevels')

        ds['temperature'] = temperature
        ds['salinity'] = salinity

        normal_velocity = xr.zeros_like(ds.xEdge)
        normal_velocity, _ = xr.broadcast(normal_velocity, ds.refBottomDepth)
        normal_velocity = normal_velocity.transpose('nEdges', 'nVertLevels')
        ds['normalVelocity'] = normal_velocity.expand_dims(dim='Time', axis=0)

    def _get_profiles(self, ds, profile):
        """
        Get the temperature and salinity for the given profile at ``zMid``:
        linear in depth between the sea surface and the deepest ocean floor,
        or for a density-matched COLD profile, at a constant temperature with
        the WARM profile's in-situ density
        """
        section = self.config['isomip_plus']
        if profile == 'cold':
            cold_profile = section.get('cold_profile')
            if cold_profile == 'density_matched':
                return self._get_density_matched_cold_profile(ds)
            elif cold_profile != 'linear':
                raise ValueError(
                    f'Unexpected cold_profile {cold_profile}, expected '
                    f'linear or density_matched'
                )
        return self._get_linear_profiles(ds, profile)

    def _get_linear_profiles(self, ds, profile):
        """
        Get the temperature and salinity for the given profile, linear in
        depth between the sea surface and the deepest ocean floor
        """
        config = self.config
        section = config['isomip_plus']
        top_sal = section.getfloat(f'{profile}_top_sal')
        bot_sal = section.getfloat(f'{profile}_bot_sal')
        if section.get(f'{profile}_top_temp') == 'freezing':
            top_temp = self._get_surface_freezing_temperature(top_sal)
        else:
            top_temp = section.getfloat(f'{profile}_top_temp')
        bot_temp = section.getfloat(f'{profile}_bot_temp')

        max_bottom_depth = config.getfloat('vertical_grid', 'bottom_depth')
        frac = -ds.zMid / max_bottom_depth

        temperature = (1.0 - frac) * top_temp + frac * bot_temp
        salinity = (1.0 - frac) * top_sal + frac * bot_sal
        return temperature, salinity

    def _get_density_matched_cold_profile(self, ds):
        """
        Get a COLD profile at a constant temperature, the freezing point at
        the WARM profile's surface salinity, with the salinity that gives
        the WARM profile's in-situ density at each ``zMid``, from MPAS-Ocean's
        ``jm`` equation of state at the pressure of that depth
        """
        config = self.config
        eos_type = config.get('ocean', 'eos_type')
        if eos_type != 'teos-10':
            raise ValueError(
                f"A density-matched COLD profile needs MPAS-Ocean's jm "
                f'equation of state (eos_type = teos-10), not {eos_type}'
            )
        warm_temp, warm_sal = self._get_linear_profiles(ds, 'warm')
        top_sal = config.getfloat('isomip_plus', 'warm_top_sal')
        cold_temp = self._get_surface_freezing_temperature(top_sal)

        pressure = compute_jm_pressure_from_depth(-ds.zMid.values)
        warm_density = compute_jm_density(
            warm_temp.values, warm_sal.values, pressure
        )
        cold_sal = _solve_jm_salinity(
            cold_temp, warm_sal.values, pressure, warm_density
        )

        salinity = warm_sal.copy(data=cold_sal)
        temperature = xr.full_like(salinity, cold_temp)
        freezing_temp = self._get_surface_freezing_temperature(salinity)
        excess = float((freezing_temp - temperature).max())
        self.logger.info(
            f'COLD profile at {cold_temp:.6f} C, with salinity from '
            f'{float(salinity.min()):.6f} to {float(salinity.max()):.6f} '
            f'PSU; its freezing point exceeds its temperature by at most '
            f'{excess:g} C'
        )
        return temperature, salinity

    def _get_surface_freezing_temperature(self, salinity):
        """
        Get MPAS-Ocean's freezing point at the sea surface outside of
        ice-shelf cavities, where it forms frazil
        """
        return compute_freezing_temperature(
            config=self.config,
            salinity=salinity,
            pressure=0.0,
            location='open_ocean',
        )

    def _write_forcing(self, ds):
        """
        Write the restoring forcing and the outflow mask
        """
        config = self.config
        section = config['isomip_plus_forcing']
        restore_rate = section.getfloat('restore_rate')
        restore_xmin = section.getfloat('restore_xmin')
        restore_xmax = section.getfloat('restore_xmax')

        s_per_day = get_constant('day_to_s')

        profile = PROFILES[self.experiment]['restoring']
        temperature, salinity = self._get_profiles(ds, profile)

        ds_forcing = xr.Dataset()
        ds_forcing['temperatureInteriorRestoringValue'] = temperature
        ds_forcing['salinityInteriorRestoringValue'] = salinity

        x_cell = ds.xIsomipCell
        x_frac = np.maximum(
            (x_cell - restore_xmin) / (restore_xmax - restore_xmin), 0.0
        )
        x_frac = x_frac.broadcast_like(temperature)

        # convert from 1/days to 1/s
        rate = x_frac * restore_rate / s_per_day
        ds_forcing['temperatureInteriorRestoringRate'] = rate
        ds_forcing['salinityInteriorRestoringRate'] = rate

        # MPAS-Ocean's tidal forcing holds SSH at zero in the restoring
        # region, so the meltwater leaves the domain there
        mask = np.logical_and(x_cell >= restore_xmin, x_cell <= restore_xmax)
        ds_forcing['tidalInputMask'] = mask.astype(float)

        write_netcdf(ds_forcing, 'forcing.nc')

    def _write_land_ice_forcing(self, ds_topo):
        """
        Write the time-varying land-ice forcing from all records of the
        topography
        """
        land_ice_fraction, floating_fraction, _ = (
            self._mask_land_ice_fractions(ds_topo)
        )
        # MPAS-Ocean computes the draft from the pressure, so the draft is
        # not part of the forcing
        ds_out = xr.Dataset()
        ds_out['xtime'] = ds_topo.xtime
        ds_out['landIcePressureForcing'] = ds_topo.landIcePressure
        ds_out.landIcePressureForcing.attrs['units'] = 'Pa'
        ds_out.landIcePressureForcing.attrs['long_name'] = (
            'Pressure from the weight of land ice at the ice-ocean interface'
        )
        ds_out['landIceFractionForcing'] = land_ice_fraction
        ds_out.landIceFractionForcing.attrs['long_name'] = (
            'The fraction of each cell covered by land ice'
        )
        ds_out['landIceFloatingFractionForcing'] = floating_fraction
        ds_out.landIceFloatingFractionForcing.attrs['long_name'] = (
            'The fraction of each cell covered by floating land ice'
        )
        write_netcdf(ds_out, 'land_ice_forcing.nc', char_dim_name='StrLen')


def _solve_jm_salinity(temperature, salinity, pressure, density):
    """
    Solve for the salinity at which the jm equation of state gives the
    target in-situ density at the given temperature and pressure, by
    Newton's method from an initial guess.  NaN entries stay NaN.
    """
    tol = 1e-10
    max_iterations = 50
    delta_sal = 1e-4
    salinity = salinity.copy()
    for _ in range(max_iterations):
        residual = (
            compute_jm_density(temperature, salinity, pressure) - density
        )
        derivative = (
            compute_jm_density(temperature, salinity + delta_sal, pressure)
            - compute_jm_density(temperature, salinity - delta_sal, pressure)
        ) / (2.0 * delta_sal)
        step = residual / derivative
        salinity = salinity - step
        if np.all(np.logical_or(np.abs(step) < tol, np.isnan(step))):
            return salinity
    raise ValueError(
        f'The salinity matching the jm density did not converge in '
        f'{max_iterations} iterations'
    )
