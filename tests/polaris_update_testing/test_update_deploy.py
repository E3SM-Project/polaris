import shlex
import subprocess
from pathlib import Path

import polaris_update_deploy
import pytest
from pr_test_rows import Row
from update_fixtures import (
    ALBANY_VIEW,
    SHARED_SPACK,
    SHARED_VIEW,
    make_tester,
    write_load_script,
)

SHARED_PATH = f'{SHARED_SPACK}/dev_polaris_1.2.0'


@pytest.fixture
def tester(tmp_path, monkeypatch):
    return make_tester(tmp_path, monkeypatch)


def test_deploy_command(tester):
    fixture, manifest, _ = tester
    (deployment,) = _deploy(fixture, manifest, 'aurora')

    # aurora's config also lists intelgpu, which the PR does not support
    assert deployment.command == [
        './deploy.py',
        '--deploy-spack',
        '--machine',
        'aurora',
        '--compiler',
        'intel',
        '--mpi',
        'mpich',
    ]
    assert polaris_update_deploy.get_deploy_command(
        'pm-gpu',
        [Row('pm-gpu', 'gnugpu', 'mpich', model='omega')],
        spack_path='/test/spack',
        recreate=True,
    )[-6:] == [
        'gnugpu',
        '--mpi',
        'mpich',
        '--spack-path',
        '/test/spack',
        '--recreate',
    ]


def test_deploy_command_mache_branch(tester):
    fixture, manifest, _ = tester
    (deployment,) = _deploy(
        fixture,
        manifest,
        'aurora',
        mache_fork='E3SM-Project/mache',
        mache_branch='update-to-5.3.0',
    )

    assert deployment.command[-4:] == [
        '--mache-fork',
        'E3SM-Project/mache',
        '--mache-branch',
        'update-to-5.3.0',
    ]
    with pytest.raises(polaris_update_deploy.DeployError, match='both'):
        _deploy(fixture, manifest, 'aurora', mache_fork='E3SM-Project/mache')


def test_deploy_command_supported_compilers(tester):
    fixture, manifest, _ = tester

    # chrysalis/gnu has two rows, but is deployed once
    (deployment,) = _deploy(fixture, manifest, 'chrysalis')

    assert deployment.command[4:] == [
        '--compiler',
        'gnu',
        'intel',
        '--mpi',
        'openmpi',
        'openmpi',
    ]


def test_deploy_without_run(tester, monkeypatch):
    fixture, manifest, _ = tester
    ran = _mock_run(monkeypatch)

    (deployment,) = _deploy(fixture, manifest, 'chrysalis')

    assert not deployment.ran
    assert ran == []
    assert deployment.spack_path == SHARED_PATH
    assert deployment.missing == ['chrysalis/gnu', 'chrysalis/intel']
    text = polaris_update_deploy.format_deployments(
        [deployment], fixture.polaris_dir
    )
    assert "With the requester's permission, run deploy again with --run" in (
        text
    )
    assert './deploy.py --deploy-spack --machine chrysalis' in text


def test_deploy_run(tester, monkeypatch):
    fixture, manifest, _ = tester
    ran = _mock_run(monkeypatch)
    write_load_script(
        Path(fixture.polaris_dir) / 'load_polaris_chrysalis_gnu_openmpi.sh',
        fixture.polaris_dir,
    )

    (deployment,) = _deploy(fixture, manifest, 'chrysalis', run=True)

    assert deployment.ran
    assert ran == [
        (
            f'cd {fixture.polaris_dir} && {shlex.join(deployment.command)}',
            fixture.polaris_dir,
        )
    ]
    assert Path(deployment.log).name == 'deploy_chrysalis.log'
    # the intel rows still need a load script that uses the deployment
    assert deployment.missing == ['chrysalis/intel']


def test_deploy_test_environments(tester, monkeypatch):
    fixture, manifest, _ = tester
    _mock_run(monkeypatch)
    # a load script that uses the shared environments is not one for a test
    # deployment
    write_load_script(
        Path(fixture.polaris_dir) / 'load_polaris_chrysalis_gnu_openmpi.sh',
        fixture.polaris_dir,
    )

    (deployment,) = _deploy(
        fixture, manifest, 'chrysalis', spack_path='/test/spack', run=True
    )

    assert deployment.spack_path == '/test/spack'
    assert deployment.command[-2:] == ['--spack-path', '/test/spack']
    assert deployment.missing == ['chrysalis/gnu', 'chrysalis/intel']


def test_deploy_perlmutter(tester, monkeypatch):
    fixture, manifest, _ = tester
    _mock_run(monkeypatch)

    deployments = _deploy(fixture, manifest, 'pm-gpu')

    assert [deployment.machine for deployment in deployments] == [
        'pm-cpu',
        'pm-gpu',
    ]


def test_deploy_failure(tester, monkeypatch):
    fixture, manifest, _ = tester
    _mock_run(monkeypatch, returncode=1)

    with pytest.raises(polaris_update_deploy.DeployError, match='failed'):
        _deploy(fixture, manifest, 'chrysalis', run=True)


#: the rows of the PR with MALI that Albany supports
MALI_ROWS = [
    'aurora/intel/omega',
    'chrysalis/gnu/mpas-ocean',
    'chrysalis/gnu/omega',
    'chrysalis/gnu/mali',
    'pm-cpu/gnu/omega',
    'pm-cpu/gnu/mali',
    'pm-gpu/gnugpu/omega',
]


def test_deploy_albany_after_others(tmp_path, monkeypatch):
    fixture, manifest, _ = make_tester(
        tmp_path, monkeypatch, mali=True, row_names=MALI_ROWS
    )
    ran = _mock_run(monkeypatch)
    polaris_dir = Path(fixture.polaris_dir)
    write_load_script(
        polaris_dir / 'load_polaris_chrysalis_gnu_openmpi.sh',
        fixture.polaris_dir,
    )
    write_load_script(
        polaris_dir / 'load_polaris_albany_chrysalis_gnu_openmpi.sh',
        fixture.polaris_dir,
        view=ALBANY_VIEW,
    )

    plain, albany = _deploy(fixture, manifest, 'chrysalis', run=True)

    assert not plain.albany
    assert '--with-albany' not in plain.command
    assert albany.albany
    # only the MALI rows' compilers, with Albany
    assert albany.command == [
        './deploy.py',
        '--deploy-spack',
        '--machine',
        'chrysalis',
        '--compiler',
        'gnu',
        '--mpi',
        'openmpi',
        '--with-albany',
    ]
    assert Path(albany.log).name == 'deploy_chrysalis_albany.log'
    # both in the same checkout, the one with Albany second
    assert ran == [
        (
            f'cd {fixture.polaris_dir} && {shlex.join(plain.command)}',
            fixture.polaris_dir,
        ),
        (
            f'cd {fixture.polaris_dir} && {shlex.join(albany.command)}',
            fixture.polaris_dir,
        ),
    ]
    assert plain.missing == []
    assert albany.missing == []
    text = polaris_update_deploy.format_deployments(
        [plain, albany], fixture.polaris_dir
    )
    assert (
        f'chrysalis with Albany, for MALI and FAnSSIE rows: {SHARED_PATH}'
        in text
    )


def test_deploy_albany_in_job(tmp_path, monkeypatch):
    fixture, manifest, _ = make_tester(
        tmp_path, monkeypatch, mali=True, row_names=MALI_ROWS
    )
    # as if Albany could not be built on Chrysalis's login nodes
    monkeypatch.setattr(
        polaris_update_deploy, 'ALBANY_JOB_MACHINES', frozenset({'chrysalis'})
    )
    ran = _mock_run(monkeypatch)
    spack_path = tmp_path / 'spack'

    plain, albany = _deploy(
        fixture, manifest, 'chrysalis', spack_path=str(spack_path), run=True
    )

    # the environments without Albany are deployed, but not those with it
    assert plain.ran
    assert not albany.ran
    assert albany.needs_job
    assert len(ran) == 1
    text = polaris_update_deploy.format_deployments(
        [plain, albany], fixture.polaris_dir
    )
    assert 'Build it in a batch job' in text
    assert shlex.join(albany.command) in text

    # once a job has built them, deploy only writes the load scripts
    view = (
        spack_path
        / 'var/spack/environments/spack_env_albany_gnu_openmpi/.spack-env/view'
    )
    view.mkdir(parents=True)
    plain, albany = _deploy(
        fixture, manifest, 'chrysalis', spack_path=str(spack_path), run=True
    )
    assert albany.ran
    assert not albany.needs_job

    # but recreating them needs a job again
    plain, albany = _deploy(
        fixture,
        manifest,
        'chrysalis',
        spack_path=str(spack_path),
        recreate=True,
        run=True,
    )
    assert not albany.ran
    assert albany.needs_job


def test_deploy_albany_load_scripts(tmp_path, monkeypatch):
    fixture, manifest, _ = make_tester(
        tmp_path, monkeypatch, mali=True, row_names=MALI_ROWS
    )
    polaris_dir = Path(fixture.polaris_dir)
    path = polaris_dir / 'load_polaris_chrysalis_gnu_openmpi.sh'
    albany_path = polaris_dir / 'load_polaris_albany_chrysalis_gnu_openmpi.sh'

    # only a load script with Albany, which the other rows cannot use
    write_load_script(albany_path, fixture.polaris_dir, view=ALBANY_VIEW)
    plain, albany = _deploy(fixture, manifest, 'chrysalis')
    assert plain.missing == ['chrysalis/gnu']
    assert albany.missing == []

    # each kind of load script must use its kind of environment
    write_load_script(path, fixture.polaris_dir, view=ALBANY_VIEW)
    write_load_script(albany_path, fixture.polaris_dir)
    plain, albany = _deploy(fixture, manifest, 'chrysalis')
    assert plain.missing == ['chrysalis/gnu']
    assert albany.missing == ['chrysalis/gnu']

    write_load_script(path, fixture.polaris_dir)
    albany_path.unlink()
    plain, albany = _deploy(fixture, manifest, 'chrysalis')
    assert plain.missing == []
    assert albany.missing == ['chrysalis/gnu']


def test_deploy_albany_only_where_supported(tmp_path, monkeypatch):
    fixture, manifest, _ = make_tester(
        tmp_path, monkeypatch, mali=True, row_names=MALI_ROWS
    )

    deployments = _deploy(fixture, manifest, 'pm-gpu')

    # the PR lists a MALI row on pm-gpu, but Albany does not support it there
    assert [(d.machine, d.albany) for d in deployments] == [
        ('pm-cpu', False),
        ('pm-cpu', True),
        ('pm-gpu', False),
    ]
    assert deployments[1].command[4:9] == [
        '--compiler',
        'gnu',
        '--mpi',
        'mpich',
        '--with-albany',
    ]
    # aurora has no MALI rows
    (deployment,) = _deploy(fixture, manifest, 'aurora')
    assert not deployment.albany


def test_deploy_albany_refuses_unsupported_rows(tmp_path, monkeypatch):
    fixture, manifest, _ = make_tester(tmp_path, monkeypatch, mali=True)

    with pytest.raises(
        polaris_update_deploy.DeployError, match='pm-gpu/gnugpu/mali'
    ):
        _deploy(fixture, manifest, 'pm-gpu')


def test_deploy_albany_for_fanssie_rows(tmp_path, monkeypatch):
    fixture, manifest, _ = make_tester(
        tmp_path,
        monkeypatch,
        fanssie=True,
        row_names=['chrysalis/gnu/omega', 'chrysalis/gnu/fanssie'],
    )

    plain, albany = _deploy(fixture, manifest, 'chrysalis')

    # FAnSSIE rows build MALI too, so they need the environments with Albany
    assert albany.albany
    assert albany.command[4:9] == [
        '--compiler',
        'gnu',
        '--mpi',
        'openmpi',
        '--with-albany',
    ]
    assert albany.missing == ['chrysalis/gnu']

    # every row: pm-gpu, where Albany is not supported, has a MALI row but
    # no FAnSSIE row, since it has no MPAS-Ocean row
    (tmp_path / 'all').mkdir()
    fixture, manifest, _ = make_tester(
        tmp_path / 'all', monkeypatch, fanssie=True
    )
    with pytest.raises(polaris_update_deploy.DeployError) as error:
        _deploy(fixture, manifest, 'pm-gpu')
    assert 'pm-gpu/gnugpu/mali' in str(error.value)
    assert 'pm-gpu/gnugpu/fanssie' not in str(error.value)


def test_albany_view():
    assert polaris_update_deploy.is_albany_view(ALBANY_VIEW)
    assert not polaris_update_deploy.is_albany_view(SHARED_VIEW)


def test_spack_kind(tester):
    fixture, _, _ = tester
    polaris_dir = fixture.polaris_dir

    assert (
        polaris_update_deploy.get_spack_kind(
            polaris_dir, 'chrysalis', SHARED_VIEW
        )
        == 'shared'
    )
    assert (
        polaris_update_deploy.get_spack_kind(
            polaris_dir, 'chrysalis', '/test/spack/var/spack/environments/x'
        )
        == 'test'
    )
    assert polaris_update_deploy.get_spack_path(SHARED_VIEW) == SHARED_PATH


def test_read_environment(tester, monkeypatch):
    fixture, _, _ = tester

    environment = polaris_update_deploy.read_environment(
        fixture.polaris_dir, 'chrysalis'
    )

    assert environment['spack'] == 'shared'
    assert environment['spack_path'] == SHARED_PATH
    assert environment['polaris_version'] == '1.2.0-alpha.1'
    assert environment['mache_version']
    assert environment['mache_source'] in ('branch', 'release')

    monkeypatch.delenv('MACHE_DEPLOY_SPACK_LIBRARY_VIEW')
    with pytest.raises(polaris_update_deploy.DeployError, match='no Spack'):
        polaris_update_deploy.read_environment(
            fixture.polaris_dir, 'chrysalis'
        )


def _deploy(fixture, manifest, machine, **kwargs):
    return polaris_update_deploy.run_deploy(
        config=fixture.config,
        fork=fixture.fork,
        branch=manifest.branch,
        machine=machine,
        polaris_dir=fixture.polaris_dir,
        **kwargs,
    )


def _mock_run(monkeypatch, returncode=0):
    """A stand-in for running ./deploy.py; git still runs"""
    ran = []
    original = subprocess.run

    def run(command, *args, **kwargs):
        if command[:3] != ['/bin/bash', '-l', '-c']:
            return original(command, *args, **kwargs)
        # a clean login shell, with none of the loaded environment
        assert 'POLARIS_MACHINE' not in kwargs['env']
        ran.append((command[3], kwargs['cwd']))
        return subprocess.CompletedProcess(command, returncode)

    monkeypatch.setattr(subprocess, 'run', run)
    return ran


@pytest.mark.parametrize(
    'installer, direct_url, source',
    [
        ('conda', '{"dir_info": {}, "url": "file:///build"}', 'release'),
        ('pip', '{"dir_info": {}, "url": "file:///clone"}', 'branch'),
        ('pip', None, 'release'),
        ('pip', '{"archive_info": {}, "url": "https://x.whl"}', 'release'),
    ],
)
def test_mache_source(monkeypatch, installer, direct_url, source):
    loaded = polaris_update_deploy.mache.__version__
    distributions = {
        # an older mache's metadata, left behind under the old name
        'mache': _Distribution('5.0.0rc1', 'pip', '{"dir_info": {}}'),
        'e3sm-mache': _Distribution(loaded, installer, direct_url),
    }
    metadata = polaris_update_deploy.importlib.metadata
    monkeypatch.setattr(metadata, 'distribution', distributions.__getitem__)

    assert polaris_update_deploy.get_mache_source() == source


class _Distribution:
    """A stand-in for an installed distribution's metadata"""

    def __init__(self, version, installer, direct_url):
        self.version = version
        self.files = {
            'INSTALLER': f'{installer}\n',
            'direct_url.json': direct_url,
        }

    def read_text(self, filename):
        return self.files.get(filename)
