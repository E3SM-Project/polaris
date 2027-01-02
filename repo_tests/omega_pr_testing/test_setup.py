import json
import os
import subprocess
from functools import partial
from pathlib import Path

import omega_pr_coupled
import omega_pr_fixtures
import omega_pr_init
import omega_pr_setup
import pr_test_github
import pr_test_setup
import pytest
from omega_pr_fixtures import (
    CIME_ENV,
    commit,
    git,
    make_complete_baseline,
    make_tester,
)
from pr_test_rows import Row

from polaris.job import SubmissionError

#: the coupled tests a row runs by default
COUPLED = ['ERS_D.T62_oQU240.COMEGA-IAF', 'PEM_D.T62_oQU240.COMEGA-IAF']


@pytest.fixture
def tester(tmp_path, monkeypatch):
    return make_tester(tmp_path, monkeypatch)


@pytest.fixture
def separate(tester, tmp_path):
    """
    A manifest whose baseline runs from a second Polaris checkout, without
    the Polaris changes the PR needs
    """
    fixture, _, calls = tester
    baseline_polaris = tmp_path / 'baseline_polaris'
    git(tmp_path, 'clone', '-q', fixture.polaris_dir, str(baseline_polaris))
    baseline_hash = git(baseline_polaris, 'rev-parse', 'HEAD')
    commit(fixture.polaris_dir, 'stop.txt', 'StopType\n', 'Follow the PR')
    fixture.config.polaris_fork = 'polaris-fork'
    manifest = omega_pr_init.initiate(
        config=fixture.config,
        pull_request=5,
        polaris_dir=fixture.polaris_dir,
        polaris_ref='HEAD',
        baseline_polaris_ref=baseline_hash,
        push=True,
        force=True,
    ).manifest
    load_script = _write_load_script(
        tmp_path / 'load_polaris_chrysalis_intel_openmpi.sh', baseline_polaris
    )
    return fixture, manifest, calls, baseline_polaris, load_script


def test_setup_new_baseline(tester):
    fixture, manifest, calls = tester

    state = _setup(fixture, manifest)

    work_base = Path(fixture.config.work_base)
    baseline = (
        work_base
        / 'baselines'
        / f'chrysalis_intel_polaris-{manifest.polaris_commit[:7]}'
        f'_omega-{manifest.baseline_commit[:7]}' / 'omega_pr'
    )
    row_dir = work_base / manifest.run_name / 'chrysalis_intel'
    assert state.baseline_work_dir == str(baseline)
    assert not state.baseline_reused
    assert state.pr_work_dir == str(row_dir / 'omega_pr')
    assert state.baseline_build_log == str(
        baseline.parent / 'build' / 'build_omega.log'
    )

    # the baseline is set up before the PR suite, each from its own tree
    (baseline_call, pr_call) = calls['suite']
    assert baseline_call['branch'].endswith(manifest.baseline_commit[:12])
    assert pr_call['branch'].endswith(manifest.test_commit[:12])
    assert pr_call['baseline_work_dir'] == str(baseline)
    assert git(baseline_call['branch'], 'rev-parse', 'HEAD') == (
        manifest.baseline_commit
    )

    assert calls['submit'] == []
    assert [job['name'] for job in state.jobs] == [
        'baseline suite',
        'PR suite',
        'CTests',
    ] + COUPLED
    text = pr_test_setup.format_state(state, str(row_dir), 'chrysalis')
    assert 'Nothing was submitted' in text
    assert (
        f'cd {row_dir / "omega_pr"} && sbatch '
        "'--dependency=afterany:<baseline job id>' "
        '--kill-on-invalid-dep=yes job_script.omega_pr.sh'
    ) in text

    saved = json.loads((row_dir / 'setup.json').read_text())
    assert saved['baseline_work_dir'] == str(baseline)


def test_setup_coupled_tests(tester):
    fixture, manifest, calls = tester

    state = _setup(fixture, manifest)

    row_dir = Path(fixture.config.work_base) / manifest.run_name
    row_dir = row_dir / 'chrysalis_intel'
    coupled_dir = row_dir / 'coupled'
    test_tree = calls['suite'][1]['branch']
    # every submodule, for CIME, in the PR's tree only
    assert calls['submodules'] == [test_tree]
    ((env_script, scripts_dir, args),) = calls['create_test']
    assert env_script == CIME_ENV
    assert scripts_dir == os.path.join(test_tree, 'cime', 'scripts')
    assert args == ['./create_test'] + COUPLED + [
        '--machine',
        'chrysalis',
        '--compiler',
        'intel',
        '--test-id',
        manifest.run_name,
        '--no-run',
        '--test-root',
        str(coupled_dir),
        '--output-root',
        str(coupled_dir),
    ]
    cases = [
        str(coupled_dir / f'{test}.chrysalis_intel.{manifest.run_name}')
        for test in COUPLED
    ]
    assert state.coupled_cases == cases
    coupled_jobs = state.jobs[3:]
    assert [job['work_dir'] for job in coupled_jobs] == cases
    assert {job['env_script'] for job in coupled_jobs} == {CIME_ENV}

    text = pr_test_setup.format_state(state, str(row_dir), 'chrysalis')
    assert f'Coupled:    {cases[0]}\n            {cases[1]}\n' in text
    assert (
        'env -i HOME="$HOME" USER="$USER" LOGNAME="$LOGNAME" TERM="$TERM" '
        f"/bin/bash -l -c 'source {CIME_ENV} && cd {cases[0]} && "
        f"./case.submit'"
    ) in text

    # a second setup reuses the cases rather than creating them again
    _setup(fixture, manifest)
    assert len(calls['create_test']) == 1


def test_setup_coupled_tests_aurora_queue(tester, tmp_path):
    _, _, calls = tester
    row = Row('aurora', 'intelgpu', 'mpich', 'aurora, intelgpu, mpich')
    coupled_dir = tmp_path / 'coupled'

    omega_pr_coupled.set_up_coupled_tests(
        row, str(tmp_path / 'tree'), str(coupled_dir), 'pr1-abc', COUPLED
    )

    # Aurora's coupled tests outlast its debug queue, so they ask for the
    # capacity queue and two hours
    ((_, _, args),) = calls['create_test']
    assert args[args.index('--machine') :] == [
        '--machine',
        'aurora',
        '--compiler',
        'intelgpu',
        '--queue',
        'capacity',
        '--walltime',
        '02:00:00',
        '--test-id',
        'pr1-abc',
        '--no-run',
        '--test-root',
        str(coupled_dir),
        '--output-root',
        str(coupled_dir),
    ]


def test_setup_coupled_tests_with_testmods(tester):
    fixture, manifest, calls = tester
    tests = [
        'ERS_D.T62_oQU240.COMEGA-IAF',
        'SMS_D_Ld3.T62_oQU240.COMEGA-IAF.omega-daily_output',
    ]

    state = _setup(fixture, manifest, coupled_tests=tests)

    # CIME needs the machine and compiler before the testmods
    ((_, _, args),) = calls['create_test']
    assert args[1 : args.index('--machine')] == [
        'ERS_D.T62_oQU240.COMEGA-IAF',
        'SMS_D_Ld3.T62_oQU240.COMEGA-IAF.chrysalis_intel.omega-daily_output',
    ]
    coupled_dir = (
        Path(fixture.config.work_base)
        / manifest.run_name
        / 'chrysalis_intel'
        / 'coupled'
    )
    assert state.coupled_cases == [
        str(
            coupled_dir / 'ERS_D.T62_oQU240.COMEGA-IAF.chrysalis_intel.'
            f'{manifest.run_name}'
        ),
        str(
            coupled_dir / 'SMS_D_Ld3.T62_oQU240.COMEGA-IAF.chrysalis_intel.'
            f'omega-daily_output.{manifest.run_name}'
        ),
    ]
    # both built, so both are submitted
    assert [job['name'] for job in state.jobs[3:]] == tests


def test_setup_coupled_build_fails(tester):
    fixture, manifest, _ = tester
    tests = ['ERS_D.T62_oQU240.COMEGA-IAF', 'PEM_D.T62_oQU240.FAIL']

    state = _setup(fixture, manifest, coupled_tests=tests)

    # both are reported, but only the one that built is submitted
    assert len(state.coupled_cases) == 2
    assert [job['name'] for job in state.jobs[3:]] == tests[:1]


def test_setup_rebuilds_failed_coupled_build(tester, monkeypatch):
    fixture, manifest, calls = tester
    tests = ['ERS_D.T62_oQU240.COMEGA-IAF', 'PEM_D.T62_oQU240.FAIL']
    _setup(fixture, manifest, coupled_tests=tests)
    # whatever stopped the build is fixed
    monkeypatch.setattr(omega_pr_fixtures, 'FAILED_BUILDS', [])

    state = _setup(fixture, manifest, coupled_tests=tests)

    # only the case that did not build is created again, and now it is
    # submitted with the other
    created = [
        args[1 : args.index('--machine')]
        for _, _, args in calls['create_test']
    ]
    assert created == [tests, tests[1:]]
    assert [job['name'] for job in state.jobs[3:]] == tests


def test_setup_submit(tester):
    fixture, manifest, calls = tester

    state = _setup(fixture, manifest, submit=True)

    baseline_submit, pr_submit, ctest_submit, *coupled = calls['submit']
    assert baseline_submit[2] is None
    assert pr_submit[2] == '1001'
    assert ctest_submit[2] is None
    assert [(call[1], call[2]) for call in coupled] == [
        ('case.submit', None)
    ] * 2
    assert [job['job_id'] for job in state.jobs] == [
        '1001',
        '1002',
        '1003',
        '1004',
        '1005',
    ]
    assert (Path(state.pr_work_dir) / 'job_id').read_text() == '1002\n'


def test_setup_quiet_when_the_pr_has_not_moved(tester, capsys):
    fixture, manifest, _ = tester

    _setup(fixture, manifest)

    assert 'Warning' not in capsys.readouterr().err


def test_setup_warns_when_the_pr_moved(tester, monkeypatch, capsys):
    fixture, manifest, calls = tester
    omega_pr_fixtures.mock_github(monkeypatch, 'f' * 40)

    _setup(fixture, manifest, submit=True)

    assert (
        f'E3SM-Project/Omega#5 has moved to ffffffffff, but this test '
        f'branch tests {manifest.pr_head[:10]}.'
    ) in capsys.readouterr().err
    assert calls['submit']


def test_setup_warns_when_github_cannot_be_reached(
    tester, monkeypatch, capsys
):
    fixture, manifest, calls = tester

    def get_pull_request(repo, number):
        raise pr_test_github.GitHubError('no route to host')

    monkeypatch.setattr(pr_test_github, 'get_pull_request', get_pull_request)

    _setup(fixture, manifest, submit=True)

    err = capsys.readouterr().err
    assert 'Could not check whether E3SM-Project/Omega#5 has moved' in err
    assert 'no route to host' in err
    assert calls['submit']


def test_setup_parallel_by_default(tester):
    fixture, manifest, calls = tester

    _setup(fixture, manifest)

    baseline_call, pr_call = calls['suite']
    assert baseline_call['parallel']
    assert pr_call['parallel']


def test_setup_serial(tester):
    fixture, manifest, calls = tester

    _setup(fixture, manifest, parallel=False)

    baseline_call, pr_call = calls['suite']
    assert not baseline_call['parallel']
    assert not pr_call['parallel']


def test_setup_without_baseline(tester):
    fixture, manifest, calls = tester

    state = _setup(
        fixture, manifest, submit=True, no_baseline='develop cannot run'
    )

    (pr_call,) = calls['suite']
    assert pr_call['baseline_work_dir'] is None
    assert state.baseline_work_dir is None
    assert state.baseline_build_log is None
    assert state.no_baseline_reason == 'develop cannot run'
    assert [job['name'] for job in state.jobs] == ['PR suite', 'CTests'] + (
        COUPLED
    )
    pr_submit, *_ = calls['submit']
    assert pr_submit[2] is None
    row_dir = Path(state.pr_work_dir).parent
    text = pr_test_setup.format_state(state, str(row_dir), 'chrysalis')
    assert 'Baseline:   none, because develop cannot run' in text


def test_setup_uses_its_own_finished_baseline(tester):
    fixture, manifest, calls = tester
    _setup(fixture, manifest, submit=True)
    baseline_dir = Path(calls['submit'][0][0])
    # main's baseline finished with a failing task, which a run found
    # elsewhere would not be reused with
    (baseline_dir / 'omega_pr_results.json').write_text(
        json.dumps(
            {
                'complete': True,
                'summary': {'total': 2, 'passed': 1, 'failed': 1},
                'tasks': [],
            }
        )
    )
    row_dir = Path(fixture.config.work_base) / manifest.run_name
    for path in sorted(row_dir.rglob('*'), reverse=True):
        path.unlink() if path.is_file() else path.rmdir()

    state = _setup(fixture, manifest, submit=True)

    assert state.baseline_work_dir == str(baseline_dir)
    assert state.baseline_job is None
    assert [job['name'] for job in state.jobs] == ['PR suite', 'CTests'] + (
        COUPLED
    )


def test_setup_refuses_its_own_unfinished_baseline(tester):
    fixture, manifest, calls = tester
    _setup(fixture, manifest, submit=True)
    row_dir = Path(fixture.config.work_base) / manifest.run_name
    for path in sorted(row_dir.rglob('*'), reverse=True):
        path.unlink() if path.is_file() else path.rmdir()

    # the baseline's job ended without finishing its run
    with pytest.raises(pr_test_setup.SetupError, match='not usable'):
        _setup(fixture, manifest, submit=True)


def test_setup_reuses_matching_baseline(tester, tmp_path):
    fixture, manifest, calls = tester
    polaris_hash = git(fixture.polaris_dir, 'rev-parse', 'HEAD')
    existing = make_complete_baseline(
        tmp_path / 'old_tests' / 'baseline', manifest, polaris_hash
    )
    fixture.config.baseline_search_roots = [str(tmp_path / 'old_tests')]

    state = _setup(fixture, manifest, submit=True)

    assert state.baseline_work_dir == str(existing)
    assert state.baseline_reused
    assert [call['branch'] for call in calls['suite']] == [
        str(
            Path(fixture.config.work_base)
            / 'omega'
            / manifest.test_commit[:12]
        )
    ]
    # the PR suite does not wait on anything
    assert calls['submit'][0][2] is None


def test_setup_waits_on_running_baseline(tester, monkeypatch):
    fixture, manifest, calls = tester
    _setup(fixture, manifest, submit=True)
    baseline_dir = Path(calls['submit'][0][0])
    monkeypatch.setattr(
        pr_test_setup, 'is_job_active', lambda job_id, system: True
    )
    # a second PR tested against the same baseline while it is running
    row_dir = Path(fixture.config.work_base) / manifest.run_name
    for path in sorted(row_dir.rglob('*'), reverse=True):
        path.unlink() if path.is_file() else path.rmdir()

    state = _setup(fixture, manifest, submit=True)

    assert state.baseline_work_dir == str(baseline_dir)
    assert state.baseline_job == '1001'
    # the second PR suite, after the first setup's five jobs
    assert calls['submit'][5][2] == '1001'


def test_setup_frontier_avoids_debug_qos(tester, monkeypatch):
    fixture, manifest, calls = tester
    monkeypatch.setenv('POLARIS_MACHINE', 'frontier')
    monkeypatch.setenv('POLARIS_COMPILER', 'craygnu')
    monkeypatch.setenv('POLARIS_MPI', 'mpich')

    state = _setup(fixture, manifest)
    row_dir = Path(state.pr_work_dir).parent
    text = pr_test_setup.format_state(state, str(row_dir), 'frontier')
    assert text.count('--qos=normal --time=01:00:00') == 3

    _setup(fixture, manifest, submit=True)
    # CIME's cases are submitted with CIME's own settings
    assert (
        calls['extra_args']
        == [['--qos=normal', '--time=01:00:00']] * 3 + [None] * 2
    )


def test_setup_aurora_chains_jobs(tester, monkeypatch):
    fixture, manifest, calls = tester
    monkeypatch.setenv('POLARIS_MACHINE', 'aurora')
    monkeypatch.setenv('POLARIS_COMPILER', 'intel')
    monkeypatch.setenv('POLARIS_MPI', 'mpich')
    monkeypatch.setattr(pr_test_setup, 'get_system', lambda machine: 'pbs')

    state = _setup(fixture, manifest)
    row_dir = Path(state.pr_work_dir).parent
    text = pr_test_setup.format_state(state, str(row_dir), 'aurora')
    assert "-W 'depend=afterany:<baseline job id>'" in text
    assert "-W 'depend=afterany:<PR suite job id>'" in text
    assert text.count('-q capacity -l walltime=01:00:00') == 3

    _setup(fixture, manifest, submit=True)
    # each job waits for the one before, so only one is ever queued
    dependencies = [call[2] for call in calls['submit']]
    assert dependencies == [None, '1001', '1002', '1003', '1004']
    assert (
        calls['extra_args']
        == [['-q', 'capacity', '-l', 'walltime=01:00:00']] * 3 + [None] * 2
    )


def test_setup_resumes_after_refused_job(tester, monkeypatch):
    fixture, manifest, calls = tester
    monkeypatch.setenv('POLARIS_MACHINE', 'aurora')
    monkeypatch.setenv('POLARIS_COMPILER', 'intel')
    monkeypatch.setenv('POLARIS_MPI', 'mpich')
    monkeypatch.setattr(pr_test_setup, 'get_system', lambda machine: 'pbs')
    submit_job = pr_test_setup.submit_job

    def refuse_ctests(script, work_dir, system, dependency=None, **kwargs):
        if 'ctest' in script:
            raise SubmissionError('qsub: would exceed per-user limit')
        return submit_job(script, work_dir, system, dependency, **kwargs)

    monkeypatch.setattr(pr_test_setup, 'submit_job', refuse_ctests)
    with pytest.raises(SubmissionError, match='run setup --submit again'):
        _setup(fixture, manifest, submit=True)
    row_dir = Path(fixture.config.work_base) / manifest.run_name
    state = pr_test_setup.read_state(str(row_dir / 'aurora_intel'))
    assert [job['job_id'] for job in state.jobs] == [
        '1001',
        '1002',
        None,
        None,
        None,
    ]
    text = pr_test_setup.format_state(state, str(row_dir), 'aurora')
    assert f'Not yet submitted: CTests, {", ".join(COUPLED)}.' in text

    monkeypatch.setattr(pr_test_setup, 'submit_job', submit_job)
    monkeypatch.setattr(
        pr_test_setup, 'is_job_active', lambda job_id, system: True
    )
    suites = len(calls['suite'])
    state = _setup(fixture, manifest, submit=True)

    # only the refused job and those after it, still waiting on the one
    # before it
    assert len(calls['suite']) == suites
    assert 'ctest' in calls['submit'][-3][1]
    assert calls['submit'][-3][2] == '1002'
    assert [job['job_id'] for job in state.jobs] == [
        '1001',
        '1002',
        '1003',
        '1004',
        '1005',
    ]

    with pytest.raises(pr_test_setup.SetupError, match='already submitted'):
        _setup(fixture, manifest, submit=True)


def test_setup_resumes_after_suites_ran(tester, monkeypatch):
    fixture, manifest, calls = tester
    monkeypatch.setenv('POLARIS_MACHINE', 'aurora')
    monkeypatch.setenv('POLARIS_COMPILER', 'intel')
    monkeypatch.setenv('POLARIS_MPI', 'mpich')
    monkeypatch.setattr(pr_test_setup, 'get_system', lambda machine: 'pbs')
    submit_job = pr_test_setup.submit_job

    def refuse_ctests(script, work_dir, system, dependency=None, **kwargs):
        if 'ctest' in script:
            raise SubmissionError('qsub: would exceed per-user limit')
        return submit_job(script, work_dir, system, dependency, **kwargs)

    monkeypatch.setattr(pr_test_setup, 'submit_job', refuse_ctests)
    with pytest.raises(SubmissionError, match='run setup --submit again'):
        _setup(fixture, manifest, submit=True)
    row_dir = Path(fixture.config.work_base) / manifest.run_name
    state = pr_test_setup.read_state(str(row_dir / 'aurora_intel'))

    # both suites have run and left the queue
    Path(state.pr_work_dir, 'omega_pr_results.json').write_text('{}')
    monkeypatch.setattr(pr_test_setup, 'submit_job', submit_job)
    monkeypatch.setattr(
        pr_test_setup, 'is_job_active', lambda job_id, system: False
    )
    state = _setup(fixture, manifest, submit=True)

    # the CTests no longer wait on the finished PR suite, and the coupled
    # tests still wait on the CTests
    assert 'ctest' in calls['submit'][-3][1]
    assert calls['submit'][-3][2] is None
    assert calls['submit'][-2][2] == '1003'
    assert [job['job_id'] for job in state.jobs] == [
        '1001',
        '1002',
        '1003',
        '1004',
        '1005',
    ]


def test_setup_pin_mismatch(tester):
    fixture, manifest, _ = tester
    git(
        fixture.polaris_dir,
        'update-index',
        '--cacheinfo',
        f'160000,{fixture.develop},e3sm_submodules/Omega',
    )
    git(fixture.polaris_dir, 'commit', '-q', '-m', 'Update Omega')

    with pytest.raises(pr_test_setup.SetupError, match='pins Omega'):
        _setup(fixture, manifest)


def test_setup_baseline_from_second_checkout(separate):
    fixture, manifest, calls, baseline_polaris, load_script = separate
    baseline_hash = manifest.baseline_polaris_commit

    state = _setup(fixture, manifest, baseline_load_script=load_script)

    baseline_call, pr_call = calls['suite']
    assert baseline_call['polaris_dir'] == str(baseline_polaris)
    assert baseline_call['load_script'] == load_script
    assert pr_call['polaris_dir'] == fixture.polaris_dir
    assert pr_call['load_script'] is None
    assert f'polaris-{baseline_hash[:7]}_omega' in state.baseline_work_dir
    assert state.polaris_hash == manifest.polaris_commit
    assert state.baseline_polaris_hash == baseline_hash
    row_dir = Path(state.pr_work_dir).parent
    text = pr_test_setup.format_state(state, str(row_dir), 'chrysalis')
    assert f'{baseline_hash} (baseline)' in text


def test_setup_reuses_baseline_from_second_checkout(separate, tmp_path):
    fixture, manifest, calls, _, load_script = separate
    existing = make_complete_baseline(
        tmp_path / 'old_tests' / 'baseline',
        manifest,
        manifest.baseline_polaris_commit,
    )
    fixture.config.baseline_search_roots = [str(tmp_path / 'old_tests')]

    state = _setup(fixture, manifest, baseline_load_script=load_script)

    assert state.baseline_work_dir == str(existing)
    assert len(calls['suite']) == 1


def test_setup_baseline_from_polaris_main(separate):
    fixture, manifest, calls, baseline_polaris, _ = separate
    # the checkout of main the settings name, with its own load script
    load_script = _write_load_script(
        baseline_polaris / 'load_polaris_chrysalis_intel_openmpi.sh',
        baseline_polaris,
    )
    fixture.config.polaris_main = str(baseline_polaris)

    _setup(fixture, manifest)

    baseline_call, _ = calls['suite']
    assert baseline_call['polaris_dir'] == str(baseline_polaris)
    assert baseline_call['load_script'] == load_script


def test_setup_polaris_main_without_load_script(separate, tmp_path):
    fixture, manifest, _, baseline_polaris, _ = separate
    fixture.config.polaris_main = str(baseline_polaris)
    with pytest.raises(pr_test_setup.SetupError, match='no load script'):
        _setup(fixture, manifest)


def test_setup_needs_baseline_load_script(separate):
    fixture, manifest, _, _, _ = separate
    with pytest.raises(pr_test_setup.SetupError, match='polaris_main'):
        _setup(fixture, manifest)


def test_setup_baseline_checkout_has_pr_polaris(separate, tmp_path):
    fixture, manifest, _, _, _ = separate
    load_script = _write_load_script(
        tmp_path / 'load_pr.sh', Path(fixture.polaris_dir)
    )
    with pytest.raises(pr_test_setup.SetupError, match='baseline Omega'):
        _setup(fixture, manifest, baseline_load_script=load_script)


def test_setup_baseline_load_script_wrong_row(separate, tmp_path):
    fixture, manifest, _, baseline_polaris, _ = separate
    load_script = _write_load_script(
        tmp_path / 'load_gnu.sh', baseline_polaris, compiler='gnu'
    )
    with pytest.raises(pr_test_setup.SetupError, match='POLARIS_COMPILER'):
        _setup(fixture, manifest, baseline_load_script=load_script)


def test_setup_no_baseline_with_baseline_load_script(separate):
    fixture, manifest, _, _, load_script = separate
    with pytest.raises(pr_test_setup.SetupError, match='--no-baseline'):
        _setup(
            fixture,
            manifest,
            baseline_load_script=load_script,
            no_baseline='develop cannot run',
        )


def test_setup_baseline_with_former_compiler(separate, tmp_path):
    fixture, manifest, calls, baseline_polaris, _ = separate
    load_script = _write_load_script(
        tmp_path / 'load_old.sh', baseline_polaris, compiler='oneapi-ifx'
    )
    renames = {('chrysalis', 'intel'): 'oneapi-ifx'}
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(pr_test_setup, 'FORMER_COMPILERS', renames)
        state = _setup(fixture, manifest, baseline_load_script=load_script)

    baseline_call, _ = calls['suite']
    assert baseline_call['load_script'] == load_script
    assert '/chrysalis_oneapi-ifx_polaris-' in state.baseline_work_dir


def test_polaris_suite_in_clean_login_shell(tmp_path, monkeypatch):
    calls = []

    def run(args, cwd, env, check):
        calls.append((args, cwd, env))

    monkeypatch.setattr(subprocess, 'run', run)
    monkeypatch.setenv('POLARIS_BRANCH', '/pr/polaris')
    build_dir = str(tmp_path / 'build')

    pr_test_setup.polaris_suite(
        '/baseline/polaris',
        suite='omega_pr',
        model='omega',
        branch='/omega/tree',
        build_dir=build_dir,
        work_dir='/work',
        load_script='/baseline/polaris/load.sh',
        parallel=False,
    )
    pr_test_setup.polaris_suite(
        '/pr/polaris',
        suite='omega_pr',
        model='omega',
        branch='/omega/tree',
        build_dir=build_dir,
        work_dir='/w',
    )

    (args, cwd, env), (pr_args, _, pr_env) = calls
    assert args[:3] == ['/bin/bash', '-l', '-c']
    assert args[3].startswith(
        'source /baseline/polaris/load.sh && cd /baseline/polaris && '
        'polaris suite -c ocean -t omega_pr --model omega --build'
    )
    assert cwd == '/baseline/polaris'
    # nothing of the loaded environment reaches the baseline's setup
    assert set(env) <= set(pr_test_setup.LOGIN_ENV_VARS)
    # the choice is always passed, since a checkout's default depends on
    # its version
    assert args[3].endswith('--serial')
    assert '--parallel' not in args[3]
    assert pr_args[0] == 'polaris'
    assert pr_args[-1] == '--parallel'
    assert pr_env is None


def test_prepare_tree_once(tester, monkeypatch):
    fixture, manifest, _ = tester
    tree = Path(fixture.config.work_base) / 'omega' / 'tree'
    calls = []
    git = pr_test_setup.git_tools.git

    def counting_git(args, cwd):
        calls.append(args[0])
        return git(args, cwd)

    monkeypatch.setattr(pr_test_setup.git_tools, 'git', counting_git)

    for _ in range(2):
        pr_test_setup.prepare_tree(
            fixture.config.omega_repo, manifest.baseline_commit, str(tree)
        )

    # the submodules are initialized once, and the lock is released
    assert calls.count('submodule') == 1
    assert Path(f'{tree}.ready').exists()
    assert not Path(f'{tree}.lock').exists()


def test_prepare_tree_ignores_marker_of_removed_tree(tester):
    fixture, manifest, _ = tester
    tree = Path(fixture.config.work_base) / 'omega' / 'tree'
    # a tree of the same name, removed without its marker
    marker = Path(f'{tree}{pr_test_setup.ALL_SUBMODULES_SUFFIX}')
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text('old\n')

    pr_test_setup.prepare_tree(
        fixture.config.omega_repo, manifest.baseline_commit, str(tree)
    )

    # so the new tree's submodules are initialized for CIME
    assert not marker.exists()


def test_prepare_tree_repairs_interrupted_tree(tester, tmp_path, monkeypatch):
    fixture, _, _ = tester
    repo = fixture.config.omega_repo
    sub = tmp_path / 'sub'
    sub.mkdir()
    git(sub, 'init', '-q')
    commit(sub, 'e.txt', 'e\n', 'Add e')
    git(repo, 'checkout', '-q', '-b', 'with-sub', 'origin/develop')
    git(repo, 'submodule', 'add', '-q', str(sub), 'externals/sub')
    git(repo, 'commit', '-q', '-m', 'Add a submodule')
    sha = git(repo, 'rev-parse', 'HEAD')
    monkeypatch.setattr(pr_test_setup, 'OMEGA_SUBMODULES', ['externals/sub'])
    tree = Path(fixture.config.work_base) / 'omega' / 'tree'

    # a setup that stopped partway, before it wrote the tree's .ready
    pr_test_setup.prepare_tree(repo, sha, str(tree))
    Path(f'{tree}.ready').unlink()
    (tree / 'a.txt').unlink()
    (tree / 'externals' / 'sub' / 'e.txt').unlink()

    pr_test_setup.prepare_tree(repo, sha, str(tree))

    assert (tree / 'a.txt').exists()
    assert (tree / 'externals' / 'sub' / 'e.txt').exists()


def test_prepare_tree_refuses_clone_on_another_filesystem(tester, monkeypatch):
    fixture, manifest, _ = tester
    repo = fixture.config.omega_repo
    tree = Path(fixture.config.work_base) / 'omega' / 'tree'
    monkeypatch.setattr(pr_test_setup, '_device', partial(_fake_device, repo))

    with pytest.raises(pr_test_setup.SetupError, match='omega_repo'):
        pr_test_setup.prepare_tree(repo, manifest.baseline_commit, str(tree))

    # no worktree was made, and the lock is released
    assert not tree.exists()
    assert not Path(f'{tree}.lock').exists()


def test_prepare_tree_reuses_tree_from_clone_on_another_filesystem(
    tester, monkeypatch
):
    fixture, manifest, _ = tester
    repo = fixture.config.omega_repo
    tree = Path(fixture.config.work_base) / 'omega' / 'tree'
    pr_test_setup.prepare_tree(repo, manifest.baseline_commit, str(tree))
    monkeypatch.setattr(pr_test_setup, '_device', partial(_fake_device, repo))

    # a worktree made before the clone moved costs nothing more to reuse
    pr_test_setup.prepare_tree(repo, manifest.baseline_commit, str(tree))


def test_tree_lock_held_by_another_setup(tmp_path, monkeypatch):
    tree = tmp_path / 'omega' / 'tree'
    Path(f'{tree}.lock').mkdir(parents=True)
    monkeypatch.setattr(pr_test_setup, 'TREE_LOCK_TIMEOUT', 0)
    monkeypatch.setattr(pr_test_setup.time, 'sleep', lambda seconds: None)

    with pytest.raises(pr_test_setup.SetupError, match='remove'):
        pr_test_setup.prepare_tree('/no/repo', 'a' * 40, str(tree))


def test_submodules_match_build_template():
    template = (
        Path(__file__).resolve().parents[2]
        / 'polaris'
        / 'build'
        / 'build_omega.template'
    ).read_text()
    for path in pr_test_setup.OMEGA_SUBMODULES:
        assert path in template


def test_setup_dirty_polaris(tester):
    fixture, manifest, _ = tester
    commit(fixture.polaris_dir, 'README.md', 'Polaris\n', 'Add a README')
    Path(fixture.polaris_dir, 'README.md').write_text('changed\n')

    with pytest.raises(pr_test_setup.SetupError, match='uncommitted'):
        _setup(fixture, manifest)


def test_setup_stale_jigsaw(tester, tmp_path):
    fixture, manifest, _ = tester
    polaris = fixture.polaris_dir
    upstream = _add_jigsaw_submodule(polaris, tmp_path)
    jigsaw = Path(polaris, 'jigsaw-python')
    newer = commit(upstream, 'f.txt', 'f\n', 'Add f')
    git(jigsaw, 'fetch', '-q', 'origin')
    git(jigsaw, 'checkout', '-q', newer)
    git(polaris, 'commit', '-q', '-am', 'Update jigsaw-python')
    # as after a fast-forward that left the submodule where it was
    git(jigsaw, 'checkout', '-q', 'HEAD~1')

    with pytest.raises(pr_test_setup.SetupError, match='jigsaw-python'):
        _setup(fixture, manifest)

    git(polaris, 'submodule', 'update', '-q', 'jigsaw-python')
    pr_test_setup.check_checkout(polaris, manifest.polaris_commit, 'commit')


def test_check_checkout_uninitialized_jigsaw(tester, tmp_path):
    fixture, manifest, _ = tester
    polaris = fixture.polaris_dir
    _add_jigsaw_submodule(polaris, tmp_path)
    git(polaris, 'submodule', 'deinit', '-q', '--force', 'jigsaw-python')

    # ./deploy.py initializes it at the pinned commit
    pr_test_setup.check_checkout(polaris, manifest.polaris_commit, 'commit')


def test_setup_wrong_environment(tester, monkeypatch):
    fixture, manifest, _ = tester
    monkeypatch.setenv('POLARIS_COMPILER', 'gnu')
    with pytest.raises(
        pr_test_setup.SetupError, match='no row for chrysalis/gnu'
    ):
        _setup(fixture, manifest)

    monkeypatch.setenv('POLARIS_COMPILER', 'intel')
    monkeypatch.setenv('POLARIS_BRANCH', '/some/other/polaris')
    with pytest.raises(pr_test_setup.SetupError, match='belongs to'):
        _setup(fixture, manifest)


def test_setup_refuses_a_row_that_ran(tester):
    fixture, manifest, _ = tester
    state = _setup(fixture, manifest)
    Path(state.pr_work_dir, 'omega_pr_results.json').write_text('{}')

    with pytest.raises(pr_test_setup.SetupError, match='already run'):
        _setup(fixture, manifest)


def _fake_device(repo, path):
    """A device number that puts the clone on a filesystem of its own"""
    if os.path.realpath(path).startswith(os.path.realpath(repo)):
        return 1
    return 2


def _setup(fixture, manifest, **kwargs):
    return omega_pr_setup.run_setup(
        config=fixture.config,
        fork=fixture.fork,
        branch=manifest.branch,
        polaris_dir=fixture.polaris_dir,
        **kwargs,
    )


def _add_jigsaw_submodule(polaris_dir, tmp_path):
    """Pin a stand-in for JIGSAW-Python in the Polaris fixture"""
    upstream = tmp_path / 'jigsaw-python-upstream'
    upstream.mkdir()
    git(upstream, 'init', '-q')
    commit(upstream, 'e.txt', 'e\n', 'Add e')
    git(polaris_dir, 'submodule', 'add', '-q', str(upstream), 'jigsaw-python')
    git(polaris_dir, 'commit', '-q', '-m', 'Add jigsaw-python')
    return upstream


def _write_load_script(path, polaris_dir, compiler='intel'):
    """The exports of a load script for a checkout"""
    path.write_text(
        f'export POLARIS_MACHINE="chrysalis"\n'
        f'export POLARIS_BRANCH="{polaris_dir}"\n'
        f'export POLARIS_COMPILER="{compiler}"\n'
        f'export POLARIS_MPI="openmpi"\n'
    )
    return os.path.abspath(path)
