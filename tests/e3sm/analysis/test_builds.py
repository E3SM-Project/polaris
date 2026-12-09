import os
import subprocess

import pytest

from polaris.e3sm.analysis.builds import (
    describe_namelist_value,
    job_build_commits,
    job_namelist_value,
    read_case_status,
)

PCD = """physical_constants_dictionary:
  version_number: 0.4.0
  set:
    - earth_seawater:
        entries:
          - name: seawater_density_reference
            value: 1026.0
          - name: ice_shelf_seawater_density_reference
            value: 1028.0
"""

CASE_STATUS = """2026-12-07 11:15:00: case.build starting
2026-12-07 11:21:41: case.build success
2026-12-07 11:22:21: case.run starting 1001
{exeroot_change}
2026-12-08 16:44:34: case.build starting
2026-12-08 16:45:00: case.build error
2026-12-08 16:46:00: case.build starting
2026-12-08 16:50:53: case.build success
2026-12-08 16:53:51: case.run starting 1002
"""

EXEROOT_CHANGE = (
    '2026-12-08 16:44:30: xmlchange success <command> ./xmlchange '
    'EXEROOT={exeroot},RUNDIR=/elsewhere  </command>'
)

NAMELIST = """&ocean_constants
    config_density0 = {value}
/
"""


class _Case:
    """A case with only what the builds need"""

    def __init__(self, case_dir, values):
        self.case_dir = case_dir
        self.values = values

    def get_value(self, name):
        return self.values[name]


def _git(srcroot, *args):
    return subprocess.run(
        ['git', '-C', srcroot, *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _setup(tmp_path, pcd=PCD):
    """A source with the PCD, a case whose second build changed the build
    directory, and the GIT_LOG of each build"""
    srcroot = str(tmp_path / 'src')
    os.makedirs(os.path.join(srcroot, 'share'))
    with open(os.path.join(srcroot, 'share', 'pcd.yaml'), 'w') as out:
        out.write(pcd)
    _git(srcroot, 'init', '-q')
    _git(srcroot, 'add', 'share/pcd.yaml')
    _git(
        srcroot,
        '-c',
        'user.name=test',
        '-c',
        'user.email=test@example.com',
        'commit',
        '-q',
        '-m',
        'PCD',
    )
    commit = _git(srcroot, 'rev-parse', 'HEAD')
    first_bld = str(tmp_path / 'output' / 'case' / 'bld')
    second_bld = str(tmp_path / 'bld_second')
    for directory, stamp in [
        (first_bld, '261207-111500'),
        (second_bld, '261208-164600'),
    ]:
        os.makedirs(directory)
        with open(os.path.join(directory, f'GIT_LOG.{stamp}'), 'w') as out:
            out.write(f'{commit} A commit\n')
    case_dir = str(tmp_path / 'case')
    os.makedirs(case_dir)
    with open(os.path.join(case_dir, 'CaseStatus'), 'w') as out:
        out.write(
            CASE_STATUS.format(
                exeroot_change=EXEROOT_CHANGE.format(exeroot=second_bld)
            )
        )
    case = _Case(
        case_dir,
        dict(
            SRCROOT=srcroot,
            EXEROOT=second_bld,
            CIME_OUTPUT_ROOT=str(tmp_path / 'output'),
            CASE='case',
        ),
    )
    return case, commit


def _namelist(tmp_path, name, value=None):
    filename = str(tmp_path / name)
    with open(filename, 'w') as out:
        if value is None:
            out.write('&ocean_constants\n/\n')
        else:
            out.write(NAMELIST.format(value=value))
    return filename


def test_case_status_gives_the_successful_builds_and_job_starts(tmp_path):
    case, _ = _setup(tmp_path)

    builds, job_starts = read_case_status(case.case_dir)

    assert len(builds) == 2
    assert builds[0].exeroot is None
    assert builds[1].exeroot == str(tmp_path / 'bld_second')
    # the build after the failed one started at 16:46
    assert builds[1].started.strftime('%H:%M') == '16:46'
    assert sorted(job_starts) == ['1001', '1002']


def test_each_job_has_the_commit_of_the_build_before_it(tmp_path):
    case, commit = _setup(tmp_path)

    commits = job_build_commits(case, ['1001', '1002'])

    assert commits == {'1001': commit, '1002': commit}


def test_a_saved_namelist_s_option_is_the_job_s_value(tmp_path):
    case, _ = _setup(tmp_path)
    saved = {'1002': _namelist(tmp_path, 'mpaso_in.1002', '1025.0d0')}

    found = job_namelist_value(
        'config_density0',
        'seawater_density_reference',
        case,
        ['1002'],
        saved,
        _namelist(tmp_path, 'mpaso_in'),
    )

    assert found.value == pytest.approx(1025.0)


def test_without_the_option_the_constant_at_the_build_s_commit(tmp_path):
    case, _ = _setup(tmp_path)
    saved = {'1002': _namelist(tmp_path, 'mpaso_in.1002')}

    found = job_namelist_value(
        'config_land_ice_rho_ocean',
        'ice_shelf_seawater_density_reference',
        case,
        ['1002'],
        saved,
        _namelist(tmp_path, 'mpaso_in'),
    )

    assert found.value == pytest.approx(1028.0)


def test_a_job_without_a_saved_namelist_uses_the_case_s(tmp_path):
    case, _ = _setup(tmp_path)

    found = job_namelist_value(
        'config_density0',
        'seawater_density_reference',
        case,
        ['1001'],
        {},
        _namelist(tmp_path, 'mpaso_in', '1026.0'),
    )

    assert found.value == pytest.approx(1026.0)


def test_a_missing_constant_is_an_error(tmp_path):
    pcd = PCD.replace('ice_shelf_seawater_density_reference', 'other')
    case, commit = _setup(tmp_path, pcd)
    saved = {'1002': _namelist(tmp_path, 'mpaso_in.1002')}

    with pytest.raises(ValueError, match='has no constant'):
        job_namelist_value(
            'config_land_ice_rho_ocean',
            'ice_shelf_seawater_density_reference',
            case,
            ['1002'],
            saved,
            _namelist(tmp_path, 'mpaso_in'),
        )


def test_a_commit_not_in_the_source_is_an_error(tmp_path):
    case, commit = _setup(tmp_path)
    git_log = tmp_path / 'bld_second' / 'GIT_LOG.261208-164600'
    git_log.write_text(f'{"0" * 40} Elsewhere\n')
    saved = {'1002': _namelist(tmp_path, 'mpaso_in.1002')}

    with pytest.raises(ValueError, match='Could not read share/pcd.yaml'):
        job_namelist_value(
            'config_density0',
            'seawater_density_reference',
            case,
            ['1002'],
            saved,
            _namelist(tmp_path, 'mpaso_in'),
        )


def test_a_job_without_any_namelist_value_is_an_error(tmp_path):
    case, _ = _setup(tmp_path)

    with pytest.raises(ValueError, match='has no saved namelist'):
        job_namelist_value(
            'config_density0',
            'seawater_density_reference',
            case,
            ['1001'],
            {},
            _namelist(tmp_path, 'mpaso_in'),
        )


def test_jobs_that_disagree_are_an_error(tmp_path):
    case, _ = _setup(tmp_path)
    saved = {'1002': _namelist(tmp_path, 'mpaso_in.1002', '1027.0')}

    with pytest.raises(ValueError, match='different config_density0'):
        job_namelist_value(
            'config_density0',
            'seawater_density_reference',
            case,
            ['1001', '1002'],
            saved,
            _namelist(tmp_path, 'mpaso_in', '1026.0'),
        )


def test_a_build_without_its_git_log_is_an_error(tmp_path):
    case, _ = _setup(tmp_path)
    os.remove(tmp_path / 'bld_second' / 'GIT_LOG.261208-164600')

    with pytest.raises(ValueError, match='GIT_LOG.261208-164600'):
        job_build_commits(case, ['1002'])


def test_a_standalone_run_without_the_option_is_an_error(tmp_path):
    from polaris.tasks.e3sm.analysis.misomip.diagnostics import (
        _standalone_option,
    )

    class _Run:
        work_dir = str(tmp_path)

        def namelist_option(self, option):
            raise KeyError(option)

    with pytest.raises(ValueError, match="aren't supported yet"):
        _standalone_option(_Run(), 'config_density0')


def test_one_source_is_logged_with_the_job_count(tmp_path):
    case, commit = _setup(tmp_path)
    saved = {'1002': _namelist(tmp_path, 'mpaso_in.1002')}

    found = job_namelist_value(
        'config_density0',
        'seawater_density_reference',
        case,
        ['1002'],
        saved,
        _namelist(tmp_path, 'mpaso_in'),
    )

    assert describe_namelist_value('config_density0', found) == (
        f'config_density0 = 1026, from seawater_density_reference in '
        f'share/pcd.yaml at {commit} in {tmp_path / "src"} (1 job).'
    )


def test_several_sources_are_logged_with_their_jobs(tmp_path):
    case, commit = _setup(tmp_path)
    saved = {'1002': _namelist(tmp_path, 'mpaso_in.1002')}
    case_namelist = _namelist(tmp_path, 'mpaso_in', '1026.0')

    found = job_namelist_value(
        'config_density0',
        'seawater_density_reference',
        case,
        ['1001', '1002'],
        saved,
        case_namelist,
    )

    assert found.sources == {
        f"the case's namelist {case_namelist}": ['1001'],
        f'seawater_density_reference in share/pcd.yaml at {commit} in '
        f'{tmp_path / "src"}': ['1002'],
    }
    line = describe_namelist_value('config_density0', found)
    assert line.startswith("config_density0 = 1026: from the case's")
    assert '(jobs 1001); from seawater_density_reference' in line
    assert line.endswith('(jobs 1002).')
