import subprocess
from pathlib import Path

import polaris_update_setup
import pr_test_setup
import pytest
from polaris_update_manifest import PolarisSide
from update_fixtures import (
    ALBANY_VIEW,
    git,
    load_env,
    make_tester,
    write_load_script,
)


@pytest.fixture
def tester(tmp_path, monkeypatch):
    return make_tester(tmp_path, monkeypatch)


def test_setup_both_models(tester, tmp_path):
    fixture, manifest, calls = tester
    load_script = write_load_script(
        tmp_path / 'load_main.sh', fixture.baseline_dir
    )

    states = _setup(fixture, manifest, baseline_load_script=load_script)

    run_dir = Path(fixture.config.work_base) / manifest.run_name / 'shared'
    (mpas, mpas_dir), (omega, omega_dir) = states
    assert Path(mpas_dir) == run_dir / 'chrysalis_gnu_mpas-ocean'
    assert Path(omega_dir) == run_dir / 'chrysalis_gnu_omega'
    assert (mpas.row, mpas.suite, mpas.model) == (
        'chrysalis/gnu/mpas-ocean',
        'mpaso_pr',
        'mpas-ocean',
    )
    assert mpas.ctest_dir is None
    assert omega.ctest_dir == str(Path(omega_dir) / 'ctest')
    assert mpas.environment['spack'] == 'shared'
    assert [job['name'] for job in mpas.jobs] == ['baseline suite', 'PR suite']
    assert [job['name'] for job in omega.jobs] == [
        'baseline suite',
        'PR suite',
        'CTests',
    ]

    mpas_baseline, mpas_pr, omega_baseline, omega_pr = calls['suite']
    # MPAS-Ocean builds from each checkout's E3SM-Project submodule
    assert mpas_baseline['branch'] is None
    assert mpas_baseline['polaris_dir'] == fixture.baseline_dir
    assert mpas_baseline['load_script'] == load_script
    assert '_e3sm-eeeeeee' in mpas_baseline['work_dir']
    assert mpas_pr['branch'] is None
    assert mpas_pr['polaris_dir'] == fixture.polaris_dir
    assert mpas_pr['baseline_work_dir'] == mpas_baseline['work_dir']
    # Omega builds from worktrees of the pinned commits
    assert omega_baseline['branch'].endswith(fixture.old_pin[:12])
    assert omega_pr['branch'].endswith(fixture.new_pin[:12])
    assert git(omega_pr['branch'], 'rev-parse', 'HEAD') == fixture.new_pin


def test_setup_parallel_by_default(tester, tmp_path):
    fixture, manifest, calls = tester
    load_script = write_load_script(
        tmp_path / 'load_main.sh', fixture.baseline_dir
    )

    _setup(fixture, manifest, baseline_load_script=load_script)

    assert len(calls['suite']) == 4
    assert all(call['parallel'] for call in calls['suite'])


def test_setup_serial(tester, tmp_path):
    fixture, manifest, calls = tester
    load_script = write_load_script(
        tmp_path / 'load_main.sh', fixture.baseline_dir
    )

    _setup(fixture, manifest, baseline_load_script=load_script, parallel=False)

    assert len(calls['suite']) == 4
    assert not any(call['parallel'] for call in calls['suite'])


def test_setup_builds_the_omega_merge(tmp_path, monkeypatch):
    fixture, manifest, calls = make_tester(
        tmp_path, monkeypatch, baseline=None, merge_omega_prs=[600]
    )
    assert manifest.omega_merge is not None

    _setup(fixture, manifest)

    omega_pr = calls['suite'][-1]
    assert omega_pr['model'] == 'omega'
    assert git(omega_pr['branch'], 'rev-parse', 'HEAD') == (
        manifest.omega_merge.commit
    )


def test_setup_one_model(tester):
    fixture, manifest, calls = tester

    ((state, _),) = _setup(
        fixture, manifest, no_baseline='main cannot run', model='mpas-ocean'
    )

    assert state.row == 'chrysalis/gnu/mpas-ocean'
    assert [call['model'] for call in calls['suite']] == ['mpas-ocean']


def test_setup_baseline_from_polaris_main(tester, monkeypatch):
    fixture, manifest, calls = tester
    fixture.config.polaris_main = fixture.baseline_dir
    load_script = write_load_script(
        Path(fixture.baseline_dir) / 'load_polaris_chrysalis_gnu_openmpi.sh',
        fixture.baseline_dir,
    )

    _setup(fixture, manifest)

    mpas_baseline = calls['suite'][0]
    assert mpas_baseline['polaris_dir'] == fixture.baseline_dir
    assert mpas_baseline['load_script'] == load_script

    # main predates Aurora's compiler rename
    load_env(monkeypatch, fixture, 'aurora', 'intel', 'mpich')
    old = write_load_script(
        Path(fixture.baseline_dir) / 'load_polaris_aurora_oneapi-ifx_mpich.sh',
        fixture.baseline_dir,
        machine='aurora',
        compiler='oneapi-ifx',
        mpi='mpich',
    )

    ((state, _),) = _setup(fixture, manifest)

    assert calls['suite'][-2]['load_script'] == old
    assert '/aurora_oneapi-ifx_polaris-' in state.baseline_work_dir


def test_setup_needs_the_baseline_load_script(tester):
    fixture, manifest, _ = tester
    with pytest.raises(pr_test_setup.SetupError, match='polaris_main'):
        _setup(fixture, manifest)


def test_setup_without_baseline(tester):
    fixture, manifest, calls = tester

    states = _setup(
        fixture, manifest, no_baseline='main cannot run', submit=True
    )

    assert all(call['baseline_work_dir'] is None for call in calls['suite'])
    assert [state.no_baseline_reason for state, _ in states] == [
        'main cannot run',
        'main cannot run',
    ]
    # nothing waits on a baseline
    assert all(dependency is None for _, _, dependency in calls['submit'])


def test_setup_manifest_without_baseline(tmp_path, monkeypatch):
    fixture, manifest, calls = make_tester(
        tmp_path, monkeypatch, baseline=None
    )

    states = _setup(fixture, manifest)

    assert len(calls['suite']) == 2
    assert all(state.baseline_work_dir is None for state, _ in states)


def test_setup_baseline_with_former_compiler(tester, tmp_path, monkeypatch):
    fixture, manifest, calls = tester
    load_env(monkeypatch, fixture, 'aurora', 'intel', 'mpich')
    load_script = write_load_script(
        tmp_path / 'load_main_aurora.sh',
        fixture.baseline_dir,
        machine='aurora',
        compiler='oneapi-ifx',
        mpi='mpich',
    )

    ((state, _),) = _setup(fixture, manifest, baseline_load_script=load_script)

    assert state.row == 'aurora/intel/omega'
    assert '/aurora_oneapi-ifx_polaris-' in state.baseline_work_dir


def test_setup_checks_the_pins(tester, tmp_path):
    fixture, manifest, _ = tester
    git(
        fixture.polaris_dir,
        'update-index',
        '--cacheinfo',
        f'160000,{fixture.old_pin},e3sm_submodules/Omega',
    )
    git(fixture.polaris_dir, 'commit', '-q', '-m', 'Pin the old Omega')

    with pytest.raises(pr_test_setup.SetupError, match='pins'):
        _setup(fixture, manifest, no_baseline='main cannot run')


def test_setup_baseline_checkout_has_the_pr(tester, tmp_path):
    fixture, manifest, _ = tester
    load_script = write_load_script(
        tmp_path / 'load_pr.sh', fixture.polaris_dir
    )
    with pytest.raises(pr_test_setup.SetupError, match='contains the PR'):
        _setup(fixture, manifest, baseline_load_script=load_script)


def test_setup_wrong_environment(tester, monkeypatch):
    fixture, manifest, _ = tester
    load_env(monkeypatch, fixture, 'chrysalis', 'intel-classic', 'openmpi')
    with pytest.raises(pr_test_setup.SetupError, match='no row for'):
        _setup(fixture, manifest, no_baseline='main cannot run')

    load_env(monkeypatch, fixture, 'chrysalis', 'gnu', 'openmpi', view='')
    with pytest.raises(pr_test_setup.SetupError, match='no Spack'):
        _setup(fixture, manifest, no_baseline='main cannot run')


@pytest.fixture
def mali_tester(tmp_path, monkeypatch):
    return make_tester(tmp_path, monkeypatch, mali=True)


def test_setup_mali_row_with_albany(mali_tester, tmp_path, monkeypatch):
    fixture, manifest, calls = mali_tester
    load_env(monkeypatch, fixture, 'chrysalis', 'gnu', 'openmpi', albany=True)
    load_script = write_load_script(
        tmp_path / 'load_main.sh', fixture.baseline_dir, view=ALBANY_VIEW
    )

    ((state, row_dir),) = _setup(
        fixture, manifest, baseline_load_script=load_script
    )

    run_dir = Path(fixture.config.work_base) / manifest.run_name / 'shared'
    assert Path(row_dir) == run_dir / 'chrysalis_gnu_mali'
    assert (state.row, state.suite, state.model) == (
        'chrysalis/gnu/mali',
        'mali_pr',
        'mali',
    )
    assert state.ctest_dir is None
    jobs = [job['name'] for job in state.jobs]
    assert jobs == ['baseline suite', 'PR suite']
    baseline, pr = calls['suite']
    # MALI builds from each checkout's MALI-Dev submodule
    assert (baseline['model'], baseline['branch']) == ('mali', None)
    assert baseline['polaris_dir'] == fixture.baseline_dir
    assert '_mali-ddddddd' in baseline['work_dir']
    assert (pr['model'], pr['suite'], pr['branch']) == (
        'mali',
        'mali_pr',
        None,
    )
    assert pr['polaris_dir'] == fixture.polaris_dir
    assert pr['baseline_work_dir'] == baseline['work_dir']


def test_setup_without_albany_leaves_out_mali(mali_tester):
    fixture, manifest, calls = mali_tester

    states = _setup(fixture, manifest, no_baseline='main cannot run')

    assert [state.row for state, _ in states] == [
        'chrysalis/gnu/mpas-ocean',
        'chrysalis/gnu/omega',
    ]
    with pytest.raises(pr_test_setup.SetupError, match='no mali row'):
        _setup(fixture, manifest, no_baseline='main cannot run', model='mali')


def test_setup_mali_needs_albany_baseline(mali_tester, tmp_path, monkeypatch):
    fixture, manifest, _ = mali_tester
    load_env(monkeypatch, fixture, 'chrysalis', 'gnu', 'openmpi', albany=True)
    load_script = write_load_script(
        tmp_path / 'load_main.sh', fixture.baseline_dir
    )

    with pytest.raises(pr_test_setup.SetupError, match='with Albany'):
        _setup(fixture, manifest, baseline_load_script=load_script)


def test_setup_mali_baseline_from_polaris_main(
    mali_tester, tmp_path, monkeypatch
):
    fixture, manifest, calls = mali_tester
    fixture.config.polaris_main = fixture.baseline_dir
    baseline_dir = Path(fixture.baseline_dir)
    write_load_script(
        baseline_dir / 'load_polaris_chrysalis_gnu_openmpi.sh',
        fixture.baseline_dir,
    )
    load_env(monkeypatch, fixture, 'chrysalis', 'gnu', 'openmpi', albany=True)

    # main from before load scripts with Albany had their own name
    with pytest.raises(pr_test_setup.SetupError, match='--no-baseline'):
        _setup(fixture, manifest)

    load_script = write_load_script(
        baseline_dir / 'load_polaris_albany_chrysalis_gnu_openmpi.sh',
        fixture.baseline_dir,
        view=ALBANY_VIEW,
    )

    _setup(fixture, manifest)

    baseline = calls['suite'][0]
    assert (baseline['model'], baseline['load_script']) == (
        'mali',
        load_script,
    )

    # the other rows use the load script without Albany
    load_env(monkeypatch, fixture, 'chrysalis', 'gnu', 'openmpi')
    _setup(fixture, manifest, model='mpas-ocean')
    assert calls['suite'][-2]['load_script'] == str(
        baseline_dir / 'load_polaris_chrysalis_gnu_openmpi.sh'
    )


def test_setup_load_script_tests_albany_or_other_rows(tmp_path, monkeypatch):
    fixture, manifest, _ = make_tester(
        tmp_path,
        monkeypatch,
        mali=True,
        row_names=['chrysalis/gnu/omega', 'pm-cpu/gnu/mali'],
    )
    load_env(monkeypatch, fixture, 'pm-cpu', 'gnu', 'mpich')
    with pytest.raises(pr_test_setup.SetupError, match='only rows'):
        _setup(fixture, manifest, no_baseline='main cannot run')

    load_env(monkeypatch, fixture, 'chrysalis', 'gnu', 'openmpi', albany=True)
    with pytest.raises(pr_test_setup.SetupError, match='there are none'):
        _setup(fixture, manifest, no_baseline='main cannot run')


def test_mali_baseline_needs_mali():
    side = PolarisSide('a' * 40, '1.1.0', 'b' * 40, 'e' * 40)

    with pytest.raises(pr_test_setup.SetupError, match='MALI-Dev'):
        polaris_update_setup._get_albany_baseline_commit(side, 'mali')


def test_fanssie_baseline_needs_fanssie():
    side = PolarisSide('a' * 40, '1.1.0', 'b' * 40, 'e' * 40, 'd' * 40)

    assert (
        polaris_update_setup._get_albany_baseline_commit(side, 'mali')
        == 'd' * 40
    )
    with pytest.raises(pr_test_setup.SetupError, match='FAnSSIE'):
        polaris_update_setup._get_albany_baseline_commit(side, 'fanssie')


def test_setup_fanssie_row_with_albany(tmp_path, monkeypatch):
    fixture, manifest, calls = make_tester(tmp_path, monkeypatch, fanssie=True)
    load_env(monkeypatch, fixture, 'chrysalis', 'gnu', 'openmpi', albany=True)
    load_script = write_load_script(
        tmp_path / 'load_main.sh', fixture.baseline_dir, view=ALBANY_VIEW
    )

    # a load script with Albany tests the MALI and FAnSSIE rows
    (_, (state, row_dir)) = _setup(
        fixture, manifest, baseline_load_script=load_script
    )

    run_dir = Path(fixture.config.work_base) / manifest.run_name / 'shared'
    assert Path(row_dir) == run_dir / 'chrysalis_gnu_fanssie'
    assert (state.row, state.suite, state.model) == (
        'chrysalis/gnu/fanssie',
        'fanssie_pr',
        'fanssie',
    )
    assert state.ctest_dir is None
    baseline, pr = calls['suite'][2:]
    assert (baseline['model'], baseline['suite']) == ('fanssie', 'fanssie_pr')
    assert baseline['polaris_dir'] == fixture.baseline_dir
    # the baseline is named after the FAnSSIE commit it builds
    assert '_fanssie-fffffff' in baseline['work_dir']
    assert (pr['model'], pr['branch']) == ('fanssie', None)
    assert pr['baseline_work_dir'] == baseline['work_dir']

    load_env(monkeypatch, fixture, 'chrysalis', 'gnu', 'openmpi')
    states = _setup(fixture, manifest, no_baseline='main cannot run')
    assert [state.row for state, _ in states] == [
        'chrysalis/gnu/mpas-ocean',
        'chrysalis/gnu/omega',
    ]


def test_fanssie_builds_both_models(tmp_path, monkeypatch):
    calls = []
    original = subprocess.run

    def run(args, *other, **kwargs):
        if args[0] != 'polaris':
            return original(args, *other, **kwargs)
        calls.append(args)

    monkeypatch.setattr(subprocess, 'run', run)
    checked_out: list[str] = []
    monkeypatch.setattr(
        pr_test_setup, '_check_out_fanssie', checked_out.append
    )
    tree = _polaris_checkout(tmp_path, 'FAnSSIE')
    polaris_dir = str(tmp_path / 'polaris')
    build_dir = tmp_path / 'build'

    _suite(tmp_path, 'fanssie_pr', 'fanssie')

    (args,) = calls
    assert checked_out == [polaris_dir]
    # the suite is an ocean suite, whose model is MPAS-Ocean
    assert args[:8] == [
        'polaris',
        'suite',
        '-c',
        'ocean',
        '-t',
        'fanssie_pr',
        '--model',
        'mpas-ocean',
    ]
    assert '--clean_build' in args
    assert _value(args, '--branch') == str(tree)
    assert _value(args, '--landice_branch') == str(tree)
    assert _value(args, '-p') == str(build_dir / 'mpas-ocean')
    assert _value(args, '--landice_path') == str(build_dir / 'mali')

    # a build is finished only with both models
    (build_dir / 'mpas-ocean').mkdir(parents=True)
    (build_dir / 'mpas-ocean' / 'ocean_model').write_text('')
    _suite(tmp_path, 'fanssie_pr', 'fanssie')
    assert '--clean_build' in calls[-1]
    (build_dir / 'mali').mkdir()
    (build_dir / 'mali' / 'landice_model').write_text('')
    _suite(tmp_path, 'fanssie_pr', 'fanssie')
    assert '--clean_build' not in calls[-1]

    # another setup building in the same tree
    Path(f'{tree}.lock').mkdir()
    monkeypatch.setattr(pr_test_setup, 'TREE_LOCK_TIMEOUT', 0)
    monkeypatch.setattr(pr_test_setup.time, 'sleep', lambda seconds: None)
    with pytest.raises(pr_test_setup.SetupError, match='using'):
        _suite(tmp_path, 'fanssie_pr', 'fanssie')


def test_check_out_fanssie(tmp_path):
    fanssie = tmp_path / 'fanssie'
    fanssie.mkdir()
    git(fanssie, 'init', '-q')
    (fanssie / 'a.txt').write_text('a\n')
    git(fanssie, 'add', 'a.txt')
    git(fanssie, 'commit', '-q', '-m', 'Pinned')
    pin = git(fanssie, 'rev-parse', 'HEAD')
    (fanssie / 'b.txt').write_text('b\n')
    git(fanssie, 'add', 'b.txt')
    git(fanssie, 'commit', '-q', '-m', 'Later')
    polaris_dir = tmp_path / 'polaris'
    polaris_dir.mkdir()
    git(polaris_dir, 'init', '-q')
    submodule = 'e3sm_submodules/FAnSSIE'
    git(polaris_dir, 'submodule', 'add', '-q', str(fanssie), submodule)
    git(polaris_dir / submodule, 'checkout', '-q', pin)
    git(polaris_dir, 'add', submodule)
    git(polaris_dir, 'commit', '-q', '-m', 'Pin FAnSSIE')
    git(polaris_dir, 'submodule', 'deinit', '-q', '-f', submodule)

    # Polaris's builds leave the submodule alone, so setup initializes it
    pr_test_setup._check_out_fanssie(str(polaris_dir))
    assert git(polaris_dir / submodule, 'rev-parse', 'HEAD') == pin

    # a checkout someone has moved is not built from
    git(polaris_dir / submodule, 'checkout', '-q', 'HEAD@{1}')
    with pytest.raises(pr_test_setup.SetupError, match='not at its pin'):
        pr_test_setup._check_out_fanssie(str(polaris_dir))


def test_mali_builds_take_turns(tmp_path, monkeypatch):
    calls = []
    original = subprocess.run

    def run(args, *other, **kwargs):
        if args[0] != 'polaris':
            return original(args, *other, **kwargs)
        calls.append(args)

    monkeypatch.setattr(subprocess, 'run', run)
    tree = _polaris_checkout(tmp_path, 'MALI-Dev')

    _suite(tmp_path, 'mali_pr', 'mali')

    (args,) = calls
    assert args[:8] == [
        'polaris',
        'suite',
        '-c',
        'landice',
        '-t',
        'mali_pr',
        '--model',
        'mali',
    ]
    assert '--branch' not in args
    assert '--clean_build' in args

    # another setup building in the same tree
    Path(f'{tree}.lock').mkdir()
    monkeypatch.setattr(pr_test_setup, 'TREE_LOCK_TIMEOUT', 0)
    monkeypatch.setattr(pr_test_setup.time, 'sleep', lambda seconds: None)
    with pytest.raises(pr_test_setup.SetupError, match='using'):
        _suite(tmp_path, 'mali_pr', 'mali')


def test_mpas_ocean_builds_take_turns(tmp_path, monkeypatch):
    calls = []
    original = subprocess.run

    def run(args, *other, **kwargs):
        if args[0] != 'polaris':
            return original(args, *other, **kwargs)
        calls.append(args)

    monkeypatch.setattr(subprocess, 'run', run)
    tree = _polaris_checkout(tmp_path)

    _mpas_ocean_suite(tmp_path)

    (args,) = calls
    assert '--branch' not in args
    # another compiler's build may have left objects in the source tree
    assert '--clean_build' in args
    assert args[:7] == [
        'polaris',
        'suite',
        '-c',
        'ocean',
        '-t',
        'mpaso_pr',
        '--model',
    ]

    # another setup building in the same tree
    Path(f'{tree}.lock').mkdir()
    monkeypatch.setattr(pr_test_setup, 'TREE_LOCK_TIMEOUT', 0)
    monkeypatch.setattr(pr_test_setup.time, 'sleep', lambda seconds: None)
    with pytest.raises(pr_test_setup.SetupError, match='using'):
        _mpas_ocean_suite(tmp_path)


def test_mpas_ocean_refuses_polaris_clone_on_another_filesystem(
    tmp_path, monkeypatch
):
    calls = []
    original = subprocess.run

    def run(args, *other, **kwargs):
        if args[0] != 'polaris':
            return original(args, *other, **kwargs)
        calls.append(args)

    monkeypatch.setattr(subprocess, 'run', run)
    tree = _polaris_checkout(tmp_path)
    polaris_dir = str(tmp_path / 'polaris')
    monkeypatch.setattr(
        pr_test_setup,
        '_device',
        lambda path: 1 if path.startswith(polaris_dir) else 2,
    )

    with pytest.raises(pr_test_setup.SetupError, match='Polaris checkout'):
        _mpas_ocean_suite(tmp_path)
    assert calls == []

    # a submodule that is already initialized costs nothing more
    (tree / '.git').write_text('gitdir: elsewhere\n')
    _mpas_ocean_suite(tmp_path)
    assert len(calls) == 1


def _polaris_checkout(tmp_path, submodule='E3SM-Project'):
    """A Polaris clone with an uninitialized E3SM submodule"""
    polaris_dir = tmp_path / 'polaris'
    tree = polaris_dir / 'e3sm_submodules' / submodule
    tree.mkdir(parents=True)
    subprocess.run(['git', 'init', '--quiet', str(polaris_dir)], check=True)
    return tree


def _mpas_ocean_suite(tmp_path):
    """Set up mpaso_pr from a checkout's E3SM-Project submodule"""
    _suite(tmp_path, 'mpaso_pr', 'mpas-ocean')


def _suite(tmp_path, suite, model):
    """Set up a suite from a checkout's submodule for the model"""
    pr_test_setup.polaris_suite(
        str(tmp_path / 'polaris'),
        suite=suite,
        model=model,
        branch=None,
        build_dir=str(tmp_path / 'build'),
        work_dir=str(tmp_path / 'work'),
    )


def _value(args, flag):
    """The value given for a flag in a command's arguments"""
    return args[args.index(flag) + 1]


def _setup(fixture, manifest, **kwargs):
    return polaris_update_setup.run_setup(
        config=fixture.config,
        fork=fixture.fork,
        branch=manifest.branch,
        polaris_dir=fixture.polaris_dir,
        **kwargs,
    )
