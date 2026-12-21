import os

import numpy as np
import xarray as xr

from polaris.coriolis import add_coriolis_to_dataset
from polaris.ocean.cfsr.interp import vertical_interpolate_and_extrapolate
from polaris.ocean.cfsr.ssh import (
    GRAVITY,
    RHO_SW,
    remove_ssh_mean,
    solve_omega_column_state,
)
from polaris.ocean.eos import compute_specvol
from polaris.ocean.init_state import (
    add_density_from_specvol,
    add_quiescent_normal_velocity,
    layer_thickness_from_geom_interfaces,
)
from polaris.ocean.model import OceanIOStep


class InitialStateStep(OceanIOStep):
    """
    A step that reads ``pstar_init.nc`` and writes model-specific
    ocean initial condition files.
    """

    def __init__(
        self,
        component,
        subdir,
        pstar_init_step,
        cull_mesh_step,
        remap_cfsr_step=None,
    ):
        super().__init__(
            component=component,
            name='initial_state',
            subdir=subdir,
            ntasks=1,
            min_tasks=1,
        )
        self.pstar_init_step = pstar_init_step
        self.cull_mesh_step = cull_mesh_step
        self.remap_cfsr_step = remap_cfsr_step

    def setup(self):
        """
        Declare input and output files based on the configured ocean model.
        """
        super().setup()
        self.add_input_file(
            filename='pstar_init.nc',
            work_dir_target=os.path.join(
                self.pstar_init_step.path,
                'pstar_init.nc',
            ),
        )
        self.add_input_file(
            filename='culled_mesh.nc',
            work_dir_target=os.path.join(
                self.cull_mesh_step.path,
                'culled_ocean_mesh.nc',
            ),
        )
        self.add_input_file(
            filename='culled_graph.info',
            work_dir_target=os.path.join(
                self.cull_mesh_step.path,
                'culled_ocean_graph.info',
            ),
        )
        self.add_input_file(
            filename='reconstruction_weights.nc',
            work_dir_target=os.path.join(
                self.cull_mesh_step.path,
                'culled_ocean_reconstruction_weights.nc',
            ),
        )
        if self.remap_cfsr_step is not None:
            self.add_input_file(
                filename='cfsr_on_mesh.nc',
                work_dir_target=os.path.join(
                    self.remap_cfsr_step.path,
                    self.remap_cfsr_step.output_filename,
                ),
            )
        self.add_output_files_for_ocean_model_input(
            horiz_mesh_filename='mesh.nc',
            vert_coord_filename='vert_coord.nc',
            init_filename='init.nc',
        )

    def run(self):
        """
        Build model-specific initial condition files from ``pstar_init.nc``.
        """
        config = self.config

        with xr.open_dataset('pstar_init.nc') as ds_in:
            ds = ds_in.load()
        with xr.open_dataset('culled_mesh.nc') as ds_mesh_in:
            ds_mesh = ds_mesh_in.load()

        ds_mesh = add_coriolis_to_dataset(config, ds_mesh)
        self.write_horiz_mesh_dataset(ds_mesh, 'mesh.nc', config)

        ds = layer_thickness_from_geom_interfaces(ds)
        ds = add_quiescent_normal_velocity(ds, ds_mesh)
        ds = add_density_from_specvol(ds)

        lon = np.rad2deg(ds_mesh['lonCell'].values)
        lat = np.rad2deg(ds_mesh['latCell'].values)

        # Write resting vertical coordinate before optional CFSR SSH stretching
        # so Omega's RefPseudoThickness stays defined at zero surface pressure.
        self.write_vert_coord_dataset(ds, 'vert_coord.nc', config)

        if self._should_apply_cfsr_ssh(config):
            with xr.open_dataset('cfsr_on_mesh.nc') as ds_cfsr:
                if 'ssh' in ds_cfsr:
                    ds = _apply_cfsr_ssh_to_initial_state(
                        ds=ds,
                        ds_mesh=ds_mesh,
                        ds_cfsr=ds_cfsr.load(),
                        config=config,
                        lon=lon,
                        lat=lat,
                    )

        self.write_initial_state_dataset(
            ds, 'init.nc', config, lon=lon, lat=lat
        )

    def _should_apply_cfsr_ssh(self, config) -> bool:
        if self.remap_cfsr_step is None or not os.path.exists(
            'cfsr_on_mesh.nc'
        ):
            return False
        mode = (
            config.get('realistic_global_init', 'cfsr_ssh_mode').strip()
            if config.has_option('realistic_global_init', 'cfsr_ssh_mode')
            else 'cfsr'
        )
        return mode == 'cfsr'


def _apply_cfsr_ssh_to_initial_state(
    ds: xr.Dataset,
    ds_mesh: xr.Dataset,
    ds_cfsr: xr.Dataset,
    config,
    lon: np.ndarray,
    lat: np.ndarray,
) -> xr.Dataset:
    model = config.get('ocean', 'model')
    eos_type = config.get('ocean', 'eos_type')

    bottom = ds['bottomDepth'].values.astype(float)
    max_raw = ds['maxLevelCell'].values.astype(int)
    min_raw = (
        ds['minLevelCell'].values.astype(int)
        if 'minLevelCell' in ds
        else np.ones_like(max_raw)
    )
    cells = max_raw > 0
    min_lev = np.where(cells, min_raw - 1, 0)
    max_lev = np.where(cells, max_raw - 1, -1)

    area = ds_mesh['areaCell'].values.astype(float)
    raw_ssh = ds_cfsr['ssh'].squeeze().values.astype(float)
    new_ssh, _ = remove_ssh_mean(area=area, cells=cells, height=raw_ssh)

    z_src = ds_cfsr['depth'].values.astype(float)
    ct_h = ds_cfsr['ct_an'].transpose('depth', 'nCells').values.astype(float)
    sa_h = ds_cfsr['sa_an'].transpose('depth', 'nCells').values.astype(float)

    if model == 'omega':
        solved = solve_omega_column_state(
            bottom_depth=bottom,
            ref_pseudo_thickness=ds['RefPseudoThickness'].values.astype(float),
            min_level_cell=min_lev,
            max_level_cell=max_lev,
            surface_pressure=np.zeros(bottom.size, dtype=float),
            target_ssh=new_ssh,
            src_depth=z_src,
            temp_horiz=ct_h,
            salt_horiz=sa_h,
            lon_cell=lon,
            lat_cell=lat,
            source_convention='teos-10',
            eos_type=eos_type,
            temp_bounds=(-5.0, 45.0),
            salt_bounds=(0.0, 50.0),
            clip=True,
        )
        wet = solved['wet']
        h_tilde = solved['pseudo_thickness']
        spec_vol = solved['spec_vol']
        geom_h = np.where(wet, RHO_SW * spec_vol * h_tilde, 0.0)
        ds['PseudoThickness'] = xr.DataArray(
            h_tilde[np.newaxis, :, :],
            dims=('Time', 'nCells', 'nVertLevels'),
            attrs=dict(ds['PseudoThickness'].attrs),
        )
        ds['SpecVol'] = xr.DataArray(
            spec_vol[np.newaxis, :, :],
            dims=('Time', 'nCells', 'nVertLevels'),
            attrs=dict(ds['SpecVol'].attrs),
        )
        ds['layerThickness'] = xr.DataArray(
            geom_h[np.newaxis, :, :],
            dims=('Time', 'nCells', 'nVertLevels'),
            attrs=dict(ds['layerThickness'].attrs),
        )
        ds['temperature'] = xr.DataArray(
            solved['temperature'][np.newaxis, :, :],
            dims=('Time', 'nCells', 'nVertLevels'),
            attrs=dict(ds['temperature'].attrs),
        )
        ds['salinity'] = xr.DataArray(
            solved['salinity'][np.newaxis, :, :],
            dims=('Time', 'nCells', 'nVertLevels'),
            attrs=dict(ds['salinity'].attrs),
        )
    else:
        resting = ds['restingThickness'].isel(Time=0).values.astype(float)
        n_cells, n_vert = resting.shape
        levels = np.arange(n_vert)[np.newaxis, :]
        wet = (
            (max_lev[:, np.newaxis] >= 0)
            & (levels >= min_lev[:, np.newaxis])
            & (levels <= max_lev[:, np.newaxis])
        )
        stretch = np.ones_like(bottom)
        stretch[cells] = (bottom + new_ssh)[cells] / bottom[cells]
        geom_h = np.where(wet, resting * stretch[:, np.newaxis], 0.0)
        sum_above = np.cumsum(geom_h[:, ::-1], axis=1)[:, ::-1]
        z_mid = -bottom[:, np.newaxis] + sum_above - 0.5 * geom_h
        phys_depth = np.maximum(-z_mid, 0.0)

        ct_new, _ = vertical_interpolate_and_extrapolate(
            z_src, ct_h, phys_depth, max_lev, min_lev
        )
        sa_new, _ = vertical_interpolate_and_extrapolate(
            z_src, sa_h, phys_depth, max_lev, min_lev
        )
        p_mid = RHO_SW * GRAVITY * phys_depth
        sv = compute_specvol(
            config=config,
            temperature=xr.DataArray(ct_new, dims=('nCells', 'nVertLevels')),
            salinity=xr.DataArray(sa_new, dims=('nCells', 'nVertLevels')),
            pressure=xr.DataArray(p_mid, dims=('nCells', 'nVertLevels')),
        )
        assert isinstance(sv, xr.DataArray)
        spec_vol = sv.values

        ds['layerThickness'] = xr.DataArray(
            geom_h[np.newaxis, :, :],
            dims=('Time', 'nCells', 'nVertLevels'),
            attrs=dict(ds['layerThickness'].attrs),
        )
        ds['temperature'] = xr.DataArray(
            ct_new[np.newaxis, :, :],
            dims=('Time', 'nCells', 'nVertLevels'),
            attrs=dict(ds['temperature'].attrs),
        )
        ds['salinity'] = xr.DataArray(
            sa_new[np.newaxis, :, :],
            dims=('Time', 'nCells', 'nVertLevels'),
            attrs=dict(ds['salinity'].attrs),
        )
        ds['SpecVol'] = xr.DataArray(
            spec_vol[np.newaxis, :, :],
            dims=('Time', 'nCells', 'nVertLevels'),
            attrs=dict(ds['SpecVol'].attrs),
        )

    ds['ssh'] = xr.DataArray(
        new_ssh[np.newaxis, :],
        dims=('Time', 'nCells'),
        attrs={'long_name': 'sea surface height', 'units': 'm'},
    )
    ds = add_density_from_specvol(ds)
    return ds
