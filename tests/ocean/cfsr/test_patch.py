import hashlib
import importlib.util
import os
from pathlib import Path

import numpy as np
import pytest
import xarray as xr

from polaris.ocean.cfsr.patch import (
    HYBRID_PROFILE_VERSION,
    patch_initial_condition,
    resolve_versioned_output_path,
)
from polaris.ocean.cfsr.ssh import diagnose_omega_ssh, jmd_density
from polaris.tasks.ocean import Ocean
from polaris.tasks.ocean.realistic_global.cfsr_patch import CfsrPatch

_CLI_PATH = (
    Path(__file__).resolve().parents[3]
    / 'utils'
    / 'ocean'
    / 'patch_cfsr_ic.py'
)
_CLI_SPEC = importlib.util.spec_from_file_location('patch_cfsr_ic', _CLI_PATH)
assert _CLI_SPEC is not None and _CLI_SPEC.loader is not None
cli_module = importlib.util.module_from_spec(_CLI_SPEC)
_CLI_SPEC.loader.exec_module(cli_module)


def test_versioned_output_naming_and_overwrite_protection(tmp_path):
    e3sm_mpas = tmp_path / 'mpaso.oEC60to30v3.20250101.nc'
    e3sm_mpas.write_bytes(b'placeholder')
    out_mpas = resolve_versioned_output_path(
        str(e3sm_mpas), year=2026, month=8, creation_date='20261218'
    )
    assert out_mpas.endswith('mpaso.oEC60to30v3.cfsr202608.20261218.nc')

    e3sm_omega = tmp_path / 'omega.u02-oi30.20261112.nc'
    e3sm_omega.write_bytes(b'placeholder')
    out_omega = resolve_versioned_output_path(
        str(e3sm_omega), year=2026, month=8, creation_date='20261218'
    )
    assert out_omega.endswith('omega.u02-oi30.cfsr202608.20261218.nc')

    plain = tmp_path / 'init.nc'
    plain.write_bytes(b'placeholder')
    assert resolve_versioned_output_path(
        str(plain), year=2001, month=2, creation_date='20261218'
    ).endswith('init.cfsr200102.20261218.nc')

    # Direct or symlink collision with input or auxiliary mesh is rejected
    alias = tmp_path / 'alias_to_input.nc'
    os.symlink(e3sm_mpas, alias)
    with pytest.raises(ValueError, match='never overwrites an input'):
        resolve_versioned_output_path(
            str(e3sm_mpas), 2026, 8, output_path=str(alias)
        )

    existing_out = tmp_path / 'already_there.nc'
    existing_out.write_bytes(b'existing')
    with pytest.raises(FileExistsError):
        resolve_versioned_output_path(
            str(e3sm_mpas), 2026, 8, output_path=str(existing_out)
        )


def test_jmd95_benchmark():
    np.testing.assert_allclose(
        jmd_density(np.array([35.5]), np.array([3.0]), np.array([300.0])),
        [1041.83266964],
        atol=1e-8,
    )


@pytest.mark.parametrize(
    ('ssh_mode', 'eos_type'),
    [
        ('cfsr', 'teos-10'),
        ('zero', 'teos-10'),
        ('preserve', 'teos-10'),
        ('steric', 'teos-10'),
        ('steric', 'jm'),
    ],
)
def test_mpas_ocean_patching_across_ssh_modes(tmp_path, ssh_mode, eos_type):
    cfsr_nc = tmp_path / 'cfsr.nc'
    ref_nc = tmp_path / 'steric_ref.nc'
    mpas_in = tmp_path / 'mpaso.qu240.20250101.nc'
    _write_cfsr_source(cfsr_nc)
    _write_steric_ref(ref_nc)
    _write_mpas_ic(mpas_in, eos_attr=eos_type)
    orig_sha = _sha256(mpas_in)

    out_path = tmp_path / f'mpas_{ssh_mode}_{eos_type}.nc'
    patch_initial_condition(
        input_file=str(mpas_in),
        output_file=str(out_path),
        cfsr_file=str(cfsr_nc),
        year=2026,
        month=8,
        ssh_mode=ssh_mode,
        eos_type=eos_type,
        steric_reference_file=(str(ref_nc) if ssh_mode == 'steric' else None),
        zero_velocities=True,
    )

    assert _sha256(mpas_in) == orig_sha
    with xr.open_dataset(out_path) as ds:
        assert np.allclose(ds.normalVelocity.values, 0.0)
        wet = np.array([[True, True], [True, False], [False, False]])
        assert np.all(np.isfinite(ds.temperature.isel(Time=0).values[wet]))
        assert np.all(np.isfinite(ds.salinity.isel(Time=0).values[wet]))
        np.testing.assert_allclose(
            ds.temperatureSurfaceValue.isel(Time=0).values[:2],
            ds.temperature.isel(Time=0, nVertLevels=0).values[:2],
        )
        col = np.where(wet, ds.layerThickness.isel(Time=0).values, 0.0).sum(
            axis=1
        )
        ssh = ds.ssh.isel(Time=0).values
        np.testing.assert_allclose(
            col[:2], ds.bottomDepth.values[:2] + ssh[:2], atol=1e-9
        )
        if ssh_mode == 'zero':
            np.testing.assert_allclose(ssh, 0.0)
        elif ssh_mode == 'preserve':
            np.testing.assert_allclose(ssh, [1.5, -0.5, 0.0])
        else:
            area = ds.areaCell.values[:2]
            assert np.isclose(
                np.dot(area, ssh[:2]) / area.sum(), 0.0, atol=1e-12
            )


def test_mpas_cavity_preservation_bounds_and_hybrid_cleanup(tmp_path):
    cfsr_nc = tmp_path / 'cfsr.nc'
    _write_cfsr_source(cfsr_nc, hot_spot=55.0)
    mpas_in = tmp_path / 'mpas_cavity.nc'
    _write_mpas_ic(mpas_in, eos_attr='jm', include_cavity=True)

    # Without cavity_mode='preserve', cavities are rejected
    with pytest.raises(ValueError, match='cavity_mode'):
        patch_initial_condition(
            input_file=str(mpas_in),
            output_file=str(tmp_path / 'fail_cav.nc'),
            cfsr_file=str(cfsr_nc),
            ssh_mode='cfsr',
        )

    # Without clip=True, out-of-bounds 55C raises ValueError
    with pytest.raises(ValueError, match='out-of-bounds'):
        patch_initial_condition(
            input_file=str(mpas_in),
            output_file=str(tmp_path / 'fail_oob.nc'),
            cfsr_file=str(cfsr_nc),
            ssh_mode='cfsr',
            cavity_mode='preserve',
        )

    out_hybrid = tmp_path / 'mpas_hybrid_out.nc'
    patch_initial_condition(
        input_file=str(mpas_in),
        output_file=str(out_hybrid),
        cfsr_file=str(cfsr_nc),
        year=2026,
        month=8,
        ssh_mode='cfsr',
        cavity_mode='preserve',
        prepare_hybrid_ic=True,
        ic_date='2026-08-01_00:00:00',
        clip=True,
    )
    with xr.open_dataset(out_hybrid, decode_times=False) as ds:
        # Cavity column (cell 1) keeps its original ssh = -11.0 and thickness
        assert np.isclose(float(ds.ssh.isel(Time=0).values[1]), -11.0)
        assert np.isclose(
            float(ds.layerThickness.isel(Time=0).values[1, 0]), 29.0
        )
        # Single open-ocean wet cell (cell 0) gets zero-mean SSH -> 0.0
        assert np.isclose(float(ds.ssh.isel(Time=0).values[0]), 0.0)
        assert float(np.nanmax(ds.temperature.values)) <= 40.0
        assert 'boundaryLayerDepth' not in ds
        assert 'density' not in ds
        assert b'2026-08-01_00:00:00' in bytes(ds.xtime.values)


@pytest.mark.parametrize(
    ('ssh_mode', 'split_layout'),
    [
        ('cfsr', False),
        ('zero', False),
        ('preserve', False),
        ('steric', False),
        ('cfsr', True),
        ('preserve', True),
    ],
)
def test_omega_patching_combined_and_split_across_ssh_modes(
    tmp_path, ssh_mode, split_layout
):
    cfsr_nc = tmp_path / 'cfsr.nc'
    ref_nc = tmp_path / 'steric_ref.nc'
    _write_cfsr_source(cfsr_nc)
    _write_steric_ref(ref_nc)

    state_path, mesh_path, vert_path, orig_ssh = _write_omega_ic(
        tmp_path, split=split_layout
    )
    vert_sha = _sha256(vert_path) if vert_path is not None else None

    out_path = tmp_path / f'omega_{ssh_mode}_{split_layout}.nc'
    patch_initial_condition(
        input_file=str(state_path),
        output_file=str(out_path),
        horiz_mesh_file=str(mesh_path) if mesh_path else None,
        vert_coord_file=str(vert_path) if vert_path else None,
        cfsr_file=str(cfsr_nc),
        year=2026,
        month=8,
        ssh_mode=ssh_mode,
        steric_reference_file=(str(ref_nc) if ssh_mode == 'steric' else None),
        zero_velocities=True,
        prepare_hybrid_ic=(not split_layout and ssh_mode == 'cfsr'),
        ic_date='2026-08-01_00:00:00',
    )

    if vert_path is not None:
        assert _sha256(vert_path) == vert_sha

    with xr.open_dataset(out_path, decode_times=False) as ds:
        ds_vert = xr.open_dataset(vert_path) if vert_path is not None else ds
        ds_mesh = xr.open_dataset(mesh_path) if mesh_path is not None else ds
        ref_pseudo = ds_vert.RefPseudoThickness.values
        pseudo = ds.PseudoThickness.isel(time=0).values
        bottom = ds_vert.BottomGeomDepth.values

        # Wet cells: PseudoThickness is strictly gamma * RefPseudoThickness
        ratio_0 = pseudo[0, :] / ref_pseudo[0, :]
        np.testing.assert_allclose(ratio_0[0], ratio_0[1], rtol=1e-12)

        diag_ssh = diagnose_omega_ssh(
            bottom_depth=bottom,
            pseudo_thickness=pseudo,
            min_level_cell=np.array([0, 0, 0]),
            max_level_cell=np.array([1, 0, -1]),
            surface_pressure=ds.SurfacePressure.isel(time=0).values,
            temperature=ds.Temperature.isel(time=0).values,
            salinity=ds.Salinity.isel(time=0).values,
            eos_type='teos-10',
        )
        if ssh_mode == 'zero':
            np.testing.assert_allclose(diag_ssh[:2], 0.0, atol=1e-9)
        elif ssh_mode == 'preserve':
            np.testing.assert_allclose(diag_ssh[:2], orig_ssh[:2], atol=1e-9)
        else:
            area = ds_mesh.AreaCell.values[:2]
            assert np.isclose(
                np.dot(area, diag_ssh[:2]) / area.sum(), 0.0, atol=1e-9
            )

        assert np.allclose(ds.NormalVelocity.values, 0.0)
        if not split_layout and ssh_mode == 'cfsr':
            assert 'OSBLDepth' not in ds
            assert 'SimulationTime' not in ds.attrs


def test_cfsr_patch_task_and_cli_produce_identical_output(
    tmp_path, monkeypatch
):
    cfsr_nc = tmp_path / 'cfsr.nc'
    _write_cfsr_source(cfsr_nc)
    omega_in, _, _, _ = _write_omega_ic(tmp_path / 'src', split=False)

    # 1. CLI execution
    cli_out = tmp_path / 'cli_out.nc'
    rc = cli_module.main(
        [
            '--input',
            str(omega_in),
            '--output',
            str(cli_out),
            '--cfsr-file',
            str(cfsr_nc),
            '--ssh-mode',
            'cfsr',
            '--zero-velocities',
            '--creation-date',
            '20261218',
        ]
    )
    assert rc == 0
    assert cli_out.is_file()

    # 2. Polaris CfsrPatch task execution
    component = Ocean()
    task = CfsrPatch(component=component)
    step = task.steps['patch']
    step_dir = tmp_path / 'task_work' / step.subdir
    step_dir.mkdir(parents=True)
    task.config.set('paths', 'base_work_dir', str(tmp_path / 'task_work'))
    task.config.set('cfsr', 'cfsr_file', str(cfsr_nc))
    task.config.set('cfsr_patch', 'input_file', str(omega_in))
    task.config.set('cfsr_patch', 'ssh_mode', 'cfsr')
    task.config.set('cfsr_patch', 'zero_velocities', 'True')
    task.config.set('cfsr_patch', 'creation_date', '20261218')
    task.configure()

    step.work_dir = str(step_dir)
    step.base_work_dir = str(tmp_path / 'task_work')
    step.setup()
    step.process_inputs_and_outputs()

    monkeypatch.chdir(step_dir)
    step.run()

    task_out = step_dir / 'omega.u02-oi30.cfsr.20261218.nc'
    assert task_out.is_file()

    with (
        xr.open_dataset(cli_out) as ds_cli,
        xr.open_dataset(task_out) as ds_task,
    ):
        for var in ('Temperature', 'Salinity', 'PseudoThickness'):
            np.testing.assert_allclose(ds_cli[var].values, ds_task[var].values)


def test_cli_year_month_uses_temp_dir_unless_download_dir_set(
    tmp_path, monkeypatch
):
    cfsr_nc = tmp_path / 'cfsr.nc'
    _write_cfsr_source(cfsr_nc)
    omega_in, _, _, _ = _write_omega_ic(tmp_path / 'src', split=False)
    recorder = _FakeResolveCfsr(cfsr_nc)
    monkeypatch.setattr(cli_module, 'resolve_cfsr_file', recorder)

    run_cwd = tmp_path / 'cwd'
    run_cwd.mkdir()
    monkeypatch.chdir(run_cwd)

    temp_out = tmp_path / 'temp_patched.nc'
    rc = cli_module.main(
        [
            '--input',
            str(omega_in),
            '--output',
            str(temp_out),
            '--year',
            '2024',
            '--month',
            '8',
            '--ssh-mode',
            'zero',
        ]
    )
    assert rc == 0
    assert temp_out.is_file()
    assert len(recorder.dirs) == 1
    # Temporary download directory is removed once patching completes
    assert not Path(recorder.dirs[0]).exists()
    assert list(run_cwd.iterdir()) == []

    explicit_cache = tmp_path / 'explicit_cache'
    cached_out = tmp_path / 'cached_patched.nc'
    rc = cli_module.main(
        [
            '--input',
            str(omega_in),
            '--output',
            str(cached_out),
            '--year',
            '2024',
            '--month',
            '8',
            '--download-dir',
            str(explicit_cache),
            '--ssh-mode',
            'zero',
        ]
    )
    assert rc == 0
    assert cached_out.is_file()
    assert (explicit_cache / 'staged.nc').is_file()


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class _FakeResolveCfsr:
    def __init__(self, source_nc: Path):
        self.source_nc = source_nc
        self.dirs: list[str] = []

    def __call__(
        self,
        year: int,
        month: int,
        download_dir: str,
        force: bool = False,
        archive: str = 'auto',
    ) -> tuple[str, bool]:
        self.dirs.append(download_dir)
        os.makedirs(download_dir, exist_ok=True)
        dest = Path(download_dir) / 'staged.nc'
        dest.write_bytes(self.source_nc.read_bytes())
        return str(dest), True


def _write_cfsr_source(path: Path, hot_spot: float | None = None) -> None:
    lat = np.array([-60.0, 0.0, 60.0], dtype=float)
    lon = np.array([10.0, 130.0, 250.0], dtype=float)
    depth = np.array([5.0, 50.0, 500.0], dtype=float)
    temp = np.broadcast_to(
        np.array([293.15, 285.15, 278.15])[:, None, None], (3, 3, 3)
    ).copy()
    if hot_spot is not None:
        temp[0, 1, 0] = 273.15 + hot_spot
    salt = np.full((3, 3, 3), 0.035, dtype=float)
    ssh = np.array(
        [[0.1, 0.4, -0.2], [0.5, -0.1, 0.2], [-0.3, 0.0, 0.1]], dtype=float
    )
    ds = xr.Dataset(
        {
            'avg_pt': (
                ('depthBelowSea', 'lat', 'lon'),
                temp,
                {'units': 'K', 'GRIB_typeOfLevel': 'depthBelowSea'},
            ),
            's': (
                ('depthBelowSea', 'lat', 'lon'),
                salt,
                {'units': 'kg kg**-1', 'GRIB_typeOfLevel': 'depthBelowSea'},
            ),
            'sshg': (('lat', 'lon'), ssh, {'units': 'm', 'positive': 'up'}),
        },
        coords={
            'depthBelowSea': ('depthBelowSea', depth, {'units': '1'}),
            'lat': ('lat', lat),
            'lon': ('lon', lon),
        },
    )
    ds.to_netcdf(path)


def _write_steric_ref(path: Path) -> None:
    ds = xr.Dataset(
        {
            'thetao': (
                'depth',
                np.array([15.0, 10.0, 4.0], dtype=float),
                {
                    'standard_name': 'sea_water_potential_temperature',
                    'units': 'degC',
                },
            ),
            'so': (
                'depth',
                np.array([34.8, 34.9, 35.0], dtype=float),
                {'units': 'PSU'},
            ),
        },
        coords={
            'depth': ('depth', np.array([5.0, 50.0, 500.0]), {'units': 'm'})
        },
    )
    ds.to_netcdf(path)


def _write_mpas_ic(
    path: Path, eos_attr: str = 'teos-10', include_cavity: bool = False
) -> None:
    ds = xr.Dataset(
        {
            'lonCell': ('nCells', np.deg2rad([15.0, 140.0, 260.0])),
            'latCell': ('nCells', np.deg2rad([0.0, 30.0, -50.0])),
            'areaCell': ('nCells', np.array([2.0e10, 1.0e10, 1.0e10])),
            'bottomDepth': ('nCells', np.array([100.0, 40.0, 0.0])),
            'refBottomDepth': ('nVertLevels', np.array([30.0, 100.0])),
            'maxLevelCell': ('nCells', np.array([2, 1, 0])),
            'restingThickness': (
                ('nCells', 'nVertLevels'),
                np.array([[30.0, 70.0], [40.0, 0.0], [0.0, 0.0]]),
            ),
            'layerThickness': (
                ('Time', 'nCells', 'nVertLevels'),
                np.array([[[30.45, 71.05], [39.5, 0.0], [0.0, 0.0]]]),
            ),
            'ssh': (('Time', 'nCells'), np.array([[1.5, -0.5, 0.0]])),
            'zMid': (('Time', 'nCells', 'nVertLevels'), np.zeros((1, 3, 2))),
            'temperature': (
                ('Time', 'nCells', 'nVertLevels'),
                np.full((1, 3, 2), 10.0),
            ),
            'temperatureSurfaceValue': (
                ('Time', 'nCells'),
                np.full((1, 3), 10.0),
            ),
            'salinity': (
                ('Time', 'nCells', 'nVertLevels'),
                np.full((1, 3, 2), 35.0),
            ),
            'normalVelocity': (
                ('Time', 'nEdges', 'nVertLevels'),
                np.ones((1, 4, 2)),
            ),
            'boundaryLayerDepth': (('Time', 'nCells'), np.ones((1, 3))),
            'density': (
                ('Time', 'nCells', 'nVertLevels'),
                np.full((1, 3, 2), 1025.0),
            ),
        },
        attrs={
            'config_eos_type': eos_attr,
            'git_version': HYBRID_PROFILE_VERSION,
            'config_land_ice_flux_mode': 'pressure_only',
            'config_land_ice_draft_mode': 'data',
            'config_use_time_varying_land_ice_forcing': 'NO',
        },
    )
    if include_cavity:
        ds['landIceFloatingMask'] = ('nCells', np.array([0, 1, 0]))
        ds['landIceDraft'] = (
            ('Time', 'nCells'),
            np.array([[0.0, -10.0, 0.0]]),
        )
        ds['landIcePressure'] = (
            ('Time', 'nCells'),
            np.array([[0.0, 100000.0, 0.0]]),
        )
        ds.layerThickness.values[0, 1, 0] = 29.0
        ds.ssh.values[0, 1] = -11.0
    ds.to_netcdf(path)


def _write_omega_ic(
    base_dir: Path, split: bool
) -> tuple[Path, Path | None, Path | None, np.ndarray]:
    base_dir.mkdir(parents=True, exist_ok=True)
    ref_pseudo = np.array([[30.0, 70.0], [40.0, 0.0], [0.0, 0.0]])
    # Stretch initial pseudo-thickness slightly (gamma = [1.02, 0.98, 0.0])
    pseudo = np.array([[[30.6, 71.4], [39.2, 0.0], [0.0, 0.0]]])
    temp = np.array([[[14.0, 6.0], [12.0, np.nan], [np.nan, np.nan]]])
    salt = np.array([[[35.1, 34.9], [35.0, np.nan], [np.nan, np.nan]]])
    bottom = np.array([100.0, 40.0, 0.0])
    surf_p = np.zeros((1, 3))

    orig_ssh = diagnose_omega_ssh(
        bottom_depth=bottom,
        pseudo_thickness=pseudo[0],
        min_level_cell=np.array([0, 0, 0]),
        max_level_cell=np.array([1, 0, -1]),
        surface_pressure=surf_p[0],
        temperature=temp[0],
        salinity=salt[0],
        eos_type='teos-10',
    )

    mesh_vars = {
        'LonCell': ('NCells', np.deg2rad([15.0, 140.0, 260.0])),
        'LatCell': ('NCells', np.deg2rad([0.0, 30.0, -50.0])),
        'AreaCell': ('NCells', np.array([2.0e10, 1.0e10, 1.0e10])),
    }
    vert_vars = {
        'BottomGeomDepth': ('NCells', bottom),
        'MinLayerCell': ('NCells', np.array([1, 1, 1])),
        'MaxLayerCell': ('NCells', np.array([2, 1, 0])),
        'RefPseudoThickness': (('NCells', 'NVertLayers'), ref_pseudo),
        'VertCoordMovementWeights': ('NVertLayers', np.ones(2)),
    }
    state_vars = {
        'PseudoThickness': (('time', 'NCells', 'NVertLayers'), pseudo),
        'SurfacePressure': (('time', 'NCells'), surf_p),
        'Temperature': (('time', 'NCells', 'NVertLayers'), temp),
        'Salinity': (('time', 'NCells', 'NVertLayers'), salt),
        'NormalVelocity': (
            ('time', 'NEdges', 'NVertLayers'),
            np.ones((1, 4, 2)),
        ),
        'OSBLDepth': (('time', 'NCells'), np.ones((1, 3))),
    }

    if split:
        mesh_path = base_dir / 'mesh.nc'
        vert_path = base_dir / 'vert_coord.nc'
        state_path = base_dir / 'init.nc'
        xr.Dataset(mesh_vars).to_netcdf(mesh_path)
        xr.Dataset(vert_vars).to_netcdf(vert_path)
        xr.Dataset(state_vars).to_netcdf(state_path)
        return state_path, mesh_path, vert_path, orig_ssh

    combined_path = base_dir / 'omega.u02-oi30.20261112.nc'
    ds = xr.Dataset(
        {**mesh_vars, **vert_vars, **state_vars},
        attrs={'SimulationTime': '0001-01-05_00:00:00'},
    )
    ds.to_netcdf(combined_path)
    return combined_path, None, None, orig_ssh
