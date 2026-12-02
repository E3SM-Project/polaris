"""
The ``ncra`` commands ``ncclimo`` runs to compute a climatology of monthly
means, built by Polaris so that a step can run them as the ranks of an MPI
launch.

``ncclimo`` runs every command of a climatology from one process on one node,
so its memory is that of all the months it computes at once.  At high
resolution that is more than a node holds.  Built here, the commands can be
run by the ranks of a launch, one command at a time each, on as many nodes as
the launch spans, while the climatology stays the one ``ncclimo`` computes:
the same commands, with the same options, on the same files.  The one
command left out is one whose file ``ncclimo`` writes again later (see
below).  A test runs ``ncclimo`` without letting it compute anything and
compares the commands it would run with these, so that the two cannot drift
apart.

Run as a module, this is what each rank of such a launch runs::

    python -m polaris.tasks.ocean.analysis.climatology_commands plan.json 0

which runs its share of the commands of round 0 of the plan.

A climatology is computed in three rounds, each needing the one before:

1. the twelve monthly climatologies, each an average over the years of one
   month's file;
2. each season asked for, a day-weighted average of the monthly
   climatologies of its months, ``ANN`` being the season of all twelve; and
3. if ``MAM``, ``JJA``, ``SON`` and ``DJF`` were all asked for, the annual
   climatology, as a day-weighted average of those four.

``ncclimo`` computes ``ANN`` in the second round even when the third will
replace it.  That is the costliest command of a climatology, since it reads
all twelve months, and its file is overwritten, so it is left out here.

A round with fewer commands than there are ranks would leave the ranks on
the last nodes idle, and put all its work on the first, so a plan can say
which rank takes each command: ``rank_order`` deals them out a node at a
time (see :py:func:`interleave_ranks`).

Every year in the range contributes its own December, so no data outside the
range are needed: ``ncclimo``'s seasonally discontinuous December.
"""

import argparse
import itertools
import json
import os
import shlex
import subprocess
import sys
from dataclasses import dataclass, field
from typing import Any, Dict, List, Tuple

# the days in each month of the noleap calendar, which ``ncclimo`` weights
# months by whatever the simulation's calendar
DAYS_IN_MONTH = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)

# the months of each season ``ncclimo`` defines that Polaris computes, in the
# order ``ncclimo`` averages them
SEASON_MONTHS: Dict[str, Tuple[int, ...]] = {
    'ANN': tuple(range(1, 13)),
    'DJF': (12, 1, 2),
    'MAM': (3, 4, 5),
    'JJA': (6, 7, 8),
    'SON': (9, 10, 11),
    'JFM': (1, 2, 3),
    'AMJ': (4, 5, 6),
    'JAS': (7, 8, 9),
    'OND': (10, 11, 12),
}

# the seasons the annual climatology is computed again from, and the days in
# each, when all four were asked for
ANNUAL_SEASONS = ('MAM', 'JJA', 'SON', 'DJF')

# where launchers tell a process its rank and how many ranks there are, in
# the order they are looked for: Open MPI's, then the PMI ones MPICH's
# launchers and PALS set, then Slurm's.  A process a launcher started from a
# Slurm batch script still sees the script's own SLURM_PROCID, so Slurm's are
# looked for last.
RANK_VARIABLES = (
    ('OMPI_COMM_WORLD_RANK', 'OMPI_COMM_WORLD_SIZE'),
    ('PMI_RANK', 'PMI_SIZE'),
    ('SLURM_PROCID', 'SLURM_STEP_NUM_TASKS'),
)

# what ``ncclimo`` asks of every ``ncra``: netCDF4 output (its ``-4``) and no
# temporary file.  It also sets the buffer and block sizes and a header pad,
# which are its defaults rather than anything asked for, and comes after the
# variables in its commands.
NCO_OPTIONS = ('--fl_fmt=netcdf4', '--no_tmp_fl')
NCO_TUNING = ('--bfr_sz=33554432', '--blk_sz=2048', '--hdr_pad=10000')


@dataclass
class ClimatologyCommands:
    """
    The commands that compute a climatology, round by round

    Attributes
    ----------
    rounds : list of list of list of str
        The ``ncra`` commands of each round, in order.  The commands of a
        round may run at once; each round needs the one before it to have
        finished.

    filenames : list of str
        Every file the commands write, once each, in the order they are
        first written
    """

    rounds: List[List[List[str]]] = field(default_factory=list)
    filenames: List[str] = field(default_factory=list)


def climatology_commands(
    case,
    variables,
    start_year,
    end_year,
    input_dir,
    input_filenames,
    output_dir,
    seasons,
    attributes=(),
):
    """
    Build the ``ncra`` commands ``ncclimo`` runs to compute a climatology of
    monthly means

    Parameters
    ----------
    case : str
        What ``ncclimo`` calls the case, which begins every output file name

    variables : list of str
        The variables to compute the climatology of, as the files name them

    start_year : int
        The first year of the climatology, inclusive

    end_year : int
        The last year of the climatology, inclusive

    input_dir : str
        The directory the input files are in

    input_filenames : list of str
        The monthly means, one per month in chronological order from January
        of ``start_year``, relative to ``input_dir``.  Each is taken to be the
        month its position says, as ``ncclimo`` takes it.

    output_dir : str
        The directory to write the climatology to

    seasons : list of str
        The seasons to compute beside the twelve monthly climatologies, e.g.
        ``['ANN', 'DJF']``

    attributes : sequence of tuple of str, optional
        Global attributes to add to every file, as ``(name, value)``.
        ``ncclimo`` adds ones of its own describing how it was run, which
        Polaris replaces with its own.

    Returns
    -------
    commands : polaris.tasks.ocean.analysis.climatology_commands.ClimatologyCommands
        The commands, round by round, and the files they write

    Raises
    ------
    ValueError
        If the files are not twelve for each year, or a season is not one
        Polaris computes
    """  # noqa: E501
    years = end_year - start_year + 1
    if len(input_filenames) != 12 * years:
        raise ValueError(
            f'A climatology of years {start_year}-{end_year} needs '
            f'{12 * years} monthly means, one per month, but was given '
            f'{len(input_filenames)}.'
        )
    seasons = [season.upper() for season in seasons]
    unknown = [season for season in seasons if season not in SEASON_MONTHS]
    if unknown:
        raise ValueError(
            f'Polaris does not compute the season(s) {", ".join(unknown)}.  '
            f'It computes {", ".join(SEASON_MONTHS)} and the twelve months.'
        )

    years_averaged = f'{start_year:04d}-{end_year:04d}'
    options = [
        *NCO_OPTIONS,
        '-v',
        ','.join(variables),
        *NCO_TUNING,
    ]
    for name, value in (*attributes, ('yrs_averaged', years_averaged)):
        options.extend(['--gaa', f'{name}={value}'])

    def bounds(first, last):
        return f'--clm_bnd={start_year:04d},{end_year:04d},{first},{last},0'

    def filename(key, first, last):
        return os.path.join(
            output_dir,
            f'{case}_{key}_{start_year:04d}{first:02d}_'
            f'{end_year:04d}{last:02d}_climo.nc',
        )

    commands = ClimatologyCommands()

    months: Dict[int, str] = {}
    monthly = []
    for month in range(1, 13):
        months[month] = filename(f'{month:02d}', month, month)
        monthly.append(
            [
                'ncra',
                bounds(month, month),
                '-O',
                *options,
                '-p',
                input_dir,
                *input_filenames[month - 1 :: 12],
                months[month],
            ]
        )
    commands.rounds.append(monthly)

    annual_from_seasons = all(season in seasons for season in ANNUAL_SEASONS)
    season_filenames: Dict[str, str] = {}
    seasonal = []
    for season in seasons:
        if season == 'ANN' and annual_from_seasons:
            # computed from the seasons in the next round, which is what
            # ncclimo would overwrite this one with
            continue
        first, last = _season_bounds(season)
        season_filenames[season] = filename(season, first, last)
        season_months = SEASON_MONTHS[season]
        seasonal.append(
            [
                'ncra',
                bounds(f'{first:02d}', f'{last:02d}'),
                '-O',
                '-w',
                _weights(DAYS_IN_MONTH[month - 1] for month in season_months),
                *options,
                *[months[month] for month in season_months],
                season_filenames[season],
            ]
        )
    if seasonal:
        commands.rounds.append(seasonal)

    if annual_from_seasons:
        days = [
            sum(DAYS_IN_MONTH[month - 1] for month in SEASON_MONTHS[season])
            for season in ANNUAL_SEASONS
        ]
        commands.rounds.append(
            [
                [
                    'ncra',
                    bounds('01', '12'),
                    '-O',
                    '-w',
                    _weights(days),
                    *options,
                    *[season_filenames[season] for season in ANNUAL_SEASONS],
                    filename('ANN', 1, 12),
                ]
            ]
        )

    for round_commands in commands.rounds:
        for command in round_commands:
            if command[-1] not in commands.filenames:
                commands.filenames.append(command[-1])
    return commands


def rename_commands(filenames, renames):
    """
    Build the commands that rename variables in each of some files in place

    Parameters
    ----------
    filenames : list of str
        The files

    renames : list of tuple of str
        Each variable's name and the name to give it

    Returns
    -------
    commands : list of list of str
        One ``ncrename`` command per file
    """
    args = ['ncrename', '-O', '-h']
    for old, new in renames:
        args.extend(['-v', f'{old},{new}'])
    return [args + [filename] for filename in filenames]


def write_plan(filename, rounds, rank_order=None):
    """
    Write the commands a launch's ranks run, round by round

    Parameters
    ----------
    filename : str
        The file to write

    rounds : list of list of list of str
        The commands of each round

    rank_order : list of int, optional
        The order the ranks take the commands of a round in: command ``i``
        goes to rank ``rank_order[i % len(rank_order)]``.  By default, the
        ranks take them in rank order.
    """
    contents: Dict[str, Any] = {'rounds': rounds}
    if rank_order is not None:
        contents['rank_order'] = list(rank_order)
    with open(filename, 'w') as plan:
        json.dump(contents, plan, indent=1)


def interleave_ranks(ranks_per_node):
    """
    Order a launch's ranks a node at a time, so that commands dealt out in
    that order go to each node in turn

    A launch's ranks fill its nodes in order, so the ranks on the first node
    are numbered first.  Dealt out in rank order, a round with fewer commands
    than ranks would run them all on the first node.

    Parameters
    ----------
    ranks_per_node : list of int
        How many ranks are on each node of the launch, in the order the
        launch numbers them

    Returns
    -------
    rank_order : list of int
        Every rank once: the first on each node, then the second on each
        node, and so on
    """
    starts = list(itertools.accumulate([0, *ranks_per_node[:-1]]))
    return [
        start + index
        for index in range(max(ranks_per_node, default=0))
        for start, count in zip(starts, ranks_per_node, strict=True)
        if index < count
    ]


def run_rank(plan_filename, round_index, rank, ranks):
    """
    Run one rank's share of the commands of one round of a plan

    The commands are dealt out in turn, in the plan's ``rank_order`` if it
    has one and in rank order if not: the rank at position ``p`` of ``n``
    runs commands ``p``, ``p + n``, ``p + 2n`` and so on, one after another.
    Each is a serial NCO operator, run on the rank's own core while the rank
    waits.

    Parameters
    ----------
    plan_filename : str
        The plan, as :py:func:`write_plan` wrote it

    round_index : int
        Which round to run

    rank : int
        This rank

    ranks : int
        How many ranks the launch has

    Raises
    ------
    ValueError
        If the plan's ``rank_order`` is not an order of the launch's ranks

    subprocess.CalledProcessError
        If a command fails
    """
    with open(plan_filename) as plan:
        contents = json.load(plan)
    commands = contents['rounds'][round_index]
    rank_order = contents.get('rank_order', list(range(ranks)))
    if sorted(rank_order) != list(range(ranks)):
        raise ValueError(
            f'The plan orders the ranks {rank_order}, which is not an order '
            f'of the {ranks} ranks of this launch.'
        )
    position = rank_order.index(rank)
    for args in commands[position::ranks]:
        print(f'rank {rank}: {shlex.join(args)}', flush=True)
        subprocess.run(args, check=True)


def launcher_rank(environ=None):
    """
    Find this process's rank in its launch, and how many ranks there are

    Parameters
    ----------
    environ : dict, optional
        The environment to look in, ``os.environ`` if not given

    Returns
    -------
    rank : int
        This process's rank, from zero

    ranks : int
        How many ranks the launch has, or 1 for a process no launcher
        started
    """
    if environ is None:
        environ = dict(os.environ)
    for rank_variable, size_variable in RANK_VARIABLES:
        if rank_variable in environ and size_variable in environ:
            rank = int(environ[rank_variable])
            ranks = int(environ[size_variable])
            if not 0 <= rank < ranks:
                raise ValueError(
                    f'{rank_variable}={rank} is not a rank of a launch of '
                    f'{size_variable}={ranks}.'
                )
            return rank, ranks
    return 0, 1


def main():
    """Run this rank's share of one round of a plan"""
    parser = argparse.ArgumentParser(
        description='Run one rank of a launch computing a climatology'
    )
    parser.add_argument('plan', help='the plan, as write_plan() wrote it')
    parser.add_argument('round', type=int, help='which round to run')
    args = parser.parse_args()
    rank, ranks = launcher_rank()
    try:
        run_rank(args.plan, args.round, rank, ranks)
    except subprocess.CalledProcessError as error:
        print(f'rank {rank}: {error}', file=sys.stderr, flush=True)
        sys.exit(1)


def _season_bounds(season):
    """
    The first and last month a season's climatology covers, as ``ncclimo``
    puts them in its bounds and its file name

    A season that crosses the end of the year, which is only ``DJF`` here,
    takes its December from the same year as its January and February, so it
    covers January to December of the range.
    """
    months = SEASON_MONTHS[season]
    if list(months) != sorted(months):
        return 1, 12
    return months[0], months[-1]


def _weights(days):
    """The weights of ``ncra -w``, as ``ncclimo`` writes them"""
    return ','.join(str(day) for day in days)


if __name__ == '__main__':
    main()
