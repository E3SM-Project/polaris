"""
Check that the commands Polaris computes a climatology with are the ones
``ncclimo`` would run.

The climatology step builds ``ncclimo``'s ``ncra`` commands itself, so that
it can hand them out one at a time, and nothing else would notice if
``ncclimo`` changed how it computes a climatology.  ``ncclimo`` with a debug
level of 2 prints every command it would run without running any, so it is
asked for each set of seasons and its commands are compared with Polaris's.
``ncclimo`` is asked for the seasons Polaris computes, which include the
four the annual mean is computed from whenever it is asked for.

The two are allowed to differ only in what says which program made the
climatology: the ``climo_*`` global attributes, which ``ncclimo`` fills in
about itself and Polaris about itself, and the debug level ``ncclimo`` passes
on to every command when asked to print rather than run them.  Polaris also
leaves out any command whose file a later one writes again, which is the
annual mean from the months when the four seasons are computed too.
"""

import os
import shlex
import shutil
import subprocess

import pytest

from polaris.tasks.ocean.analysis.climatology_commands import (
    SEASON_MONTHS,
    climatology_commands,
    computed_seasons,
    interleave_ranks,
    launcher_rank,
    run_rank,
    write_plan,
)
from tests.ocean.analysis.test_climatology_ncclimo import (
    END_YEAR,
    START_YEAR,
    SUFFIX,
    _write_monthly_means,
)

pytestmark = pytest.mark.skipif(
    shutil.which('ncclimo') is None,
    reason='ncclimo is not on the path',
)

CASE = 'v4beacon-omega'

VARIABLES = [
    f'{variable}{SUFFIX}'
    for variable in ('Temperature', 'Salinity', 'SshCell', 'PseudoThickness')
]


@pytest.mark.parametrize(
    'seasons',
    [
        # the default, which also computes the annual mean from the seasons
        ['ANN', 'DJF', 'MAM', 'JJA', 'SON'],
        # the MOC's, and the annual mean on its own
        ['ANN'],
        # the four seasons without ANN asked for
        ['MAM', 'JJA', 'SON', 'DJF'],
        # every other season Polaris computes
        ['JFM', 'AMJ', 'JAS', 'OND'],
        # some seasons, but not enough for an annual mean from them
        ['DJF', 'JJA'],
        # every season Polaris computes, which ncclimo would refuse if one
        # were not a season it defines
        list(SEASON_MONTHS),
        [],
    ],
    ids=lambda seasons: ','.join(seasons) or 'months',
)
def test_the_commands_are_the_ones_ncclimo_runs(tmp_path, seasons):
    input_dir, output_dir, filenames = _monthly_means(tmp_path)
    expected = _ncclimo_commands(
        input_dir, output_dir, filenames, computed_seasons(seasons)
    )
    commands = climatology_commands(
        case=CASE,
        variables=VARIABLES,
        start_year=START_YEAR,
        end_year=END_YEAR,
        input_dir=input_dir,
        input_filenames=filenames,
        output_dir=output_dir,
        seasons=seasons,
        attributes=[('climo_script', 'polaris'), ('climo_version', 'test')],
    )
    polaris = [
        _comparable(command)
        for round_commands in commands.rounds
        for command in round_commands
    ]
    assert polaris == expected


def test_a_season_polaris_does_not_compute_is_refused(tmp_path):
    _, output_dir, filenames = _monthly_means(tmp_path)
    with pytest.raises(ValueError, match='does not compute the season'):
        climatology_commands(
            case=CASE,
            variables=VARIABLES,
            start_year=START_YEAR,
            end_year=END_YEAR,
            input_dir=output_dir,
            input_filenames=filenames,
            output_dir=output_dir,
            seasons=['NDJ'],
        )


def test_every_file_is_written_once(tmp_path):
    """With the four seasons, the annual mean is computed from them and not
    from the months first, as ncclimo would and then overwrite."""
    commands = _commands(tmp_path, ['ANN', 'DJF', 'MAM', 'JJA', 'SON'])
    written = [command[-1] for rounds in commands.rounds for command in rounds]
    assert len(written) == len(set(written)) == 12 + 5
    assert written == commands.filenames
    annual = commands.rounds[-1]
    assert len(annual) == 1
    assert '_ANN_' in annual[0][-1]
    assert annual[0][annual[0].index('-w') + 1] == '92,92,91,90'


def test_the_annual_mean_is_always_from_the_seasons(tmp_path):
    """The seasons the annual mean needs are computed for it, after the
    ones asked for, and no command averages all twelve months."""
    commands = _commands(tmp_path, ['ANN', 'JJA'])
    assert len(commands.rounds) == 3
    seasons = [command[-1].split('_')[-4] for command in commands.rounds[1]]
    assert seasons == ['JJA', 'MAM', 'SON', 'DJF']
    annual = commands.rounds[2]
    assert len(annual) == 1
    assert '_ANN_' in annual[0][-1]
    assert annual[0][annual[0].index('-w') + 1] == '92,92,91,90'


@pytest.mark.parametrize(
    'seasons, expected',
    [
        (['ANN'], ['ANN', 'MAM', 'JJA', 'SON', 'DJF']),
        (['djf', 'ann'], ['DJF', 'ANN', 'MAM', 'JJA', 'SON']),
        (['JFM', 'DJF'], ['JFM', 'DJF']),
    ],
)
def test_the_annual_mean_brings_its_seasons(seasons, expected):
    assert computed_seasons(seasons) == expected


def _commands(tmp_path, seasons):
    """The commands of a climatology of the synthetic monthly means"""
    input_dir, output_dir, filenames = _monthly_means(tmp_path)
    return climatology_commands(
        case=CASE,
        variables=VARIABLES,
        start_year=START_YEAR,
        end_year=END_YEAR,
        input_dir=input_dir,
        input_filenames=filenames,
        output_dir=output_dir,
        seasons=seasons,
    )


def _monthly_means(tmp_path):
    """Write the synthetic monthly means, and return where they are."""
    input_dir = tmp_path / 'input'
    output_dir = tmp_path / 'output'
    input_dir.mkdir()
    output_dir.mkdir()
    _write_monthly_means(str(input_dir))
    filenames = sorted(os.listdir(input_dir))
    return str(input_dir), str(output_dir), filenames


def _ncclimo_commands(input_dir, output_dir, filenames, seasons):
    """
    The ``ncra`` commands ``ncclimo`` would run, printed without running
    them, in the order it would run them
    """
    args = [
        'ncclimo',
        '--no_stdin',
        '-4',
        '--clm_md=mth',
        '-c',
        CASE,
        '-p',
        'bck',
        '-j',
        '12',
        '-d',
        '2',
        '-v',
        ','.join(VARIABLES),
        f'--seasons={",".join(seasons) or "none"}',
        '-s',
        f'{START_YEAR}',
        '-e',
        f'{END_YEAR}',
        '-i',
        input_dir,
        '-o',
        output_dir,
    ] + filenames
    env = dict(os.environ, TMPDIR=output_dir)
    output = subprocess.run(
        args, check=True, capture_output=True, text=True, env=env
    ).stdout
    commands = [
        _comparable(shlex.split(line))
        for line in output.splitlines()
        if line.startswith('ncra ')
    ]
    assert commands, f'ncclimo printed no ncra commands:\n{output}'
    return _without_overwritten(commands)


def _without_overwritten(commands):
    """The commands without any whose file a later command writes again"""
    return [
        command
        for index, command in enumerate(commands)
        if all(later[-1] != command[-1] for later in commands[index + 1 :])
    ]


def _comparable(command):
    """
    A command without what says which program made the climatology, and
    without the debug level ``ncclimo`` passes on when printing commands
    """
    kept = []
    skip = False
    for index, arg in enumerate(command):
        if skip:
            skip = False
            continue
        if arg.startswith('--dbg_lvl='):
            continue
        if (
            arg == '--gaa'
            and index + 1 < len(command)
            and command[index + 1].startswith('climo_')
        ):
            skip = True
            continue
        kept.append(arg)
    return kept


def test_each_rank_runs_every_nth_command(tmp_path):
    """Rank r of n runs commands r, r + n, ..., in turn."""
    plan = str(tmp_path / 'plan.json')
    marks = tmp_path / 'marks'
    marks.mkdir()
    commands = [['touch', str(marks / f'{index}')] for index in range(5)]
    write_plan(plan, [[], commands])
    run_rank(plan, 1, 1, 2)
    assert sorted(os.listdir(marks)) == ['1', '3']
    run_rank(plan, 0, 0, 2)
    assert sorted(os.listdir(marks)) == ['1', '3']


def test_a_plan_can_spread_a_round_over_the_nodes(tmp_path):
    """Three commands on two nodes of two ranks go to both nodes."""
    plan = str(tmp_path / 'plan.json')
    marks = tmp_path / 'marks'
    marks.mkdir()
    commands = [['touch', str(marks / f'{index}')] for index in range(3)]
    order = interleave_ranks([2, 2])
    assert order == [0, 2, 1, 3]
    write_plan(plan, [commands], rank_orders=[order])
    run_rank(plan, 0, 2, 4)
    assert os.listdir(marks) == ['1']
    run_rank(plan, 0, 3, 4)
    assert os.listdir(marks) == ['1']


@pytest.mark.parametrize(
    'ranks_per_node, takers_per_node, expected',
    [
        ([6, 6], None, [0, 6, 1, 7, 2, 8, 3, 9, 4, 10, 5, 11]),
        ([3, 1, 2], None, [0, 3, 4, 1, 5, 2]),
        ([4], None, [0, 1, 2, 3]),
        # commands that need more memory than a rank has
        ([6, 6], [4, 4], [0, 6, 1, 7, 2, 8, 3, 9]),
        ([3, 1, 2], [1, 0, 1], [0, 4]),
        # no node's ranks hold one, so it runs alone
        ([1, 2], [0, 0], [1]),
    ],
)
def test_ranks_are_interleaved_a_node_at_a_time(
    ranks_per_node, takers_per_node, expected
):
    assert interleave_ranks(ranks_per_node, takers_per_node) == expected


def test_a_rank_left_out_of_a_round_runs_nothing(tmp_path):
    plan = str(tmp_path / 'plan.json')
    marks = tmp_path / 'marks'
    marks.mkdir()
    commands = [['touch', str(marks / f'{index}')] for index in range(3)]
    write_plan(plan, [commands], rank_orders=[[0, 2]])
    run_rank(plan, 0, 1, 4)
    assert os.listdir(marks) == []
    run_rank(plan, 0, 2, 4)
    assert os.listdir(marks) == ['1']


def test_a_rank_order_for_another_launch_is_an_error(tmp_path):
    plan = str(tmp_path / 'plan.json')
    write_plan(plan, [[['true']]], rank_orders=[[0, 2, 1, 3]])
    with pytest.raises(ValueError, match='not ranks'):
        run_rank(plan, 0, 0, 2)


def test_a_plan_needs_a_rank_order_for_each_round(tmp_path):
    with pytest.raises(ValueError, match='rank order for each'):
        write_plan(str(tmp_path / 'plan.json'), [[], []], rank_orders=[[0]])


def test_a_rank_that_fails_a_command_raises(tmp_path):
    plan = str(tmp_path / 'plan.json')
    write_plan(plan, [[['false']]])
    with pytest.raises(subprocess.CalledProcessError):
        run_rank(plan, 0, 0, 1)


@pytest.mark.parametrize(
    'environ, expected',
    [
        ({'SLURM_PROCID': '3', 'SLURM_STEP_NUM_TASKS': '12'}, (3, 12)),
        ({'PMI_RANK': '5', 'PMI_SIZE': '6'}, (5, 6)),
        ({'OMPI_COMM_WORLD_RANK': '1', 'OMPI_COMM_WORLD_SIZE': '2'}, (1, 2)),
        # a launcher started from a batch script, which has SLURM_PROCID
        # of its own
        (
            {
                'SLURM_PROCID': '0',
                'SLURM_STEP_NUM_TASKS': '1',
                'PMI_RANK': '4',
                'PMI_SIZE': '12',
            },
            (4, 12),
        ),
        ({}, (0, 1)),
    ],
)
def test_a_rank_is_found_from_its_launcher(environ, expected):
    assert launcher_rank(environ) == expected


def test_a_rank_outside_its_launch_is_an_error():
    with pytest.raises(ValueError, match='is not a rank'):
        launcher_rank({'PMI_RANK': '6', 'PMI_SIZE': '6'})
