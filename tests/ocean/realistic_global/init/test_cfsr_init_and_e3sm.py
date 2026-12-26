import os

import numpy as np
import pytest
import xarray as xr

from polaris.config import PolarisConfigParser
from polaris.ocean.cfsr.ssh import RHO_SW, diagnose_omega_ssh
from polaris.ocean.model import OceanModelStep
from polaris.tasks.e3sm.init import e3sm_init
from polaris.tasks.e3sm.init.component_inputs.steps import (
    get_component_inputs_steps,
)
from polaris.tasks.e3sm.init.component_inputs.task import ComponentInputsTask
from polaris.tasks.e3sm.init.component_inputs.tasks import (
    add_component_inputs_tasks,
)
from polaris.tasks.mesh import mesh as mesh_component
from polaris.tasks.ocean import Ocean, ocean
from polaris.tasks.ocean.realistic_global.init.initial_state import (
    _apply_cfsr_ssh_to_initial_state,
)
from polaris.tasks.ocean.realistic_global.init.steps import (
    get_realistic_init_steps,
)
from polaris.tasks.ocean.realistic_global.init.task import RealisticGlobalInit


@pytest.mark.parametrize('model', ['mpas-ocean', 'omega'])
def test_init_task_swaps_to_cfsr_without_overwriting_woa23(model):
    component = Ocean()
    woa_steps, _ = get_realistic_init_steps(
        component=component, mesh_name='icos240km', model=model
    )
    task = RealisticGlobalInit(component=component, mesh_name='icos240km')
    task.config.set('ocean', 'model', model)
    task.config.set('realistic_global_init', 'hydrography', 'cfsr')
    task.configure()

    assert task.model == model
    assert task.hydrography == 'cfsr'
    assert 'cfsr_map' in task.steps
    assert 'remap_cfsr' in task.steps
    assert 'remap_woa23' not in task.steps
    assert task.steps['pstar_init'].subdir.endswith('/init/cfsr/pstar_init')
    assert task.steps['initial_state'].subdir.endswith(
        f'/init/cfsr/{model}/initial_state'
    )
    # Shared cull_mesh and jra55 steps are identical instances to woa23's
    assert task.steps['cull_mesh'] is woa_steps['cull_mesh']
    assert task.steps['cull_topo'] is woa_steps['cull_topo']
    assert task.steps['remap_jra55'] is woa_steps['remap_jra55']
    # And woa23's pstar_init and initial_state remain distinct
    assert task.steps['pstar_init'] is not woa_steps['pstar_init']
    assert task.steps['initial_state'] is not woa_steps['initial_state']


@pytest.mark.parametrize('model', ['mpas-ocean', 'omega'])
def test_apply_cfsr_ssh_stretches_columns_with_zero_mean(model):
    config = PolarisConfigParser()
    config.add_from_package('polaris.ocean', 'ocean.cfg')
    config.add_from_package(
        'polaris.tasks.ocean.realistic_global.init', 'init.cfg'
    )
    config.set('ocean', 'model', model)
    config.set('ocean', 'eos_type', 'teos-10')
    config.combine()

    ds_mesh = xr.Dataset(
        {
            'areaCell': ('nCells', np.array([2.0e10, 1.0e10])),
            'lonCell': ('nCells', np.deg2rad([20.0, 140.0])),
            'latCell': ('nCells', np.deg2rad([-30.0, 30.0])),
        }
    )
    resting = np.array([[20.0, 80.0], [15.0, 35.0]])
    ds_state = xr.Dataset(
        {
            'bottomDepth': ('nCells', np.array([100.0, 50.0])),
            'minLevelCell': ('nCells', np.array([1, 1])),
            'maxLevelCell': ('nCells', np.array([2, 2])),
            'restingThickness': (
                ('Time', 'nCells', 'nVertLevels'),
                resting[np.newaxis, :, :],
            ),
            'layerThickness': (
                ('Time', 'nCells', 'nVertLevels'),
                resting[np.newaxis, :, :],
            ),
            'RefPseudoThickness': (('nCells', 'nVertLevels'), resting.copy()),
            'PseudoThickness': (
                ('Time', 'nCells', 'nVertLevels'),
                resting[np.newaxis, :, :],
            ),
            'SpecVol': (
                ('Time', 'nCells', 'nVertLevels'),
                np.full((1, 2, 2), 1.0 / RHO_SW),
            ),
            'temperature': (
                ('Time', 'nCells', 'nVertLevels'),
                np.full((1, 2, 2), 10.0),
            ),
            'salinity': (
                ('Time', 'nCells', 'nVertLevels'),
                np.full((1, 2, 2), 35.0),
            ),
        }
    )
    ds_cfsr = xr.Dataset(
        {
            'ct_an': (
                ('depth', 'nCells'),
                np.array([[18.0, 12.0], [6.0, 4.0]]),
            ),
            'sa_an': (
                ('depth', 'nCells'),
                np.array([[35.2, 34.8], [34.9, 34.7]]),
            ),
            'ssh': ('nCells', np.array([0.6, -0.3])),
        },
        coords={'depth': ('depth', np.array([5.0, 80.0]))},
    )

    lon = np.rad2deg(ds_mesh.lonCell.values)
    lat = np.rad2deg(ds_mesh.latCell.values)
    updated = _apply_cfsr_ssh_to_initial_state(
        ds=ds_state,
        ds_mesh=ds_mesh,
        ds_cfsr=ds_cfsr,
        config=config,
        lon=lon,
        lat=lat,
    )

    ssh = updated.ssh.isel(Time=0).values
    area = ds_mesh.areaCell.values
    # Area-weighted mean of [0.6, -0.3] with weights [2, 1] is 0.3
    np.testing.assert_allclose(ssh, [0.3, -0.6], atol=1e-12)
    assert np.isclose(np.dot(area, ssh) / area.sum(), 0.0, atol=1e-12)
    # Resting reference thicknesses are preserved
    np.testing.assert_allclose(updated.restingThickness.isel(Time=0), resting)
    np.testing.assert_allclose(updated.RefPseudoThickness, resting)
    # Geometric thicknesses close to bottomDepth + ssh
    np.testing.assert_allclose(
        updated.layerThickness.isel(Time=0).sum(dim='nVertLevels').values,
        ds_state.bottomDepth.values + ssh,
        atol=1e-9,
    )
    if model == 'omega':
        diag_ssh = diagnose_omega_ssh(
            bottom_depth=ds_state.bottomDepth.values,
            pseudo_thickness=updated.PseudoThickness.isel(Time=0).values,
            min_level_cell=np.zeros(2, dtype=int),
            max_level_cell=np.ones(2, dtype=int),
            surface_pressure=np.zeros(2),
            temperature=updated.temperature.isel(Time=0).values,
            salinity=updated.salinity.isel(Time=0).values,
            eos_type='teos-10',
        )
        np.testing.assert_allclose(diag_ssh, ssh, atol=1e-9)


@pytest.mark.parametrize('model', ['mpas-ocean', 'omega'])
@pytest.mark.parametrize('mesh_name', ['u-oi240-lr240', 'icos240km'])
def test_component_inputs_cfsr_skips_dynamic_adjustment(
    monkeypatch, model, mesh_name
):
    _reset_shared_components()
    monkeypatch.setattr(ocean, 'model', model)
    add_component_inputs_tasks(component=e3sm_init)

    task_key = f'{mesh_name}/component_inputs/tasks/{model}/ocean'
    assert task_key in e3sm_init.tasks
    task = ComponentInputsTask(
        component=e3sm_init,
        mesh_name=mesh_name,
        target='ocean',
        model=model,
    )
    task.config.set('component_inputs', 'hydrography', 'cfsr')
    task.config.set('component_inputs', 'creation_date', '20261218')
    task.config.set('component_inputs', 'ocean_creation_date', '20261218')
    if mesh_name == 'icos240km':
        task.config.set('component_inputs', 'mesh_short_name', 'icos240')
    task.configure()

    assert task.hydrography == 'cfsr'
    # Zero OceanModelStep forward runs exist in the CFSR E3SM workflow
    model_steps = [
        step.subdir
        for step in task.steps.values()
        if isinstance(step, OceanModelStep)
    ]
    assert not model_steps, model_steps
    assert not [
        s for s in task.steps.values() if 'dynamic_adjustment' in s.subdir
    ]
    ic_step = task.steps['ocean_initial_condition']
    assert ic_step.forward_step is None
    assert ic_step.check_step is None
    assert not ic_step.dependencies


def test_direct_e3sm_ocean_and_omega_ic_staging_end_to_end(tmp_path):
    _reset_shared_components()
    # 1. MPAS-Ocean direct staging from initial_state (mesh.nc + init.nc)
    mpas_steps, _ = get_component_inputs_steps(
        mesh_name='u-oi240-lr240',
        target='ocean',
        model='mpas-ocean',
        hydrography='cfsr',
    )
    mpas_ic_step = mpas_steps['ocean_initial_condition']
    mpas_dir = tmp_path / 'mpas_ic'
    mpas_dir.mkdir()
    xr.Dataset({'lonCell': ('nCells', [0.1, 0.2])}).to_netcdf(
        mpas_dir / 'mesh.nc'
    )
    xr.Dataset(
        {
            'refBottomDepth': ('nVertLevels', [20.0, 100.0]),
            'bottomDepth': ('nCells', [100.0, 40.0]),
            'minLevelCell': ('nCells', [1, 1]),
            'maxLevelCell': ('nCells', [2, 1]),
            'layerThickness': (
                ('Time', 'nCells', 'nVertLevels'),
                [[[20.0, 80.0], [40.0, 0.0]]],
            ),
            'temperature': (
                ('Time', 'nCells', 'nVertLevels'),
                [[[15.0, 5.0], [12.0, np.nan]]],
            ),
            'xtime': ('Time', [b'0001-01-01_00:00:00']),
        },
        attrs={'config_eos_type': 'teos-10'},
    ).to_netcdf(mpas_dir / 'init.nc')

    cwd = os.getcwd()
    try:
        os.chdir(mpas_dir)
        mpas_ic_step.run()
    finally:
        os.chdir(cwd)

    with xr.open_dataset(mpas_dir / 'ocean_initial_condition.nc') as ds_mpas:
        assert 'lonCell' in ds_mpas
        assert 'temperature' in ds_mpas
        assert 'refLayerThickness' in ds_mpas
        assert 'zMid' in ds_mpas
        assert 'xtime' not in ds_mpas
        assert 'config_eos_type' not in ds_mpas.attrs

    # 2. Omega direct staging from initial_state (mesh + vert_coord + init)
    omega_steps, _ = get_component_inputs_steps(
        mesh_name='u-oi240-lr240',
        target='ocean',
        model='omega',
        hydrography='cfsr',
    )
    omega_ic_step = omega_steps['ocean_initial_condition']
    omega_dir = tmp_path / 'omega_ic'
    omega_dir.mkdir()
    xr.Dataset({'AreaCell': ('NCells', [1.0, 2.0])}).to_netcdf(
        omega_dir / 'mesh.nc'
    )
    xr.Dataset({'MaxLayerCell': ('NCells', [2, 1])}).to_netcdf(
        omega_dir / 'vert_coord.nc'
    )
    xr.Dataset(
        {
            'NormalVelocity': (
                ('time', 'NEdges', 'NVertLayers'),
                np.zeros((1, 3, 2)),
            ),
            'PseudoThickness': (
                ('time', 'NCells', 'NVertLayers'),
                np.ones((1, 2, 2)),
            ),
            'SurfacePressure': (('time', 'NCells'), np.zeros((1, 2))),
            'Temperature': (
                ('time', 'NCells', 'NVertLayers'),
                np.full((1, 2, 2), 8.0),
            ),
            'Salinity': (
                ('time', 'NCells', 'NVertLayers'),
                np.full((1, 2, 2), 35.0),
            ),
            'SshCell': (('time', 'NCells'), [[0.1, -0.1]]),
        },
        attrs={'config_dt': '00:10:00'},
    ).to_netcdf(omega_dir / 'init.nc')
    xr.Dataset(
        {
            'ExtinctionCoeffRedCell': ('NCells', [2.0, 2.0]),
            'ExtinctionCoeffBlueCell': ('NCells', [0.05, 0.05]),
        }
    ).to_netcdf(omega_dir / 'shortwave_extinction_coeffs.nc')

    try:
        os.chdir(omega_dir)
        omega_ic_step.run()
    finally:
        os.chdir(cwd)

    with xr.open_dataset(omega_dir / 'ocean_initial_condition.nc') as ds_omega:
        assert 'AreaCell' in ds_omega
        assert 'MaxLayerCell' in ds_omega
        assert 'Temperature' in ds_omega
        assert 'ExtinctionCoeffRedCell' in ds_omega
        assert 'SshCell' not in ds_omega
        assert 'config_dt' not in ds_omega.attrs


@pytest.fixture(autouse=True)
def _empty_shared_components():
    _reset_shared_components()
    yield
    _reset_shared_components()


def _reset_shared_components():
    for comp in (e3sm_init, mesh_component, ocean):
        comp.tasks.clear()
        comp.steps.clear()
        comp.configs.clear()
