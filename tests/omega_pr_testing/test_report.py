import dataclasses
import json
from pathlib import Path

import omega_pr_coupled
import omega_pr_report
import omega_pr_setup
import pr_test_github
import pr_test_report
import pytest
from omega_pr_fixtures import (
    CIME_ENV,
    finish_coupled_tests,
    make_tester,
    mock_github,
)
from omega_pr_manifest import MARKER_PREFIX, UPSTREAM

SUITE_MD = """### Polaris `omega_pr` suite
- Baseline workdir: `/baseline`
- PR build: `/pr/build`
- Polaris: `aaaa` (`1.0.0-801-gaaaa`)
- Result: All tests passed
"""

CTEST_MD = """### CTest unit tests:
- Machine: `chrysalis`
- Compiler: `intel`
- Result: All tests passed
"""

URL = 'https://github.com/E3SM-Project/Omega/pull/5#comment'
POLARIS = 'https://github.com/E3SM-Project/polaris/commit/'


@pytest.fixture
def tester(tmp_path, monkeypatch):
    return make_tester(tmp_path, monkeypatch)


@pytest.fixture
def finished(tester):
    """A row that setup prepared and whose jobs have finished"""
    fixture, manifest, _ = tester
    state = _setup(fixture, manifest)
    _finish(state)
    return fixture, manifest, state


def test_report(finished):
    fixture, manifest, state = finished

    text, path = omega_pr_report.run_report(
        fixture.config, fixture.fork, manifest.branch, agent='Claude Code'
    )

    assert text.startswith(
        "*Posted by Claude Code on @tester's behalf*\n\n"
        '## Testing on chrysalis\n'
    )
    assert (
        f'Tested the merge of E3SM-Project/Omega#5 '
        f'({manifest.pr_head}) into `develop` '
        f'({manifest.base_head}) as {manifest.test_commit}, '
        f"against Polaris' Omega submodule "
        f'({manifest.baseline_commit}).'
    ) in text
    assert (
        '| chrysalis, intel, openmpi | 50 of 50 passed | 3 of 3 passed | '
        '2 of 2 passed | 0 |'
    ) in text
    # both files are pasted as they are, in the row's collapsed block
    block = text.split('<summary>chrysalis, intel, openmpi</summary>')[1]
    assert SUITE_MD.strip() in block
    assert CTEST_MD.strip() in block
    assert 'No new warnings (0 in the PR build, 0 in the baseline build)' in (
        block
    )
    # nothing failed, so there is no section naming failures
    assert 'Failures and differences' not in text
    marker = pr_test_report.parse_marker(text, MARKER_PREFIX)
    assert marker is not None
    assert marker['schema'] == 2
    assert marker['pr_head'] == manifest.pr_head
    assert marker['rows'] == [
        {
            'row': 'chrysalis/intel',
            'status': 'complete',
            'result': 'pass',
            'new_warnings': 0,
        }
    ]
    run_dir = Path(fixture.config.work_base) / manifest.run_name
    assert Path(path) == run_dir / 'report_chrysalis.md'


def test_report_shares_login_nodes(tester, monkeypatch):
    fixture, manifest, _ = tester
    for machine, compiler in [('pm-cpu', 'gnu'), ('pm-gpu', 'gnugpu')]:
        _set_env(monkeypatch, machine, compiler, 'mpich')
        _finish(_setup(fixture, manifest))

    text, path = omega_pr_report.run_report(
        fixture.config, fixture.fork, manifest.branch
    )

    assert text.startswith('## Testing on pm-cpu and pm-gpu\n')
    assert '| pm-cpu, gnu, mpich | 50 of 50 passed |' in text
    assert '| pm-gpu, gnugpu, mpich | 50 of 50 passed |' in text
    assert text.count(SUITE_MD.strip()) == 2
    marker = pr_test_report.parse_marker(text, MARKER_PREFIX)
    assert marker is not None
    assert [row['row'] for row in marker['rows']] == [
        'pm-cpu/gnu',
        'pm-gpu/gnugpu',
    ]
    assert Path(path).name == 'report_pm-cpu_pm-gpu.md'


def test_report_without_baseline(tester):
    fixture, manifest, _ = tester
    _finish(_setup(fixture, manifest, no_baseline='develop cannot run'))

    text, _ = omega_pr_report.run_report(
        fixture.config, fixture.fork, manifest.branch
    )

    assert (
        '| chrysalis, intel, openmpi | 50 of 50 passed | 3 of 3 passed, '
        'without a baseline | 2 of 2 passed | not compared |'
    ) in text
    assert (
        'Not compared: this row ran without a baseline, because develop '
        'cannot run.'
    ) in text
    marker = pr_test_report.parse_marker(text, MARKER_PREFIX)
    assert marker is not None
    assert marker['rows'][0]['no_baseline'] == 'develop cannot run'


def test_report_baseline_polaris(finished):
    _, manifest, _ = finished
    assert 'The baseline ran' not in omega_pr_report.describe_commits(manifest)

    other = dataclasses.replace(manifest, baseline_polaris_commit='b' * 40)
    assert (
        f'The baseline ran with Polaris [`bbbbbbb`]({POLARIS}{"b" * 40}), '
        f'without the changes in Polaris '
        f'[`{manifest.polaris_commit[:7]}`]'
        f'({POLARIS}{manifest.polaris_commit}) that the PR needs.'
    ) in omega_pr_report.describe_commits(other)


def test_report_failures(finished):
    fixture, manifest, state = finished
    results = Path(state.pr_work_dir, 'omega_pr_results.json')
    contents = json.loads(results.read_text())
    contents['summary'].update({'passed': 2, 'failed': 1})
    contents['tasks'][0]['baseline'] = 'fail'
    contents['tasks'][0]['baseline_diffs'] = {
        'temperature': {'l1': 1e-3, 'l2': 1e-3, 'linf': 1e-3}
    }
    results.write_text(json.dumps(contents))
    Path(state.pr_build_dir, 'ctests.log').write_text(
        '98% tests passed, 1 tests failed out of 50\n'
        '\n'
        'The following tests FAILED:\n'
        '\t  7 - EOS_TEST (Failed)\n'
    )

    text, _ = omega_pr_report.run_report(
        fixture.config, fixture.fork, manifest.branch
    )

    assert (
        '| chrysalis, intel, openmpi | 49 of 50 passed | 2 of 3 passed, 1 '
        'with baseline differences | 2 of 2 passed | 0 |'
    ) in text
    # the failures are named above the row's collapsed block
    visible = text.split('<details>')[0]
    assert (
        '**1 task differs from the baseline:**\n\n- `ocean/task0`: on '
        'chrysalis, intel, openmpi'
    ) in visible
    assert '**1 CTest failed:**\n\n- `EOS_TEST`: on chrysalis' in visible
    assert visible.index('| chrysalis, intel') < visible.index(
        '### Failures and differences'
    )
    marker = pr_test_report.parse_marker(text, MARKER_PREFIX)
    assert marker is not None and marker['rows'][0]['result'] == 'fail'


def test_report_coupled_tests(finished):
    fixture, manifest, state = finished

    text, _ = omega_pr_report.run_report(
        fixture.config, fixture.fork, manifest.branch
    )

    # each TestStatus is pasted as it is
    block = text.split('<summary>chrysalis, intel, openmpi</summary>')[1]
    coupled_dir = Path(state.coupled_cases[0]).parent
    assert (
        f'### Coupled CIME tests\n\n- Cases: `{coupled_dir}`\n'
        f'- CIME environment: `{CIME_ENV}`\n- Result: All tests passed\n'
    ) in block
    for case_dir in state.coupled_cases:
        status = Path(case_dir, 'TestStatus').read_text().strip()
        assert f'`{Path(case_dir).name}`\n\n```\n{status}\n```' in block


def test_report_coupled_failure(tester):
    fixture, manifest, _ = tester
    tests = ['ERS_D.T62_oQU240.COMEGA-IAF', 'PEM_D.T62_oQU240.FAIL']
    state = _setup(fixture, manifest, submit=True, coupled_tests=tests)
    _finish(state)

    text, _ = omega_pr_report.run_report(
        fixture.config, fixture.fork, manifest.branch
    )

    assert '| 1 of 2 failed: PEM_D (MODEL_BUILD) |' in text
    assert '- Result: 1 of 2 failed: PEM_D (MODEL_BUILD)\n' in text
    marker = pr_test_report.parse_marker(text, MARKER_PREFIX)
    assert marker is not None and marker['rows'][0]['result'] == 'fail'


def test_report_coupled_job_ended_early(tester):
    fixture, manifest, _ = tester
    state = _setup(fixture, manifest, submit=True)
    _finish(state)
    # the job ended, out of time, say, before the test finished
    finish_coupled_tests(state, status='PEND')

    text, _ = omega_pr_report.run_report(
        fixture.config, fixture.fork, manifest.branch
    )

    assert '| 2 of 2 failed: ERS_D (RUN), PEM_D (RUN) |' in text


def test_report_coupled_job_submitted_by_hand(tester, monkeypatch):
    fixture, manifest, _ = tester
    # setup without --submit, then the tester runs case.submit by hand
    state = _setup(fixture, manifest)
    _finish(state, coupled=False)
    for index, case_dir in enumerate(state.coupled_cases):
        name = Path(case_dir).name
        Path(case_dir, 'CaseStatus').write_text(
            f'2026-11-11 11:07:19: case.submit starting case.test:{index}\n'
            f'---------------------------------------------------\n'
            f'2026-11-11 11:07:19: case.submit success case.test:{index}\n'
        )
        status = Path(case_dir, 'TestStatus')
        status.write_text(f'{status.read_text()}PASS {name} SUBMIT\n')
    checked = []

    def is_job_active(job_id, system):
        checked.append(job_id)
        return job_id == '0'

    monkeypatch.setattr(omega_pr_coupled, 'is_job_active', is_job_active)

    # the jobs are found from what case.submit logged
    with pytest.raises(
        pr_test_report.ReportError,
        match=r'ERS_D\.T62_oQU240\.COMEGA-IAF.* has not finished \(job 0\)',
    ):
        omega_pr_report.run_report(
            fixture.config, fixture.fork, manifest.branch
        )

    # and once they end, one before it started the test, it is a failure
    monkeypatch.setattr(
        omega_pr_coupled, 'is_job_active', lambda job_id, system: False
    )
    name = Path(state.coupled_cases[0]).name
    status = Path(state.coupled_cases[0], 'TestStatus')
    status.write_text(f'{status.read_text()}PASS {name} RUN time=30\n')

    text, _ = omega_pr_report.run_report(
        fixture.config, fixture.fork, manifest.branch
    )

    assert checked == ['0']
    assert '| 1 of 2 failed: PEM_D (RUN) |' in text


def test_report_before_coupled_tests_finish(tester, monkeypatch):
    fixture, manifest, _ = tester
    state = _setup(fixture, manifest, submit=True)
    _finish(state, coupled=False)
    monkeypatch.setattr(
        omega_pr_coupled, 'is_job_active', lambda job_id, system: True
    )

    with pytest.raises(
        pr_test_report.ReportError,
        match=r'ERS_D\.T62_oQU240\.COMEGA-IAF.* has not finished \(job 1004\)',
    ):
        omega_pr_report.run_report(
            fixture.config, fixture.fork, manifest.branch
        )


def test_report_warns_when_the_pr_moved(finished, monkeypatch, capsys):
    fixture, manifest, _ = finished
    mock_github(monkeypatch, 'f' * 40)

    text, _ = omega_pr_report.run_report(
        fixture.config, fixture.fork, manifest.branch
    )

    assert (
        f'E3SM-Project/Omega#5 has moved to ffffffffff, but this test '
        f'branch tests {manifest.pr_head[:10]}.'
    ) in capsys.readouterr().err
    assert '## Testing on chrysalis' in text


def test_report_before_the_jobs_finish(finished):
    fixture, manifest, state = finished
    Path(state.pr_work_dir, 'omega_pr_output_for_pr.md').unlink()

    with pytest.raises(
        pr_test_report.ReportError, match='chrysalis/intel: .*not finished'
    ):
        omega_pr_report.run_report(
            fixture.config, fixture.fork, manifest.branch
        )


def test_report_not_run(finished):
    fixture, manifest, _ = finished

    text, path = omega_pr_report.run_report(
        fixture.config,
        fixture.fork,
        manifest.branch,
        machine='aurora',
        not_run='Aurora is down for maintenance',
    )

    assert text.startswith('## Testing on aurora\n')
    assert (
        '| aurora, intel, mpich | not run: Aurora is down for maintenance '
        '|  |  |  |'
    ) in text
    assert '<details>' not in text
    marker = pr_test_report.parse_marker(text, MARKER_PREFIX)
    assert marker is not None
    assert [(row['row'], row['status']) for row in marker['rows']] == [
        ('aurora/intel', 'not-run'),
        ('aurora/intelgpu', 'not-run'),
    ]
    assert Path(path).name == 'report_aurora.md'


def test_report_some_rows_not_run(tester, monkeypatch):
    fixture, manifest, _ = tester
    _set_env(monkeypatch, 'pm-cpu', 'gnu', 'mpich')
    _finish(_setup(fixture, manifest))

    with pytest.raises(pr_test_report.ReportError, match='pm-gpu/gnugpu'):
        omega_pr_report.run_report(
            fixture.config, fixture.fork, manifest.branch
        )

    text, _ = omega_pr_report.run_report(
        fixture.config,
        fixture.fork,
        manifest.branch,
        not_run='the GPU queue is down',
    )

    marker = pr_test_report.parse_marker(text, MARKER_PREFIX)
    assert marker is not None
    assert [(row['row'], row['status']) for row in marker['rows']] == [
        ('pm-cpu/gnu', 'complete'),
        ('pm-gpu/gnugpu', 'not-run'),
    ]


def test_post_file(finished, tmp_path, monkeypatch):
    fixture, manifest, _ = finished
    _, path = omega_pr_report.run_report(
        fixture.config, fixture.fork, manifest.branch
    )
    posted = _mock_post(monkeypatch)

    result = pr_test_report.post_file(UPSTREAM, 5, path, MARKER_PREFIX)
    assert (result.url, result.updated) == (URL, False)
    assert posted == [(UPSTREAM, 5, path)]

    with pytest.raises(ValueError, match='for PR 5, not 6'):
        pr_test_report.post_file(UPSTREAM, 6, path, MARKER_PREFIX)
    other = tmp_path / 'other.md'
    other.write_text('## Testing: by hand\n')
    with pytest.raises(ValueError, match='no omega-pr-test marker'):
        pr_test_report.post_file(UPSTREAM, 5, str(other), MARKER_PREFIX)
    assert len(posted) == 1


def _setup(fixture, manifest, **kwargs):
    return omega_pr_setup.run_setup(
        config=fixture.config,
        fork=fixture.fork,
        branch=manifest.branch,
        polaris_dir=fixture.polaris_dir,
        **kwargs,
    )


def _set_env(monkeypatch, machine, compiler, mpi):
    """Load the Polaris environment of another row"""
    monkeypatch.setenv('POLARIS_MACHINE', machine)
    monkeypatch.setenv('POLARIS_COMPILER', compiler)
    monkeypatch.setenv('POLARIS_MPI', mpi)


def _mock_post(monkeypatch):
    posted = []

    def post_comment(repo, number, body_file):
        posted.append((repo, number, body_file))
        return URL

    monkeypatch.setattr(pr_test_github, 'post_comment', post_comment)
    # no earlier comment to update
    monkeypatch.setattr(pr_test_github, 'gh_usable', lambda: False)
    return posted


def _finish(state, coupled=True):
    """What the PR suite, CTest and coupled jobs leave behind"""
    work_dir = Path(state.pr_work_dir)
    (work_dir / 'omega_pr_output_for_pr.md').write_text(SUITE_MD)
    tasks = [
        {
            'path': f'ocean/task{index}',
            'status': 'pass',
            'execution': 'pass',
            'baseline': 'pass',
        }
        for index in range(3)
    ]
    (work_dir / 'omega_pr_results.json').write_text(
        json.dumps(
            {
                'complete': True,
                'summary': {
                    'total': 3,
                    'passed': 3,
                    'failed': 0,
                    'pending': 0,
                },
                'tasks': tasks,
            }
        )
    )
    build_dir = Path(state.pr_build_dir)
    (build_dir / 'ctest_output_for_pr.md').write_text(CTEST_MD)
    if coupled:
        finish_coupled_tests(state)
    (build_dir / 'ctests.log').write_text(
        '100% tests passed, 0 tests failed out of 50\n'
    )
