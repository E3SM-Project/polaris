import io
import os
import tarfile

import eccodes
import numpy as np
import pytest
import xarray as xr

from polaris.ocean.cfsr.cycle import (
    build_cfsr_sources,
    cleanup_staged_cfsr_input,
    format_cfsr_cycle,
    get_cfsr_database_filename,
    get_cfsr_year_month,
    resolve_cfsr_file,
    stage_cfsr_input_at_setup,
    validate_cfsr_grib,
)
from polaris.tasks.e3sm.init import e3sm_init
from polaris.tasks.mesh import mesh as mesh_component
from polaris.tasks.ocean import Ocean, ocean
from polaris.tasks.ocean.realistic_global import add_realistic_global_tasks
from polaris.tasks.ocean.realistic_global.hydrography.cfsr.steps import (
    get_cfsr_steps,
)


@pytest.mark.parametrize(
    ('year', 'month'),
    [(1978, 12), (2000, 0), (2000, 13), (2025, -1)],
)
def test_year_and_month_bounds_are_enforced(year, month):
    _, steps = _get_steps(year=year, month=month)
    with pytest.raises(ValueError):
        get_cfsr_year_month(steps['cfsr_prepare'].config)


def test_cfsr_and_cfsv2_url_and_database_routing():
    assert format_cfsr_cycle(2011, 3) == '201103'
    assert get_cfsr_database_filename(2011, 3) == 'ocnh01.gdas.2011030100.grb2'
    assert (
        get_cfsr_database_filename(2011, 4)
        == 'cdas1.t00z.ocngrbh01.20110401.grib2'
    )

    cfsr_sources = build_cfsr_sources(2005, 7, archive='auto')
    assert 'prod-cfs-reanalysis' in cfsr_sources[0][0]
    assert cfsr_sources[0][1] == 'ocnh01.gdas.2005070100.grb2'

    with pytest.raises(ValueError, match='April 2011'):
        build_cfsr_sources(2005, 7, archive='gdex')

    cfsv2_auto = build_cfsr_sources(2024, 8, archive='auto')
    assert len(cfsv2_auto) == 2
    assert cfsv2_auto[0][1] == 'cdas1.t00z.ocngrbh01.20240801.grib2'
    assert cfsv2_auto[1][0].endswith('cdas1.20240801.ocngrbh.tar')
    assert len(build_cfsr_sources(2024, 8, archive='ncei')) == 1
    assert len(build_cfsr_sources(2024, 8, archive='gdex')) == 1


def test_grib_validation_checks_framing_cycle_and_levels(tmp_path):
    html_file = tmp_path / 'login.grib2'
    html_file.write_bytes(b'<html>not grib</html>')
    with pytest.raises(ValueError, match='not GRIB'):
        validate_cfsr_grib(str(html_file), 2024, 8)

    trunc_file = tmp_path / 'trunc.grib2'
    trunc_file.write_bytes(b'GRIB0000bad!')
    with pytest.raises(ValueError, match='Incomplete'):
        validate_cfsr_grib(str(trunc_file), 2024, 8)

    valid_cfsv2 = tmp_path / 'valid_20240801.grib2'
    _write_synthetic_grib(str(valid_cfsv2), data_date=20240801, cfsv2_avg=True)
    validate_cfsr_grib(str(valid_cfsv2), 2024, 8)

    with pytest.raises(ValueError, match='00Z'):
        validate_cfsr_grib(str(valid_cfsv2), 2024, 9)

    bad_step = tmp_path / 'bad_step.grib2'
    _write_synthetic_grib(str(bad_step), data_date=20240801, cfsv2_avg=False)
    with pytest.raises(ValueError, match='first-hour average'):
        validate_cfsr_grib(str(bad_step), 2024, 8)

    mismatched = tmp_path / 'mismatched.grib2'
    _write_synthetic_grib(
        str(mismatched),
        data_date=20000101,
        cfsv2_avg=False,
        s_levels=(5,),
    )
    with pytest.raises(ValueError, match='matching subsurface'):
        validate_cfsr_grib(str(mismatched), 2000, 1)


def test_stage_cfsr_input_at_setup_uses_work_dir_and_optional_cleanup(
    tmp_path, monkeypatch
):
    _, steps = _get_steps(year=2024, month=8)
    step = steps['cfsr_prepare']
    db_root = tmp_path / 'db'
    work_dir = tmp_path / 'work'
    step.config.set('paths', 'database_root', str(db_root))
    step.config.set('cfsr', 'archive', 'gdex')
    step.work_dir = str(work_dir / step.subdir)
    step.base_work_dir = str(work_dir)
    os.makedirs(step.work_dir, exist_ok=True)

    # download=False fails cleanly at setup when file is missing
    step.config.set('download', 'download', 'False')
    with pytest.raises(OSError, match='downloading is disabled'):
        stage_cfsr_input_at_setup(step)

    # Build an in-memory GDEX tar bundle containing cdas1.t00z.ocngrbh01.grib2
    grib_src = tmp_path / 'payload.grib2'
    _write_synthetic_grib(str(grib_src), data_date=20240801, cfsv2_avg=True)
    tar_bytes = io.BytesIO()
    with tarfile.open(fileobj=tar_bytes, mode='w') as tar:
        tar.add(str(grib_src), arcname='nested/cdas1.t00z.ocngrbh01.grib2')
    opener = _FakeTarOpener(tar_bytes.getvalue())

    monkeypatch.setattr('urllib.request.urlopen', opener)
    step.config.set('download', 'download', 'True')
    step.setup()
    assert step.cf_check
    # Keep unit test offline from GitHub CF XML table downloads
    step.cf_check = False
    step.process_inputs_and_outputs()

    assert len(opener.calls) == 1
    assert not db_root.exists()
    expected_work_grib = (
        work_dir / step.subdir / 'cdas1.t00z.ocngrbh01.20240801.grib2'
    )
    assert expected_work_grib.is_file()
    link_path = work_dir / step.subdir / 'cfsr_source.grib2'
    assert link_path.is_symlink()

    # Second call in the same work_dir reuses the validated file offline
    resolved, downloaded = resolve_cfsr_file(
        2024, 8, str(expected_work_grib.parent), allow_download=False
    )
    assert not downloaded
    assert resolved == str(expected_work_grib)
    assert len(opener.calls) == 1

    # keep_source_file=False removes both symlink and work_dir download
    step.config.set('cfsr', 'keep_source_file', 'False')
    cleanup_staged_cfsr_input(step)
    assert not link_path.exists()
    assert not expected_work_grib.exists()

    # Explicit download_dir is preserved even when keep_source_file=False
    cache_dir = tmp_path / 'user_cache'
    step.inputs = []
    step.config.set('cfsr', 'download_dir', str(cache_dir))
    step.process_inputs_and_outputs()
    cached_grib = cache_dir / 'cdas1.t00z.ocngrbh01.20240801.grib2'
    assert cached_grib.is_file()
    assert link_path.is_symlink()
    cleanup_staged_cfsr_input(step)
    assert not link_path.exists()
    assert cached_grib.is_file()


@pytest.mark.parametrize('include_ssh', [True, False])
def test_prepare_and_extrapolate_steps_end_to_end(
    tmp_path, monkeypatch, include_ssh
):
    source_nc = tmp_path / 'synthetic_cfsr.nc'
    _write_synthetic_cfsr_netcdf(str(source_nc), include_ssh=include_ssh)
    topo_nc = tmp_path / 'topo_0.25.nc'
    _write_synthetic_quarter_deg_topo(str(topo_nc))

    _, steps = _get_steps(year=2018, month=10)
    prepare_step = steps['cfsr_prepare']
    extrap_step = steps['cfsr_extrapolate']
    for step in (prepare_step, extrap_step):
        step.config.set('cfsr', 'cfsr_file', str(source_nc))
        step.config.set('cfsr', 'include_ssh', str(include_ssh))

    prep_dir = tmp_path / 'prepare'
    prep_dir.mkdir()
    prepare_step.work_dir = str(prep_dir)
    prepare_step.base_work_dir = str(tmp_path)
    prepare_step.config.set('paths', 'database_root', str(tmp_path / 'db'))
    prepare_step.setup()
    assert prepare_step.cf_check
    prepare_step.cf_check = False
    prepare_step.process_inputs_and_outputs()

    monkeypatch.chdir(prep_dir)
    prepare_step.run()

    combined_file = prep_dir / 'cfsr_combined_201810.nc'
    assert combined_file.is_file()
    with xr.open_dataset(combined_file) as ds_comb:
        assert ds_comb.ct_an.dtype == np.float32
        assert ds_comb.sa_an.dtype == np.float32
        assert 'CF-' in ds_comb.attrs.get('Conventions', '')
        assert ds_comb.attrs['year'] == 2018
        assert ds_comb.attrs['month'] == 10
        assert ds_comb.attrs['cfsr_cycle'] == '201810'
        assert ('ssh' in ds_comb) is include_ssh

    extrap_dir = tmp_path / 'extrapolate'
    extrap_dir.mkdir()
    extrap_step.setup()
    assert extrap_step.cf_check
    os.symlink(combined_file, extrap_dir / 'cfsr.nc')
    os.symlink(topo_nc, extrap_dir / 'topography_0.25.nc')
    monkeypatch.chdir(extrap_dir)
    extrap_step.run()

    extrap_file = extrap_dir / 'cfsr_0.5_201810_extrap.nc'
    assert extrap_file.is_file()
    with xr.open_dataset(extrap_file) as ds_ext:
        assert ds_ext.ct_an.dtype == np.float32
        assert ds_ext.sa_an.dtype == np.float32
        assert 'CF-' in ds_ext.attrs.get('Conventions', '')
        assert np.all(np.isfinite(ds_ext.ct_an.values))
        assert np.all(np.isfinite(ds_ext.sa_an.values))
        assert ds_ext.attrs['year'] == 2018
        assert ds_ext.attrs['month'] == 10
        if include_ssh:
            assert ds_ext.ssh.dtype == np.float32
            assert np.all(np.isfinite(ds_ext.ssh.values))
        else:
            assert 'ssh' not in ds_ext


def test_cached_cfsr_step_without_cache_entry_fails_at_setup(tmp_path):
    component, steps = _get_steps(year=2022, month=5)
    step = steps['cfsr_extrapolate']
    component.cached_files = {
        f'{step.path}/cfsr_0.5_202001_extrap.nc': 'cached.nc',
    }
    step.cached = True
    step.setup()
    step.work_dir = str(tmp_path)
    step.base_work_dir = str(tmp_path)
    with pytest.raises(ValueError, match='has not been added to the cache'):
        step.process_inputs_and_outputs()


def test_realistic_global_registers_cfsr_and_cfsr_patch_tasks():
    component = Ocean()
    add_realistic_global_tasks(component=component)
    assert 'spherical/realistic_global/hydrography/cfsr' in component.tasks
    assert 'spherical/realistic_global/cfsr_patch' in component.tasks


@pytest.fixture(autouse=True)
def _empty_shared_components():
    yield
    for comp in (e3sm_init, mesh_component, ocean):
        comp.tasks.clear()
        comp.steps.clear()
        comp.configs.clear()


def _get_steps(year: int, month: int):
    component = Ocean()
    steps, config = get_cfsr_steps(component=component, include_viz=True)
    config.add_from_package('polaris', 'default.cfg')
    config.set('cfsr', 'year', str(year))
    config.set('cfsr', 'month', str(month))
    return component, steps


class _FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


class _FakeTarOpener:
    def __init__(self, payload: bytes):
        self.payload = payload
        self.calls: list[str] = []

    def __call__(self, url: str, timeout: int = 60) -> _FakeResponse:
        self.calls.append(url)
        return _FakeResponse(self.payload)


def _write_synthetic_grib(
    path: str,
    data_date: int,
    cfsv2_avg: bool,
    pt_levels: tuple[int, ...] = (5, 15),
    s_levels: tuple[int, ...] = (5, 15),
) -> None:
    with open(path, 'wb') as out:
        for short_name, levels in (('avg_pt', pt_levels), ('s', s_levels)):
            for lev in levels:
                msg = eccodes.codes_grib_new_from_samples(
                    'regular_ll_sfc_grib2'
                )
                try:
                    eccodes.codes_set(msg, 'centre', 'kwbc')
                    eccodes.codes_set(msg, 'dataDate', data_date)
                    eccodes.codes_set(msg, 'dataTime', 0)
                    if short_name == 'avg_pt':
                        eccodes.codes_set(msg, 'discipline', 0)
                        eccodes.codes_set(msg, 'parameterCategory', 0)
                        eccodes.codes_set(msg, 'parameterNumber', 2)
                    else:
                        eccodes.codes_set(msg, 'discipline', 10)
                        eccodes.codes_set(msg, 'parameterCategory', 4)
                        eccodes.codes_set(msg, 'parameterNumber', 3)
                    if cfsv2_avg:
                        eccodes.codes_set(
                            msg, 'productDefinitionTemplateNumber', 8
                        )
                        eccodes.codes_set(msg, 'stepType', 'avg')
                        eccodes.codes_set(msg, 'startStep', 0)
                        eccodes.codes_set(msg, 'endStep', 1)
                    eccodes.codes_set(msg, 'typeOfFirstFixedSurface', 160)
                    eccodes.codes_set(msg, 'scaleFactorOfFirstFixedSurface', 0)
                    eccodes.codes_set(
                        msg, 'scaledValueOfFirstFixedSurface', lev
                    )
                    eccodes.codes_write(msg, out)
                finally:
                    eccodes.codes_release(msg)


def _write_synthetic_cfsr_netcdf(path: str, include_ssh: bool) -> None:
    lat = np.array([67.5, 22.5, -22.5, -67.5], dtype=float)
    lon = np.array([22.5, 112.5, 202.5, 292.5], dtype=float)
    depth = np.array([5.0, 100.0, 1000.0], dtype=float)

    temp = np.full((3, 4, 4), 285.15, dtype=float)
    salt = np.full((3, 4, 4), 0.035, dtype=float)
    # Introduce one land cell and one deep bathy-masked cell
    temp[:, 0, 0] = np.nan
    salt[:, 0, 0] = np.nan
    temp[2, 1, 1] = np.nan
    salt[2, 1, 1] = np.nan

    data_vars: dict[
        str, tuple[tuple[str, ...], np.ndarray, dict[str, str]]
    ] = {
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
    }
    if include_ssh:
        ssh = np.array(
            [
                [np.nan, 0.2, -0.1, 0.05],
                [0.1, 0.3, -0.2, 0.0],
                [-0.1, 0.15, -0.25, 0.1],
                [-0.3, -0.2, -0.1, -0.05],
            ],
            dtype=float,
        )
        data_vars['sshg'] = (
            ('lat', 'lon'),
            ssh,
            {'units': 'm', 'positive': 'up'},
        )

    ds = xr.Dataset(
        data_vars=data_vars,
        coords={
            'depthBelowSea': ('depthBelowSea', depth, {'units': '1'}),
            'lat': ('lat', lat),
            'lon': ('lon', lon),
        },
    )
    ds.to_netcdf(path)


def _write_synthetic_quarter_deg_topo(path: str) -> None:
    lat = np.linspace(-78.75, 78.75, 8)
    lon = np.linspace(-157.5, 157.5, 8)
    base_elev = np.full((8, 8), -2500.0, dtype=float)
    ocean_mask = np.ones((8, 8), dtype=float)
    # Mark one 2x2 block as land
    base_elev[6:, :2] = 100.0
    ocean_mask[6:, :2] = 0.0
    ds = xr.Dataset(
        data_vars={
            'base_elevation': (('lat', 'lon'), base_elev, {'units': 'm'}),
            'ice_draft': (
                ('lat', 'lon'),
                np.zeros((8, 8), dtype=float),
                {'units': 'm'},
            ),
            'ocean_mask': (('lat', 'lon'), ocean_mask),
        },
        coords={'lat': ('lat', lat), 'lon': ('lon', lon)},
    )
    ds.to_netcdf(path)
