"""
Validate the climatology the climatology step computes.

A synthetic monthly-mean data set with Omega names and CF time metadata is
run through the step, and the resulting climatologies are compared against
day-weighted means computed here.  What this tests is how the step computes
them --- the seasonally discontinuous December convention, the day
weighting, the stripping of Omega's time-mean suffix, and the claim that NCO
reads Omega-style files without ``-P mpaso`` --- and not NCO itself.  That
the commands are the ones ``ncclimo`` would run is tested separately, in
``test_climatology_commands.py``.

The step's commands are run the way the ranks of its launches run them, two
ranks in turn, so that how the commands are dealt out is tested too.

The files are named and their variables spelled the way Omega's
``MonthlyAverages`` group writes them: ``Temperature_TimeMean1Month`` in a
file named for the month after the one it averages.
"""

import json
import logging
import math
import os
import shutil

import numpy as np
import pytest
import xarray as xr
from mache.parallel import ResourcePlacement

from polaris.config import PolarisConfigParser
from polaris.tasks.ocean import Ocean
from polaris.tasks.ocean.analysis.climatology import (
    NCRA_MEMORY_BASE,
    NCRA_MEMORY_FACTOR,
    NCRA_WEIGHTED_MEMORY_FACTOR,
    PLAN_FILENAME,
    Climatology,
)
from polaris.tasks.ocean.analysis.climatology_commands import run_rank
from polaris.tasks.ocean.analysis.ncclimo import find_climatology_file
from polaris.tasks.ocean.analysis.sim_files import SimulationFiles

# the noleap calendar the simulation is run on
DAYS_IN_MONTH = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]

START_YEAR = 1
END_YEAR = 3

N_CELLS = 4
N_LEVELS = 3

# what Omega appends to each field of a monthly mean
SUFFIX = '_TimeMean1Month'

OMEGA_CONFIG = """\
Omega:
  IOStreams:
    HorzMeshIn:
      Filename: mesh.nc
      Mode: read
  Analysis:
    MonthlyAverages:
      Enable: true
      Filename: monthly_means.$Y-$M.nc
      ReductionPeriod: [1Month]
"""

SEASON_MONTHS = {
    'ANN': list(range(1, 13)),
    'DJF': [12, 1, 2],
    'MAM': [3, 4, 5],
    'JJA': [6, 7, 8],
    'SON': [9, 10, 11],
}

pytestmark = pytest.mark.skipif(
    shutil.which('ncra') is None,
    reason='NCO is not on the path',
)


def monthly_mean(year, month):
    """The value of the synthetic field in a given month, before offsets"""
    return 10.0 * year + month


def test_the_monthly_climatologies_are_means_over_the_years(climatology):
    """Each month's climatology is the unweighted mean over the years."""
    for month in range(1, 13):
        expected = np.mean(
            [
                monthly_mean(year, month)
                for year in range(START_YEAR, END_YEAR + 1)
            ]
        )
        _assert_field(climatology, f'{month:02d}', expected)


def test_the_seasons_are_day_weighted(climatology):
    """Every season, including the annual mean, weights each month by its
    length in the simulation's calendar."""
    for season, months in SEASON_MONTHS.items():
        _assert_field(climatology, season, _day_weighted(months))


def test_december_comes_from_the_same_year_as_january(climatology):
    """The seasonally discontinuous December convention: every year in the
    range contributes exactly one December and no data outside the range are
    needed.  This used to be ``-a sdd`` and is now ncclimo's behavior, which
    the step's commands follow, so it is worth pinning."""
    # under the other convention DJF would draw on a December from the year
    # before the range, which does not exist here, so the two differ
    discontinuous = _day_weighted([12, 1, 2])
    continuous = (
        31.0 * np.mean([monthly_mean(year, 12) for year in (0, 1, 2)])
        + 31.0 * np.mean([monthly_mean(year, 1) for year in (1, 2, 3)])
        + 28.0 * np.mean([monthly_mean(year, 2) for year in (1, 2, 3)])
    ) / 90.0
    assert not np.isclose(discontinuous, continuous)
    _assert_field(climatology, 'DJF', discontinuous)


def test_a_month_can_be_found_by_its_name(climatology):
    """``plot_seasons`` names months JAN through DEC; ncclimo names its files
    by month number."""
    assert find_climatology_file(climatology, 'JAN') == find_climatology_file(
        climatology, '01'
    )


def test_a_season_that_was_not_computed_is_reported(climatology):
    with pytest.raises(FileNotFoundError, match='No climatology for season'):
        find_climatology_file(climatology, 'XYZ')


def test_a_variable_the_simulation_did_not_write_is_left_out(climatology):
    """The default field list asks for velocity components and mixed-layer
    depth, which the synthetic simulation does not write, and the step
    computes a climatology of the rest rather than failing."""
    filename = find_climatology_file(climatology, 'ANN')
    with xr.open_dataset(filename) as ds:
        assert 'Temperature' in ds
        assert 'PseudoThickness' in ds
        assert 'velocityZonal' not in ds
        assert 'mixedLayerDepth' not in ds


def test_the_time_mean_suffix_is_stripped(climatology):
    """The climatology carries each field's own name, not the name Omega
    gave its monthly mean."""
    for season in ['ANN', 'JAN']:
        filename = find_climatology_file(climatology, season)
        with xr.open_dataset(filename) as ds:
            assert f'Temperature{SUFFIX}' not in ds
            assert 'Temperature' in ds


def test_the_step_declares_what_its_ranks_hold(tmp_path):
    """
    Each rank runs one ``ncra`` at a time, which holds a running sum and a
    count of every variable it averages, so the step declares a multiple of
    one month of those variables for each of its twelve ranks.
    """
    _write_monthly_means(str(tmp_path))
    config = _config(tmp_path)
    step = _climatology_step()
    step.config = config
    filename = sorted(tmp_path.glob('monthly_means_*.nc'))[0]
    step._declare_memory(str(filename))

    # four fields on cells and layers, the SSH on cells and the interface
    # elevations on cells and interfaces; velocity and mixed-layer depth
    # are asked for and not written
    values = 4 * N_CELLS * N_LEVELS + N_CELLS + N_CELLS * (N_LEVELS + 1)
    month = 8 * values / 2**20
    rank = NCRA_MEMORY_BASE + math.ceil(NCRA_MEMORY_FACTOR * month)
    weighted = NCRA_MEMORY_BASE + math.ceil(
        NCRA_WEIGHTED_MEMORY_FACTOR * month
    )
    assert step.rank_memory == rank
    assert step.weighted_memory == weighted
    assert step.memory == 12 * rank


def test_fewer_ranks_need_fewer_ranks_memory(tmp_path):
    """A launch given six ranks runs six months at a time."""
    _write_monthly_means(str(tmp_path))
    step = _climatology_step()
    step.config = _config(tmp_path)
    filename = sorted(tmp_path.glob('monthly_means_*.nc'))[0]
    step._declare_memory(str(filename))
    step.constrain_resources(
        dict(
            cores=6,
            nodes=1,
            cores_per_node=6,
            gpus=0,
            gpus_per_node=0,
            memory=None,
            memory_per_node=None,
            mpi_allowed=True,
        )
    )
    assert step.ntasks == 6
    assert step.memory == step.memory_budget == 6 * step.rank_memory


def test_a_step_on_two_nodes_spreads_its_rounds_over_them(tmp_path):
    """Twelve ranks placed six to a node take each round's commands a node
    at a time, so the four seasons go to both nodes.  A season needs more
    than a rank's memory, so only as many of a node's ranks take one as
    their memory holds."""
    _write_monthly_means(str(tmp_path))
    config = _config(tmp_path)
    sim_files = SimulationFiles(config, log=lambda message: None)
    step = _climatology_step()
    step.work_dir = str(tmp_path)
    step.config = config
    step.logger = logging.getLogger(__name__)
    step.input_filenames = [
        os.path.basename(sim_file.path)
        for sim_file in sim_files.monthly_mean_files(START_YEAR, END_YEAR)
    ]
    # what a month and a season need on a 4-million-cell mesh, in MiB
    step.rank_memory = 80_000
    step.weighted_memory = 140_000
    step.placement = ResourcePlacement(
        nodes=('node0', 'node1'),
        cores=(tuple(range(6)), tuple(range(6))),
        gpus=0,
    )
    step.runtime_setup()
    with open(tmp_path / PLAN_FILENAME) as plan:
        rank_orders = json.load(plan)['rank_orders']
    assert rank_orders[0] == [0, 6, 1, 7, 2, 8, 3, 9, 4, 10, 5, 11]
    # six ranks of 80,000 MiB hold three seasons of 140,000 MiB
    assert rank_orders[1] == rank_orders[2] == [0, 6, 1, 7, 2, 8]
    # the renames need next to no memory
    assert rank_orders[3] == rank_orders[0]


@pytest.fixture(scope='module')
def climatology(tmp_path_factory):
    """Run the climatology step on a synthetic data set, once."""
    work_dir = tmp_path_factory.mktemp('climatology')
    _write_monthly_means(str(work_dir))
    config = _config(work_dir)
    # the files the step is given are found the way the real step finds
    # them, so that the month each is named for is what is being tested;
    # the step is given their names in its work directory, as the symlinks
    # setup() makes would be
    sim_files = SimulationFiles(config, log=lambda message: None)
    filenames = [
        os.path.basename(sim_file.path)
        for sim_file in sim_files.monthly_mean_files(START_YEAR, END_YEAR)
    ]

    step = _climatology_step()
    step.work_dir = str(work_dir)
    step.config = config
    step.logger = logging.getLogger(__name__)
    step.input_filenames = filenames
    # a launch of two ranks, which the plan is written for
    step.ntasks = 2

    step.runtime_setup()
    plan = os.path.join(str(work_dir), PLAN_FILENAME)
    cwd = os.getcwd()
    os.chdir(work_dir)
    try:
        for index in range(len(step.args)):
            for rank in range(2):
                run_rank(plan, index, rank, 2)
    finally:
        os.chdir(cwd)

    return str(work_dir)


def _config(work_dir):
    """The config of an analysis of the synthetic simulation"""
    omega_config_filename = work_dir / 'omega.yml'
    omega_config_filename.write_text(OMEGA_CONFIG)

    config = PolarisConfigParser()
    config.add_from_package('polaris.ocean', 'ocean.cfg')
    config.add_from_package('polaris.tasks.ocean.analysis', 'analysis.cfg')
    config.set('ocean', 'model', 'omega')
    config.set(
        'ocean_analysis', 'omega_config_filename', str(omega_config_filename)
    )
    return config


def _climatology_step():
    """The climatology step, of an ocean component that reads Omega output"""
    component = Ocean()
    # the analysis reads Omega output only; a step that never runs a model
    # does not go through set_model()
    component.model = 'omega'
    return Climatology(
        component=component,
        subdir='analysis/climatology/0001-0003',
        start_year=START_YEAR,
        end_year=END_YEAR,
    )


def _write_monthly_means(work_dir):
    """
    Write one file per month with Omega names and CF time metadata, each
    named for the month after the one it covers, as Omega names them
    """
    day = 0.0
    for year in range(START_YEAR, END_YEAR + 1):
        for month in range(1, 13):
            first, last = day, day + DAYS_IN_MONTH[month - 1]
            day = last
            named_year, named_month = year, month + 1
            if named_month > 12:
                named_year, named_month = year + 1, 1
            filename = (
                f'monthly_means_1MonthTimeStats.'
                f'{named_year:04d}-{named_month:02d}.nc'
            )
            _write_month(
                f'{work_dir}/{filename}',
                monthly_mean(year, month),
                first,
                last,
            )


def _write_month(filename, value, first_day, last_day):
    """Write one month of synthetic monthly means"""
    cells = np.arange(N_CELLS)[:, None]
    levels = np.arange(N_LEVELS)[None, :]
    field = value + cells + 100.0 * levels
    data_vars = {
        f'Temperature{SUFFIX}': (
            ('time', 'NCells', 'NVertLayers'),
            field[None, :, :],
        ),
        f'Salinity{SUFFIX}': (
            ('time', 'NCells', 'NVertLayers'),
            field[None, :, :],
        ),
        f'SshCell{SUFFIX}': (('time', 'NCells'), value + cells.T),
        f'PseudoThickness{SUFFIX}': (
            ('time', 'NCells', 'NVertLayers'),
            np.full((1, N_CELLS, N_LEVELS), 10.0),
        ),
        f'GeomZMid{SUFFIX}': (
            ('time', 'NCells', 'NVertLayers'),
            field[None, :, :],
        ),
        f'GeomZInterface{SUFFIX}': (
            ('time', 'NCells', 'NVertLayersP1'),
            np.zeros((1, N_CELLS, N_LEVELS + 1)),
        ),
        'time_bnds': (('time', 'd2'), [[first_day, last_day]]),
    }
    ds = xr.Dataset(
        data_vars=data_vars,
        coords=dict(time=('time', [0.5 * (first_day + last_day)])),
    )
    ds.time.attrs = dict(
        units='days since 0001-01-01',
        calendar='noleap',
        bounds='time_bnds',
    )
    ds.to_netcdf(filename, unlimited_dims=['time'])


def _day_weighted(months):
    """The day-weighted mean of the monthly climatologies of some months"""
    weights = [float(DAYS_IN_MONTH[month - 1]) for month in months]
    values = [
        np.mean(
            [
                monthly_mean(year, month)
                for year in range(START_YEAR, END_YEAR + 1)
            ]
        )
        for month in months
    ]
    return float(np.average(values, weights=weights))


def _assert_field(work_dir, season, expected):
    """The synthetic field is ``expected`` plus a known per-cell, per-level
    offset, so one comparison covers the whole array"""
    filename = find_climatology_file(work_dir, season)
    with xr.open_dataset(filename) as ds:
        cells = np.arange(N_CELLS)[:, None]
        levels = np.arange(N_LEVELS)[None, :]
        offsets = cells + 100.0 * levels
        field = ds.Temperature.isel(time=0).values
        np.testing.assert_allclose(field, expected + offsets)
