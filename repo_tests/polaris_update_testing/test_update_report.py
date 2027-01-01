import dataclasses
import json
from pathlib import Path

import polaris_update_report
import polaris_update_setup
import polaris_update_status
import pr_test_github
import pr_test_report
import pr_test_setup
import pytest
from polaris_update_manifest import MARKER_PREFIX, OmegaMerge
from update_fixtures import (
    ALBANY_VIEW,
    FANSSIE_PIN,
    MALI_PIN,
    load_env,
    make_tester,
    write_load_script,
)

SUITE_MD = {
    'mpaso_pr': '### Polaris `mpaso_pr` suite\n- Result: All tests passed\n',
    'omega_pr': '### Polaris `omega_pr` suite\n- Result: All tests passed\n',
    'mali_pr': '### Polaris `mali_pr` suite\n- Result: All tests passed\n',
    'fanssie_pr': (
        '### Polaris `fanssie_pr` suite\n- Result: All tests passed\n'
    ),
}

CTEST_MD = '### CTest unit tests:\n- Result: All tests passed\n'
OMEGA = 'https://github.com/E3SM-Project/Omega/commit/'


@pytest.fixture
def finished(tmp_path, monkeypatch):
    """chrysalis/gnu's two rows, set up against main and finished"""
    fixture, manifest, _ = make_tester(tmp_path, monkeypatch)
    load_script = write_load_script(
        tmp_path / 'load_main.sh', fixture.baseline_dir
    )
    states = polaris_update_setup.run_setup(
        config=fixture.config,
        fork=fixture.fork,
        branch=manifest.branch,
        baseline_load_script=load_script,
        polaris_dir=fixture.polaris_dir,
    )
    for state, _ in states:
        _finish(state)
    return fixture, manifest


def test_report(finished):
    fixture, manifest = finished

    text, path = _report(fixture, manifest, not_run='the intel queue is down')

    assert text.startswith(
        '## Testing on chrysalis with the shared Spack environments\n'
    )
    assert (
        f'Tested E3SM-Project/polaris#835 ({fixture.pr_head}), '
        f'Polaris 1.2.0-alpha.1 with mache '
    ) in text
    assert '`/shared/spack/dev_polaris_1.2.0`' in text
    assert (f'The baseline is {fixture.main}, Polaris 1.1.0-alpha.7') in text
    assert (
        '| chrysalis, gnu, openmpi (MPAS-Ocean) | `mpaso_pr`: 3 of 3 passed '
        '|  |  |'
    ) in text
    assert (
        '| chrysalis, intel, openmpi (Omega) | not run: the intel queue is '
        'down |  |  |'
    ) in text
    assert (
        '| chrysalis, gnu, openmpi (Omega) | `omega_pr`: 3 of 3 passed | 50 '
        'of 50 passed | not compared |'
    ) in text
    assert (
        '### Differences from the baseline\n\nEvery task compared is '
        'bit-for-bit with the baseline (3 tasks, on 2 rows).'
    ) in text
    assert (
        '1 row was not compared:\n\n- chrysalis, intel, openmpi (Omega), '
        'because it was not run: the intel queue is down.'
    ) in text
    block = text.split('<summary>chrysalis, gnu, openmpi (Omega)</summary>')
    assert SUITE_MD['omega_pr'].strip() in block[1]
    assert CTEST_MD.strip() in block[1]

    marker = pr_test_report.parse_marker(text, MARKER_PREFIX)
    assert marker is not None
    assert marker['spack'] == 'shared'
    assert [(row['row'], row['status']) for row in marker['rows']] == [
        ('chrysalis/gnu/mpas-ocean', 'complete'),
        ('chrysalis/intel/omega', 'not-run'),
        ('chrysalis/gnu/omega', 'complete'),
    ]
    run_dir = Path(fixture.config.work_base) / manifest.run_name
    assert Path(path) == run_dir / 'shared' / 'report_chrysalis.md'


def test_describe_omega_merge(finished):
    _, manifest = finished
    merge = OmegaMerge('m' * 40, {600: 'f' * 40}, 'e3sm-fork', 'branch')

    text = polaris_update_report.describe(
        dataclasses.replace(manifest, omega_merge=merge), 'shared', []
    )

    omega = manifest.test.omega_commit
    assert (
        f'Omega [`{omega[:7]}`]({OMEGA}{omega}) with '
        f'E3SM-Project/Omega#600 merged in ([`mmmmmmm`]({OMEGA}{"m" * 40}))'
    ) in text


def test_describe_omega_merge_with_e3sm_prs(finished):
    _, manifest = finished
    merge = OmegaMerge(
        'm' * 40, {600: 'f' * 40}, 'e3sm-fork', 'branch', {9000: 'e' * 40}
    )

    text = polaris_update_report.describe(
        dataclasses.replace(manifest, omega_merge=merge), 'shared', []
    )

    assert (
        'with E3SM-Project/Omega#600, E3SM-Project/E3SM#9000 merged in'
    ) in text


def test_describe_mache_branch(finished):
    _, manifest = finished
    state = pr_test_setup.SetupState(
        fork='fork',
        branch='branch',
        row='chrysalis/gnu/openmpi',
        polaris_hash='p' * 40,
        baseline_work_dir=None,
        baseline_reused=False,
        baseline_job=None,
        baseline_build_log=None,
        pr_build_dir='build',
        pr_work_dir='work',
        ctest_dir=None,
        environment={'mache_version': '5.3.0', 'mache_source': 'branch'},
    )

    text = polaris_update_report.describe(manifest, 'shared', [state])

    assert 'Polaris 1.2.0-alpha.1 with mache 5.3.0 from a branch, ' in text


def test_report_not_bit_for_bit(finished):
    fixture, manifest = finished
    run_dir = Path(fixture.config.work_base) / manifest.run_name / 'shared'
    results = (
        run_dir / 'chrysalis_gnu_omega' / 'omega_pr' / 'omega_pr_results.json'
    )
    contents = json.loads(results.read_text())
    contents['tasks'][0].update(
        {
            'status': 'fail',
            'baseline': 'fail',
            'baseline_diffs': {
                'normalVelocity': {'l1': 1e-12, 'l2': 1e-13, 'linf': 1e-14},
                'temperature': {'l1': 0.0, 'l2': 0.0, 'linf': 0.0},
                'layerThickness': {'l1': 'NaN', 'l2': 'NaN', 'linf': 'NaN'},
            },
        }
    )
    contents['tasks'][1].update({'status': 'fail', 'execution': 'fail'})
    results.write_text(json.dumps(contents))

    text, _ = _report(fixture, manifest, not_run='down')

    assert (
        '**1 task differs from the baseline:**\n\n- `ocean/task0`: on '
        'chrysalis, gnu, openmpi (Omega)\n'
    ) in text
    assert (
        '1 task did not run, so it has nothing to compare:\n\n'
        '- `ocean/task1`: on chrysalis, gnu, openmpi (Omega)\n'
    ) in text
    # the variables that differ are left to the row's collapsed block
    section = text.split('### Differences from the baseline')[1]
    section = section.split('| Row |')[0]
    assert 'normalVelocity' not in section
    marker = pr_test_report.parse_marker(text, MARKER_PREFIX)
    assert marker is not None
    omega = [
        row for row in marker['rows'] if row['row'] == 'chrysalis/gnu/omega'
    ]
    assert (omega[0]['non_bfb'], omega[0]['did_not_run']) == (1, 1)


def test_report_needs_every_row(finished):
    fixture, manifest = finished
    with pytest.raises(
        pr_test_report.ReportError, match='chrysalis/intel/omega'
    ):
        _report(fixture, manifest)


def test_report_kind_of_environment(finished, monkeypatch):
    fixture, manifest = finished
    load_env(monkeypatch, fixture, 'chrysalis', 'gnu', 'openmpi', view='')

    with pytest.raises(pr_test_report.ReportError, match='--spack'):
        _report(fixture, manifest, not_run='down')

    # off the machines, with nothing loaded, a machine that was not run
    text, _ = _report(
        fixture,
        manifest,
        machine='pm-cpu',
        spack='test',
        not_run='Perlmutter is down',
    )
    assert text.startswith(
        '## Testing on pm-cpu and pm-gpu with the test Spack environments\n'
    )


def test_status(finished, monkeypatch):
    fixture, manifest = finished
    text, _ = _report(fixture, manifest, not_run='down')
    _mock_comments(monkeypatch, fixture, [text])

    lines = polaris_update_status.run_status(835, manifest).splitlines()

    rows = {line.split()[0]: line for line in lines[1:] if line.strip()}
    assert 'pass' in rows['chrysalis/gnu/mpas-ocean/shared']
    assert 'not run' in rows['chrysalis/intel/omega/shared']
    assert rows['pm-gpu/gnugpu/omega/shared'].split()[1] == '-'
    # only the kind of environment that has been reported on is listed
    assert not any(name.endswith('/test') for name in rows)


def test_report_mali_row(tmp_path, monkeypatch):
    fixture, manifest, _ = make_tester(
        tmp_path,
        monkeypatch,
        mali=True,
        row_names=['chrysalis/gnu/omega', 'chrysalis/gnu/mali'],
    )
    # the Omega row with the load script without Albany, and the MALI row
    # with the one with Albany
    _set_up(fixture, manifest, tmp_path / 'load_main.sh')
    load_env(monkeypatch, fixture, 'chrysalis', 'gnu', 'openmpi', albany=True)
    _set_up(
        fixture, manifest, tmp_path / 'load_main_albany.sh', view=ALBANY_VIEW
    )

    text, _ = _report(fixture, manifest)

    assert (
        '| chrysalis, gnu, openmpi (MALI) | `mali_pr`: 3 of 3 passed |  |  |'
    ) in text
    assert (
        f'MALI-Dev [`ddddddd`](https://github.com/MALI-Dev/E3SM/commit/'
        f'{MALI_PIN})'
    ) in text
    marker = pr_test_report.parse_marker(text, MARKER_PREFIX)
    assert marker is not None
    assert [row['row'] for row in marker['rows']] == [
        'chrysalis/gnu/omega',
        'chrysalis/gnu/mali',
    ]
    _mock_comments(monkeypatch, fixture, [text])
    lines = polaris_update_status.run_status(835, manifest).splitlines()
    rows = {line.split()[0]: line for line in lines[1:] if line.strip()}
    assert 'pass' in rows['chrysalis/gnu/mali/shared']


def test_report_fanssie_row(tmp_path, monkeypatch):
    fixture, manifest, _ = make_tester(
        tmp_path,
        monkeypatch,
        fanssie=True,
        row_names=['chrysalis/gnu/fanssie'],
    )
    load_env(monkeypatch, fixture, 'chrysalis', 'gnu', 'openmpi', albany=True)
    _set_up(
        fixture, manifest, tmp_path / 'load_main_albany.sh', view=ALBANY_VIEW
    )

    text, _ = _report(fixture, manifest)

    assert (
        '| chrysalis, gnu, openmpi (FAnSSIE) | `fanssie_pr`: 3 of 3 passed '
        '|  |  |'
    ) in text
    fanssie = (
        f'FAnSSIE [`fffffff`](https://github.com/E3SM-Ocean-Discussion/E3SM/'
        f'commit/{FANSSIE_PIN})'
    )
    # for the PR and for the baseline, but no MALI-Dev, which no row builds
    assert text.count(fanssie) == 2
    assert 'MALI-Dev' not in text
    marker = pr_test_report.parse_marker(text, MARKER_PREFIX)
    assert marker is not None
    assert [row['row'] for row in marker['rows']] == ['chrysalis/gnu/fanssie']


def _mock_comments(monkeypatch, fixture, comments):
    """Stand-ins for the PR's comments and head, off the machines"""
    monkeypatch.setattr(
        pr_test_github, 'get_comment_bodies', lambda repo, number: comments
    )
    monkeypatch.setattr(
        pr_test_github,
        'get_pull_request',
        lambda repo, number: {'headRefOid': fixture.pr_head},
    )
    monkeypatch.setattr(
        polaris_update_status.status, 'discover_machine', lambda quiet: None
    )


def _set_up(fixture, manifest, load_script, **kwargs):
    """Set up the loaded load script's rows against main, and finish them"""
    baseline_load_script = write_load_script(
        load_script, fixture.baseline_dir, **kwargs
    )
    states = polaris_update_setup.run_setup(
        config=fixture.config,
        fork=fixture.fork,
        branch=manifest.branch,
        baseline_load_script=baseline_load_script,
        polaris_dir=fixture.polaris_dir,
    )
    for state, _ in states:
        _finish(state)


def _report(fixture, manifest, **kwargs):
    return polaris_update_report.run_report(
        config=fixture.config,
        fork=fixture.fork,
        branch=manifest.branch,
        polaris_dir=fixture.polaris_dir,
        **kwargs,
    )


def _finish(state):
    """What the PR suite and CTest jobs leave behind"""
    work_dir = Path(state.pr_work_dir)
    (work_dir / f'{state.suite}_output_for_pr.md').write_text(
        SUITE_MD[state.suite]
    )
    tasks = [
        {
            'path': f'ocean/task{index}',
            'status': 'pass',
            'execution': 'pass',
            'baseline': 'pass',
        }
        for index in range(3)
    ]
    (work_dir / f'{state.suite}_results.json').write_text(
        json.dumps(
            {
                'complete': True,
                'summary': {'total': 3, 'passed': 3, 'failed': 0},
                'tasks': tasks,
            }
        )
    )
    if state.ctest_dir is not None:
        build_dir = Path(state.pr_build_dir)
        (build_dir / 'ctest_output_for_pr.md').write_text(CTEST_MD)
        (build_dir / 'ctests.log').write_text(
            '100% tests passed, 0 tests failed out of 50\n'
        )
