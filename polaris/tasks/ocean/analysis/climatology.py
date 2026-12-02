import math
import sys

import xarray as xr
from mache.parallel.placement import split_cores_by_node

from polaris.ocean.model.layer_mass import MASS_THICKNESS_VARIABLES
from polaris.parallel import get_memory_per_node
from polaris.tasks.ocean.analysis.analysis_step import AnalysisStep
from polaris.tasks.ocean.analysis.climatology_commands import (
    climatology_commands,
    interleave_ranks,
    rename_commands,
    write_plan,
)
from polaris.tasks.ocean.analysis.moc_basins import (
    TRANSPORT_VELOCITY,
    get_moc_regions,
)
from polaris.tasks.ocean.analysis.sim_files import (
    SimulationFiles,
    check_month_covered,
    time_mean_suffix,
)
from polaris.version import __version__

# Each monthly climatology is one ``ncra``, run by a rank of its own, so
# twelve is as many as can run at once
CLIMATOLOGY_RANKS = 12

# The commands each rank runs, round by round, written just before the launch
PLAN_FILENAME = 'climatology_plan.json'

# What one ``ncra`` of a climatology holds at its peak, beyond
# ``NCRA_MEMORY_BASE``, as a multiple of one month of the variables it
# averages, held as doubles.  A monthly climatology averages one month's
# files over the years.  A season or the annual mean is weighted by the days
# in each month or season, which holds more.  Measured on a 4,016,105-cell,
# 80-layer Omega mesh, where one month of the default variables is 19.2 GiB,
# a monthly climatology peaked at 45.9 GiB (2.3) whether it averaged 3, 12
# or 30 files, and a season of 3 months and the annual mean of 4 seasons both
# at 65.2 GiB (3.3).  The factors leave a margin.
NCRA_MEMORY_FACTOR = 3
NCRA_WEIGHTED_MEMORY_FACTOR = 4

# What one ``ncra`` holds in MiB whatever the size of the data
NCRA_MEMORY_BASE = 1024

# The vertical geometry every map that slices at an elevation needs, and that
# the partial layers at a heat content range boundary need.  Both models write
# these and both are translated as usual.
GEOMETRY_VARIABLES = ('zMid', 'GeomZInterface')

# What ocean heat content is derived from, beside the layer mass below.  Heat
# content is a field group of the maps rather than a product a user lists, so
# its inputs are always in the climatology.
HEAT_CONTENT_VARIABLES = ('temperature',)

# The vector fields Polaris reconstructs at cell centers when the simulation
# did not write their components, keyed by the edge-normal field they are
# reconstructed from.  Reconstruction is linear, so reconstructing from the
# climatology of the edge-normal field gives exactly the climatology of the
# reconstructed components.
VECTOR_RECONSTRUCTIONS = {
    'normalVelocity': ('velocityZonal', 'velocityMeridional'),
}

# The model's mass-like thickness, read under its native name.  This is the
# one variable the analysis deliberately does not translate: Omega's
# ``PseudoThickness`` and MPAS-Ocean's ``layerThickness`` agree on the mass
# per unit area they imply and disagree on the geometry, so renaming one to
# the other would hide the distinction that matters.  The analysis reads Omega
# output only, so this is the Omega spelling.
MASS_THICKNESS_VARIABLE = MASS_THICKNESS_VARIABLES['omega']


def get_climatology_variables(config):
    """
    Get the variables a climatology is computed for, in MPAS-Ocean names

    The list is the union of the fields requested for maps, the fields ocean
    heat content is derived from, the edge-normal field any requested vector
    components can be reconstructed from, the transport velocity if any
    basins' overturning is computed offline, and the vertical geometry.  It
    is assembled from config options rather than passed in by the steps that
    read the climatology, so that the shared step stays neutral with respect
    to which tasks pulled it in.

    The model's mass-like thickness is not here, because it has no MPAS-Ocean
    name to translate from; it is added under its native name once the rest of
    the list has been mapped into the names the files use.

    Parameters
    ----------
    config : polaris.config.PolarisConfigParser
        The config options for the analysis

    Returns
    -------
    variables : list of str
        The variables, in the order they were requested, with the derived
        ones appended
    """
    variables = list(config.getlist('ocean_analysis_climatology', 'fields'))
    sources = tuple(
        source
        for source, components in VECTOR_RECONSTRUCTIONS.items()
        if any(component in variables for component in components)
    )
    # the basins' overturning also needs the mass-like thickness, which is
    # always added, and the interfaces, which are geometry
    basins = (TRANSPORT_VELOCITY,) if get_moc_regions(config) else ()
    derived = HEAT_CONTENT_VARIABLES + sources + basins + GEOMETRY_VARIABLES
    for variable in derived:
        if variable not in variables:
            variables.append(variable)
    return variables


class Climatology(AnalysisStep):
    """
    A step that computes monthly, seasonal and annual climatologies of the
    simulation's monthly-mean output with the ``ncra`` commands ``ncclimo``
    runs

    The climatology is shared: every field group of ``climatology_maps`` reads
    it, so it runs once for a range no matter how many products want it.

    The step is an MPI launch with a rank per month, and each rank runs its
    share of the commands, so the months can be computed on more than one
    node.  At high resolution, one month's ``ncra`` needs a large share of a
    node's memory, and twelve at once need more than a node has.  The step
    declares what its ranks need, from the size of the monthly means, so
    that the scheduler gives it the nodes to hold them.

    Attributes
    ----------
    rank_memory : int or None
        What one rank's ``ncra`` of a monthly climatology holds at its peak,
        in MiB, estimated at setup

    weighted_memory : int or None
        What one ``ncra`` of a season or the annual mean holds at its peak,
        in MiB, estimated at setup.  Only as many run on a node as its ranks'
        memory holds.
    """

    # the climatology is what the maps are plotted from, not something a
    # reader browses, so it publishes nothing and writes no fragment
    makes_products = False

    def __init__(self, component, subdir, start_year, end_year):
        """
        Create the climatology step

        Parameters
        ----------
        component : polaris.tasks.ocean.Ocean
            The ocean component the step belongs to

        subdir : str
            The subdirectory for the step

        start_year : int
            The first year of the climatology, inclusive

        end_year : int
            The last year of the climatology, inclusive
        """
        super().__init__(
            component=component,
            name='climatology',
            subdir=subdir,
            start_year=start_year,
            end_year=end_year,
            ntasks=CLIMATOLOGY_RANKS,
            min_tasks=1,
            cpus_per_task=1,
        )
        self.rank_memory = None
        self.weighted_memory = None

    def setup(self):
        """
        Link the monthly means the climatology is computed from, and declare
        the memory computing it needs
        """
        sim_files = self.get_sim_files()
        monthly_means = sim_files.monthly_mean_files(
            self.start_year, self.end_year
        )
        self.add_sim_input_files(monthly_means)
        self._declare_memory(monthly_means[0].path)
        # one launch per round, worked out just before the launches from
        # what the simulation wrote
        self.args = [self._round_args(index) for index in range(4)]

    def constrain_resources(self, available_resources):
        """
        Constrain the ranks, and the memory they need, to what is available

        Each rank runs one ``ncra`` at a time, so a launch with fewer ranks
        than twelve needs that many ranks' memory rather than twelve's.
        """
        super().constrain_resources(available_resources)
        if self.rank_memory is not None:
            self.memory = self.rank_memory * self.ntasks
            self.memory_budget = self.memory

    def runtime_setup(self):
        """
        Work out the commands that compute the climatology, and the launches
        that run them

        Omega names each field of a monthly mean for the field and the
        period, ``Temperature_TimeMean1Month``, and ``ncra`` keeps the names
        it is given, so the suffix is stripped from every file once the
        climatology is complete.  The climatology then carries each field's
        own name, which is what the rest of Polaris translates and derives
        from.
        """
        super().runtime_setup()
        self._fit_ranks_to_a_node()
        self.log_inputs()
        for index, filename in enumerate(self.input_filenames):
            check_month_covered(
                self.work_path(filename),
                year=self.start_year + index // 12,
                month=index % 12 + 1,
            )
        seasons = self.config.getlist('ocean_analysis_climatology', 'seasons')
        sim_files = SimulationFiles(self.config, log=self.logger.info)
        suffix = time_mean_suffix(sim_files.monthly_mean_stream())
        variables = self._native_variables(suffix)
        commands = climatology_commands(
            case=self.config.get('ocean_analysis', 'simulation_name'),
            variables=[f'{variable}{suffix}' for variable in variables],
            start_year=self.start_year,
            end_year=self.end_year,
            input_dir=self.work_path(),
            input_filenames=list(self.input_filenames),
            output_dir=self.work_path(),
            seasons=seasons,
            attributes=[
                ('climo_script', 'polaris'),
                ('climo_version', __version__),
            ],
        )
        rounds = list(commands.rounds)
        if suffix:
            renames = [
                (f'{variable}{suffix}', variable) for variable in variables
            ]
            rounds.append(rename_commands(commands.filenames, renames))
        write_plan(
            self.work_path(PLAN_FILENAME),
            rounds,
            rank_orders=[self._rank_order(commands) for commands in rounds],
        )
        self.args = [self._round_args(index) for index in range(len(rounds))]

    def _round_args(self, index):
        """The command each rank of one round's launch runs"""
        return [
            sys.executable,
            '-m',
            'polaris.tasks.ocean.analysis.climatology_commands',
            PLAN_FILENAME,
            f'{index}',
        ]

    def _rank_order(self, commands):
        """
        The ranks that take one round's commands, in the order they take
        them

        They are taken a node at a time, where the launch spans nodes, so
        that a round of fewer commands than ranks is spread over them rather
        than run on the first.  A season or the annual mean needs more than
        one rank's memory, so only as many of a node's ranks take them as
        the node's ranks' memory holds.
        """
        placement = self.placement
        if placement is None:
            ranks_per_node = [self.ntasks]
        else:
            by_node = split_cores_by_node(
                placement, self.ntasks, self.cpus_per_task
            )
            ranks_per_node = [len(tasks) for tasks in by_node]
        weighted = any(
            command[0] == 'ncra' and '-w' in command for command in commands
        )
        if not weighted or not self.rank_memory or not self.weighted_memory:
            return interleave_ranks(ranks_per_node)
        takers_per_node = [
            count * self.rank_memory // self.weighted_memory
            for count in ranks_per_node
        ]
        return interleave_ranks(ranks_per_node, takers_per_node)

    def _fit_ranks_to_a_node(self):
        """
        Run only as many ranks as one node's memory holds, where nothing
        spreads them over nodes

        A step that ``polaris parallel`` placed has nodes enough for its
        memory.  Without a placement, as under ``polaris serial``, a launch
        goes on as few nodes as its ranks need, which for twelve is one, so
        only as many run as fit there and each runs more of the months.
        """
        if self.placement is not None or self.rank_memory is None:
            return
        system = self.component.parallel_system
        node_memory = None if system is None else get_memory_per_node(system)
        if not node_memory:
            return
        fits = max(1, node_memory // self.rank_memory)
        if fits < self.ntasks:
            self.logger.info(
                f'running {fits} of {self.ntasks} ranks, which is as many as '
                f"one node's memory holds"
            )
            self.ntasks = fits
            self.memory = self.rank_memory * fits
            self.memory_budget = self.memory

    def _declare_memory(self, filename):
        """
        Declare the memory the step's ranks need, from the size of one month
        of the variables they average

        Each rank declares what a monthly climatology needs.  A season or
        the annual mean needs more, so fewer of them run at once on a node
        (see :py:meth:`_rank_order`).

        Parameters
        ----------
        filename : str
            The path to one of the monthly means
        """
        sim_files = SimulationFiles(self.config, log=lambda message: None)
        suffix = time_mean_suffix(sim_files.monthly_mean_stream())
        with xr.open_dataset(filename, decode_times=False) as ds:
            present, _ = self._select_variables(set(ds.variables), suffix)
            values = 0
            for variable in present:
                sizes = ds[f'{variable}{suffix}'].sizes
                values += math.prod(
                    size for dim, size in sizes.items() if dim != 'time'
                )
        month = 8 * values / 2**20
        self.rank_memory = NCRA_MEMORY_BASE + math.ceil(
            NCRA_MEMORY_FACTOR * month
        )
        self.weighted_memory = NCRA_MEMORY_BASE + math.ceil(
            NCRA_WEIGHTED_MEMORY_FACTOR * month
        )
        self.set_resources(memory=self.rank_memory * self.ntasks)

    def _native_variables(self, suffix):
        """
        Get the variables to compute the climatology for, under the names
        the model gives the fields, dropping the ones the simulation did not
        write

        Parameters
        ----------
        suffix : str
            What the files append to each field's name
        """
        present, missing = self._select_variables(
            self._variables_written(), suffix
        )
        if missing:
            self.logger.info(
                f'The simulation did not write {", ".join(missing)}, so '
                f'these are left out of the climatology and the products '
                f'that need them are skipped.'
            )
        if not present:
            raise ValueError(
                'The simulation wrote none of the variables the analysis '
                'asked for, so there is nothing to compute a climatology '
                'of.  Check the [ocean_analysis_climatology] fields option '
                'against the Fields of the MonthlyAverages analysis group.'
            )
        self.logger.info(f'climatology variables: {", ".join(present)}')
        return present

    def _select_variables(self, written, suffix):
        """
        Get the variables the climatology is computed for that the
        simulation wrote, and describe the ones it did not

        Parameters
        ----------
        written : set of str
            The variables in the monthly means

        suffix : str
            What the files append to each field's name

        Returns
        -------
        present : list of str
            The variables, under the names the model gives the fields

        missing : list of str
            How to name each one the simulation did not write in a log
        """
        variables = get_climatology_variables(self.config)
        native = self.component.map_var_list_to_native_model(variables)
        # the mass-like thickness has no MPAS-Ocean name to be mapped from,
        # so it joins the list already spelled the way the files spell it
        pairs = list(zip(variables, native, strict=True))
        pairs.append((MASS_THICKNESS_VARIABLE, MASS_THICKNESS_VARIABLE))

        pairs = _drop_unneeded_for_reconstruction(pairs, written, suffix)
        present = [
            native for _, native in pairs if f'{native}{suffix}' in written
        ]
        missing = [
            f'{polaris} ({native}{suffix})'
            if native != polaris
            else f'{polaris}{suffix}'
            for polaris, native in pairs
            if f'{native}{suffix}' not in written
        ]
        return present, missing

    def _variables_written(self):
        """Get the names of the variables in the monthly means"""
        filename = self.work_path(self.input_filenames[0])
        with xr.open_dataset(filename, decode_times=False) as ds:
            return set(ds.variables)


def _drop_unneeded_for_reconstruction(pairs, written, suffix):
    """
    Drop the variables a vector reconstruction makes unnecessary

    An edge-normal field is not needed if the simulation wrote every
    component asked for, and a component the simulation did not write is not
    missing if it can be reconstructed from an edge-normal field it did.

    Parameters
    ----------
    pairs : list of tuple of str
        The MPAS-Ocean and native name of each variable

    written : set of str
        The variables in the monthly means

    suffix : str
        What the files append to each field's name

    Returns
    -------
    pairs : list of tuple of str
        The pairs that are still needed
    """
    is_written = {
        polaris: f'{native}{suffix}' in written for polaris, native in pairs
    }
    unneeded = set()
    for source, components in VECTOR_RECONSTRUCTIONS.items():
        if source not in is_written:
            continue
        requested = [c for c in components if c in is_written]
        if all(is_written[c] for c in requested):
            unneeded.add(source)
        elif is_written[source]:
            unneeded.update(c for c in requested if not is_written[c])
    return [
        (polaris, native)
        for polaris, native in pairs
        if polaris not in unneeded
    ]
