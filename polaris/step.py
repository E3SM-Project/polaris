import importlib.resources as imp_res
import json
import logging
import os
import shutil
import warnings
from typing import Dict

from mache.permissions import update_permissions

from polaris.cf_check import (
    add_cf_tables,
    check_cf_compliance,
    resolve_cf_check_files,
)
from polaris.config import PolarisConfigParser
from polaris.io import download, symlink
from polaris.validate import compare_variables, merge_diff_summary


class Step:
    """
    The base class for a step of a tasks, such as setting up a mesh,
    creating an initial condition, or running the component forward in time.
    The step is the smallest unit of work in polaris that can be run on its
    own by a user, though users will typically run full tasks or suites.

    Below, the terms "input" and "output" refer to inputs and outputs to the
    step itself, not necessarily the MPAS model.  In fact, the MPAS model
    itself is often an input to the step.

    Attributes
    ----------
    name : str
        the name of the step

    component : polaris.Component
        The component the step belongs to

    subdir : str
        the subdirectory for the step

    path : str
        the path within the base work directory of the step, made up of
        ``component`` and the step's ``subdir``

    cpus_per_task : int, optional
        the number of cores per task the step would ideally use.  If
        fewer cores per node are available on the system, the step will
        run on all available cores as long as this is not below
        ``min_cpus_per_task``

    min_cpus_per_task : int, optional
        the number of cores per task the step requires.  If the system
        has fewer than this number of cores per node, the step will fail

    ntasks : int, optional
        the number of tasks the step would ideally use.  If too few
        cores are available on the system to accommodate the number of
        tasks and the number of cores per task, the step will run on
        fewer tasks as long as as this is not below ``min_tasks``

    min_tasks : int, optional
        the number of tasks the step requires.  If the system has too
        few cores to accommodate the number of tasks and cores per task,
        the step will fail

    openmp_threads : int
        the number of OpenMP threads to use

    gpus : int
        the number of GPUs the step would ideally use, as a total for the
        step rather than a count per task.  A step uses no GPUs unless it
        says otherwise, so 0 is the common case

    min_gpus : int
        the number of GPUs the step requires, again as a total

    gpus_per_task : int
        the number of GPUs per task the step would ideally use

        .. deprecated:: 1.1.0
            Use ``gpus`` instead.  A per-task count does not confine a step
            to those GPUs when steps run at the same time; a total does

    min_gpus_per_task : int
        the number of GPUs per task the step requires

        .. deprecated:: 1.1.0
            Use ``min_gpus`` instead

    cores : int
        the number of cores the step needs in total.  A non-MPI step says
        this directly; an MPI step says ``ntasks`` and ``cpus_per_task``
        instead and this is their product

    min_cores : int
        the number of cores the step needs in order to run at all

    memory : int or None
        the amount of memory in MB the step declares it needs, or ``None``
        if it has not said.  This stays ``None`` for a step that declares
        nothing: it is never filled in with the default, because the two
        are treated differently.

        A declared figure is a **ceiling as well as a claim**.  The
        launcher will hold a step to a memory figure on machines that
        enforce, so a step author should declare a peak with margin rather
        than a typical value.

        For a step that hands out work, it is what the step's pieces hold
        at once on the cores the step had when it declared the figure: one
        piece's peak times those cores.  A step given fewer cores runs fewer
        pieces at once and is budgeted that many pieces' worth.

    memory_budget : int or None
        the memory in MB to account for this step: what it declared, or its
        proportional share of a node if it declared nothing.  Resolved when
        resources are constrained, and ``None`` where the machine has not
        said how much memory a node has.

        Use this for accounting and ``memory`` for capping.  Only a
        declared figure may be enforced as a cap -- capping a step at the
        framework's own rough estimate of it would make every step carry a
        measured number before it could run, which is the burden the
        default exists to avoid.

    min_memory : int
        the amount of memory in MB the step needs in order to run at all,
        the minimum to ``memory``'s target, in the same style as
        ``min_tasks`` and ``min_cpus_per_task``

    may_span_nodes : bool
        whether this step's resources -- its cores and its GPUs alike -- may
        be drawn from more than one node.  True for an MPI step, whose
        launcher spreads its ranks; false for a step that runs in one
        process, which has no way to reach another node.

        This is not the same question as whether a step uses MPI.  A step
        that hands out pieces of its work spans nodes perfectly well, and
        one that does its work in its own threads cannot; both are "not
        MPI".  It defaults to true for both an MPI step and a step that
        hands out work.

    hands_out_work : bool
        whether this step runs by handing out pieces of its work, which it
        says by overriding ``run_pieces()`` in place of ``run()``

    placement : mache.parallel.ResourcePlacement or None
        the part of the allocation this step is confined to -- which nodes,
        which cores on each and how many GPUs -- or ``None`` to run on the
        whole allocation, as steps have always done.

        ``polaris parallel`` assigns it from the step's reservation; the
        serial path assigns none.

    residents : polaris.run.residents.ResidentDirectory or None
        how to reach the residents that fork the pieces of a step that hands
        out work, assigned by whatever runs the step, or ``None``

    reserved_memory : dict of int or None
        the memory in MiB reserved for the step on each node of its
        placement, by node, assigned by whatever runs the step, or ``None``

    input_data : list of dict
        a list of dict used to define input files typically to be
        downloaded to a database and/or symlinked in the work directory

    inputs : list of str
        a list of absolute paths of input files produced from ``input_data`` as
        part of setting up the step.  These input files must all exist at run
        time or the step will raise an exception

    outputs : list of str
        a list of absolute paths of output files produced by this step (or
        cached) and available as inputs to other tasks and steps.  These
        files must exist after the task has run or an exception will be raised

    dependencies : dict of polaris.Step
        A dictionary of steps that this step depends on (i.e. it can't run
        until they have finished). Dependencies are used when the names of
        the files produced by the dependency aren't known at setup (e.g.
        because they depend on config options or data read in from files).
        Under other circumstances, it is sufficient to indicate that an output
        file from another step is an input of this step to establish a
        dependency.

    has_shared_config : bool
        Whether this step uses a shared config file.

    is_dependency : bool
        Whether this step is the dependency of one or more other steps.

    tasks : dict
        The tasks this step is used in.  Setup only: this is empty in a step
        that has been unpickled (see ``__getstate__()``).

    config : polaris.config.PolarisConfigParser
        Configuration options for this step, possibly shared with other tasks
        and steps

    config_filename : str
        The filename or symlink within the step where ``config`` is written to
        during setup and read from during run

    work_dir : str
        The step's work directory, defined during setup as the combination
        of ``base_work_dir`` and ``path``

    base_work_dir : str
        The base work directory

    baseline_dir : str
        Location of the same task within the baseline work directory,
        for use in comparing variables and timers

    validate_vars : dict of list
        A list of variables for each output file for which a baseline
        comparison should be performed if a baseline run has been provided. The
        baseline validation is performed after the step has run.

    properties_to_check: list of dict
        A list of conservation comparisons to perform, each a dictionary
        with the keys ``filename`` (the output file), ``properties`` (the
        list of conservation properties to check), ``baseline`` (either
        ``'init'`` or the time index in the output file to compare against)
        and ``time_index_end`` (the time index in the output file at the end
        of the comparison)

    property_check_results : list of dict
        The results of the conservation checks performed by
        :py:meth:`check_properties()`, each a dictionary with at least the
        keys ``description``, ``relative_error``, ``tolerance`` and
        ``passed``

    baseline_diff_summary : dict
        The maximum l1, l2 and l_infinity norm differences found for each
        variable by :py:meth:`validate_baselines()`, keyed by variable name,
        e.g. ``{'temperature': {'l1': ..., 'l2': ..., 'linf': ...}}``

    cf_check : bool
        Whether to check output files for CF compliance after the step
        runs, set by :py:meth:`add_cf_check()`

    cf_check_files : list of str
        Files or glob patterns, relative to the step's work directory, to
        check for CF compliance, added with :py:meth:`add_cf_check()`

    cf_check_results : list of dict
        The results of the CF checks performed by :py:meth:`check_cf()`,
        each a dictionary with at least the keys ``filename``, ``passed``,
        ``errors`` and ``report``

    logger : logging.Logger
        A logger for output from the step

    log_filename : str
        At run time, the name of a log file where output/errors from the step
        are being logged, or ``None`` if output is to stdout/stderr

    cached : bool
        Whether to get all of the outputs for the step from the database of
        cached outputs for this component

    default_cached : bool
        If True, this step will read its outputs from the cache by default
        when set up by a downstream task.  Set to ``True`` in the
        ``__init__`` of expensive step classes (e.g. :class:`CombineStep`,
        :class:`ComputeCoastlineStep`) to indicate that their outputs should
        be reused across tasks without requiring each caller to opt in.
        Tasks that require free-running execution should add this step's
        ``subdir`` to ``self.free_running_steps`` in their ``__init__``
        rather than modifying this flag.

    run_as_subprocess : bool
        Whether to run this step as a subprocess, rather than just running
        it directly from the task.  It is useful to run a step as a
        subprocess if there is not a good way to redirect output to a log
        file (e.g. if the step calls external code that, in turn, calls
        additional subprocesses).

    args : {list of list of str, None}
        A list of lists of command-line arguments to call in parallel.  Each
        inner list represents a single command.  All commands must use the
        same parallel resources.
    """

    def __init__(
        self,
        component,
        name,
        subdir=None,
        indir=None,
        cpus_per_task=1,
        min_cpus_per_task=1,
        ntasks=1,
        min_tasks=1,
        cores=None,
        min_cores=None,
        may_span_nodes=None,
        openmp_threads=1,
        memory=None,
        min_memory=None,
        cached=False,
        run_as_subprocess=False,
        gpus=None,
        min_gpus=None,
        gpus_per_task=0,
        min_gpus_per_task=0,
    ):
        """
        Create a new task

        Parameters
        ----------
        component : polaris.Component
            The component the step belongs to

        name : str
            the name of the task

        subdir : str, optional
            the subdirectory for the step.  If neither this nor ``indir``
             are provided, the directory is the ``name``

        indir : str, optional
            the directory the step is in, to which ``name`` will be appended

        cpus_per_task : int, optional
            the number of cores per task the step would ideally use.  If
            fewer cores per node are available on the system, the step will
            run on all available cores as long as this is not below
            ``min_cpus_per_task``

        min_cpus_per_task : int, optional
            the number of cores per task the step requires.  If the system
            has fewer than this number of cores per node, the step will fail

        ntasks : int, optional
            the number of tasks the step would ideally use.  If too few
            cores are available on the system to accommodate the number of
            tasks and the number of cores per task, the step will run on
            fewer tasks as long as as this is not below ``min_tasks``

        min_tasks : int, optional
            the number of tasks the step requires.  If the system has too
            few cores to accommodate the number of tasks and cores per task,
            the step will fail

        cores : int, optional
            the number of cores the step needs in total.  For a non-MPI
            step this is the direct way to say it; an MPI step says
            ``ntasks`` and ``cpus_per_task`` instead

        min_cores : int, optional
            the number of cores the step needs in order to run at all

        may_span_nodes : bool, optional
            whether the step's cores and GPUs may be drawn from more than
            one node.  Defaults to whether the step has more than one MPI
            task

        openmp_threads : int
            the number of OpenMP threads to use

        memory : int, optional
            the amount of memory in MB the step needs.  Declaring one makes
            it a ceiling on machines that enforce, so declare a peak with
            margin rather than a typical value

        min_memory : int, optional
            the amount of memory in MB the step needs in order to run at
            all

        gpus : int, optional
            the number of GPUs the step would ideally use, as a total for
            the step rather than a count per task.  A step uses no GPUs
            unless it says otherwise

        min_gpus : int, optional
            the number of GPUs the step requires, again as a total

        gpus_per_task : int, optional
            the number of GPUs per task the step would ideally use

            .. deprecated:: 1.1.0
                Use ``gpus`` instead

        min_gpus_per_task : int, optional
            the number of GPUs per task the step requires

            .. deprecated:: 1.1.0
                Use ``min_gpus`` instead

        cached : bool, optional
            Whether to get all of the outputs for the step from the database of
            cached outputs for this component

        run_as_subprocess : bool
            Whether to run this step as a subprocess, rather than just running
            it directly from the task.  It is useful to run a step as a
            subprocess if there is not a good way to redirect output to a log
            file (e.g. if the step calls external code that, in turn, calls
            additional subprocesses).
        """
        self.name = name
        self.component = component
        if subdir is not None:
            self.subdir = subdir
        elif indir is not None:
            self.subdir = os.path.join(indir, name)
        else:
            self.subdir = name

        self.cpus_per_task = cpus_per_task
        self.min_cpus_per_task = min_cpus_per_task
        self.ntasks = ntasks
        self.min_tasks = min_tasks
        self._cores = cores
        self._min_cores = min_cores
        self._may_span_nodes = may_span_nodes
        self.openmp_threads = openmp_threads
        self.gpus_per_task = gpus_per_task
        self.min_gpus_per_task = min_gpus_per_task
        self._gpus = gpus
        self._min_gpus = min_gpus
        _warn_if_gpus_per_task(gpus_per_task, min_gpus_per_task)
        self.memory = memory
        self.min_memory = min_memory
        self.memory_budget = None
        # the cores a declared memory figure was declared for, which is what
        # scales it for a step that hands out work and is given fewer cores
        self._memory_cores = self.cores if memory is not None else None
        self.placement = None
        self.residents = None
        self.reserved_memory = None

        self.path = os.path.join(self.component.name, self.subdir)

        self.run_as_subprocess = run_as_subprocess

        self.has_shared_config = False

        self.config = PolarisConfigParser()
        self.config_filename = ''

        # child steps (or tasks) will add to these
        self.input_data = list()
        self.inputs = list()
        self.outputs = list()
        self.args = None
        self.dependencies = dict()
        self.is_dependency = False
        self.tasks = dict()

        # these will be set later during setup, dummy placeholders for now
        self.work_dir = ''
        self.base_work_dir = ''
        # may be set during setup if there is a baseline for comparison
        self.baseline_dir = None
        self.validate_vars = dict()
        self.properties_to_check = list()
        self.property_check_results = list()
        self.baseline_diff_summary = dict()
        self.cf_check = False
        self.cf_check_files = list()
        self.cf_check_results = list()
        self.setup_complete = False

        # these will be set before running the step, dummy placeholders for now
        self.logger = logging.getLogger('dummy')
        self.log_filename = None

        # output caching
        self.cached = cached
        self.default_cached = False

    def __getstate__(self):
        """
        Get the state to pickle, leaving out ``tasks``

        ``tasks`` is a back-reference that lets setup add a step to, and
        remove it from, the tasks that use it, and nothing reads it once
        setup is over.  A step shared between tasks links all of them, so
        pickling it made each step's pickle a copy of every task built at
        setup.  A step that has run also holds the unpickled copies of its
        dependencies, so in ``polaris serial`` each pickle held the copies
        before it as well, and pickles grew with every task that ran.

        Returns
        -------
        state : dict
            The attributes to pickle
        """
        state = dict(self.__dict__)
        state.pop('tasks', None)
        return state

    def __setstate__(self, state):
        """
        Restore a pickled step, giving it an empty ``tasks`` so that it can
        still be added to a task

        Parameters
        ----------
        state : dict
            The unpickled attributes
        """
        self.__dict__.update(state)
        if 'tasks' not in state:
            self.tasks = dict()

    @property
    def cores(self):
        """
        int : the number of cores this step needs, in total

        A non-MPI step says this directly, because it has no meaningful
        number of ranks and expressing its cores through MPI-shaped fields
        is how a Python step ends up being told it has three nodes' worth.
        An MPI step says ranks and cores per rank, and this is their
        product.
        """
        if self._cores is not None:
            return self._cores
        return self.cpus_per_task * self.ntasks

    @cores.setter
    def cores(self, value):
        self._cores = value

    @property
    def min_cores(self):
        """
        int : the number of cores this step needs in order to run at all
        """
        if self._min_cores is not None:
            return self._min_cores
        return self.min_cpus_per_task * self.min_tasks

    @min_cores.setter
    def min_cores(self, value):
        self._min_cores = value

    @property
    def may_span_nodes(self):
        """
        bool : whether this step's cores and GPUs may come from several nodes

        Defaults to whether the step has more than one MPI task, since a
        launcher spreading ranks reaches other nodes, or hands out work,
        since its pieces are forked on whichever nodes its cores are on.
        """
        if self._may_span_nodes is not None:
            return self._may_span_nodes
        if self.hands_out_work:
            return True
        return self.ntasks is not None and self.ntasks > 1

    @may_span_nodes.setter
    def may_span_nodes(self, value):
        self._may_span_nodes = value

    @property
    def hands_out_work(self):
        """
        bool : whether this step runs by handing out pieces of its work

        A step says so by overriding :py:meth:`run_pieces`, which is then
        called in place of :py:meth:`run`.
        """
        return type(self).run_pieces is not Step.run_pieces

    @property
    def gpus(self):
        """
        int : the number of GPUs this step needs, in total

        A total rather than a count per task, because a per-task count does
        not confine a step to those GPUs when steps run at the same time.
        Falls back to the deprecated ``gpus_per_task`` when a step has not
        been updated to say what it needs as a total.
        """
        if self._gpus is not None:
            return self._gpus
        if self.gpus_per_task and self.ntasks:
            return self.gpus_per_task * self.ntasks
        return 0

    @gpus.setter
    def gpus(self, value):
        self._gpus = value

    @property
    def min_gpus(self):
        """
        int : the number of GPUs this step requires, in total
        """
        if self._min_gpus is not None:
            return self._min_gpus
        if self.min_gpus_per_task and self.min_tasks:
            return self.min_gpus_per_task * self.min_tasks
        return 0

    @min_gpus.setter
    def min_gpus(self, value):
        self._min_gpus = value

    def set_resources(
        self,
        cpus_per_task=None,
        min_cpus_per_task=None,
        ntasks=None,
        min_tasks=None,
        cores=None,
        min_cores=None,
        may_span_nodes=None,
        openmp_threads=None,
        memory=None,
        min_memory=None,
        gpus=None,
        min_gpus=None,
        gpus_per_task=None,
        min_gpus_per_task=None,
    ):
        """
        Update the resources for the subtask.  This can be done within init,
        ``setup()`` or ``runtime_setup()`` of this step, or init,
        ``configure()`` or ``run()`` for the task that this step belongs
        to.

        Parameters
        ----------
        cpus_per_task : int, optional
            the number of cores per task the step would ideally use.  If
            fewer cores per node are available on the system, the step will
            run on all available cores as long as this is not below
            ``min_cpus_per_task``

        min_cpus_per_task : int, optional
            the number of cores per task the step requires.  If the system
            has fewer than this number of cores per node, the step will fail

        ntasks : int, optional
            the number of tasks the step would ideally use.  If too few
            cores are available on the system to accommodate the number of
            tasks and the number of cores per task, the step will run on
            fewer tasks as long as as this is not below ``min_tasks``

        min_tasks : int, optional
            the number of tasks the step requires.  If the system has too
            few cores to accommodate the number of tasks and cores per task,
            the step will fail

        cores : int, optional
            the number of cores the step needs in total

        min_cores : int, optional
            the number of cores the step needs in order to run at all

        may_span_nodes : bool, optional
            whether the step's cores and GPUs may be drawn from more than
            one node

        openmp_threads : int, optional
            the number of OpenMP threads to use

        memory : int, optional
            the amount of memory in MB the step would ideally be given

        min_memory : int, optional
            the amount of memory in MB the step needs in order to run at
            all

        gpus : int, optional
            the number of GPUs the step would ideally use, as a total for
            the step rather than a count per task

        min_gpus : int, optional
            the number of GPUs the step requires, again as a total

        gpus_per_task : int, optional
            the number of GPUs per task the step would ideally use

            .. deprecated:: 1.1.0
                Use ``gpus`` instead

        min_gpus_per_task : int, optional
            the number of GPUs per task the step requires

            .. deprecated:: 1.1.0
                Use ``min_gpus`` instead
        """
        _warn_if_gpus_per_task(gpus_per_task, min_gpus_per_task)
        if cpus_per_task is not None:
            self.cpus_per_task = cpus_per_task
        if min_cpus_per_task is not None:
            self.min_cpus_per_task = min_cpus_per_task
        if ntasks is not None:
            self.ntasks = ntasks
        if min_tasks is not None:
            self.min_tasks = min_tasks
        if cores is not None:
            self.cores = cores
        if min_cores is not None:
            self.min_cores = min_cores
        if may_span_nodes is not None:
            self.may_span_nodes = may_span_nodes
        if openmp_threads is not None:
            self.openmp_threads = openmp_threads
        if gpus is not None:
            self.gpus = gpus
        if min_gpus is not None:
            self.min_gpus = min_gpus
        if gpus_per_task is not None:
            self.gpus_per_task = gpus_per_task
        if min_gpus_per_task is not None:
            self.min_gpus_per_task = min_gpus_per_task
        if memory is not None:
            self.memory = memory
        if min_memory is not None:
            self.min_memory = min_memory
        if memory is not None:
            # the figure is for the cores the step has once this call has
            # set them, so that a later change to the cores alone keeps what
            # one piece of a step that hands out work needs
            self._memory_cores = self.cores

    def memory_for_cores(self, cores):
        """
        The memory a step that declared a figure needs on a number of cores

        A step that hands out work runs one piece per core, so what it holds
        at once grows and shrinks with its cores: its declared figure is
        for the cores it had when it declared it, and on fewer it needs that
        many pieces' worth, rounded up.  Any other step's figure is for the
        step as a whole and does not change with its cores.

        Parameters
        ----------
        cores : int
            The cores the step would be given

        Returns
        -------
        memory : int or None
            The memory in MB, or ``None`` if the step declared none
        """
        if self.memory is None:
            return None
        declared_cores = getattr(self, '_memory_cores', None)
        if not self.hands_out_work or not declared_cores:
            return self.memory
        return -(-self.memory * cores // declared_cores)

    def constrain_resources(self, available_resources):
        """
        Constrain ``cpus_per_task`` and ``ntasks`` based on the number of
        cores available to this step

        Parameters
        ----------
        available_resources : dict
            A dictionary containing available resources (cores, tasks, nodes
            and cores_per_node)
        """
        # read what the step asked for before anything below changes it.
        # GPUs are constrained in proportion to the tasks that survive, and
        # the proportion is the one the step declared, not whatever is left
        # after the cores have already been taken into account.
        declared_ntasks = self.ntasks
        declared_gpus = self.gpus

        mpi_allowed = available_resources['mpi_allowed']
        if not mpi_allowed and self.ntasks > 1:
            raise ValueError(
                'You are trying to run an MPI job on a login node.\n'
                'Please switch to a compute node.'
            )

        if self.hands_out_work:
            self._check_handing_out_work(declared_gpus)

        self._constrain_cores(available_resources)
        # GPUs before memory, because running out of GPUs can cut the task
        # count again and the memory budget has to describe the cores the
        # step ends up with.  Budgeting first would hand a step memory for
        # tasks it no longer has, and break the very thing the default is
        # chosen for -- that a memory budget stays exactly proportional to
        # cores, so packing on either comes out the same.
        self._constrain_gpus(
            available_resources, declared_ntasks, declared_gpus
        )
        self._constrain_memory(available_resources)

    def _check_handing_out_work(self, declared_gpus):
        """
        Refuse what a step that hands out work cannot also do.

        Its pieces are forked rather than launched, so a command, which is
        launched, would be a second way of running the same step.  GPUs are
        refused until handing out GPU work has been tested on the machines
        that have them, since a child given no GPUs on PALS can see every
        device on its node.
        """
        if self.args is not None:
            raise ValueError(
                f'Step {self.name} hands out work, so it cannot also have a '
                f'command to launch.'
            )
        if declared_gpus > 0:
            raise ValueError(
                f'Step {self.name} hands out work and asks for '
                f'{declared_gpus} GPUs, which is not supported yet.'
            )

    def _constrain_cores(self, available_resources):
        """
        Constrain a step's cores to what it can be given.

        Two bounds apply and they are different questions. One process
        cannot be given cores on a node it is not running on, so
        ``cpus_per_task`` is always held to a node. Whether the *step* may
        draw its cores from several nodes is the step's to say, and a step
        that may not is held to a node in total as well.
        """
        available_cores = available_resources['cores']
        cores_per_node = available_resources['cores_per_node']

        self.cpus_per_task = min(
            self.cpus_per_task, min(available_cores, cores_per_node)
        )
        if self.cpus_per_task < self.min_cpus_per_task:
            raise ValueError(
                f'Available cpus_per_task ({self.cpus_per_task}) is below the '
                f'minimum of {self.min_cpus_per_task} for step {self.name}'
            )

        bound = available_cores
        if not self.may_span_nodes:
            bound = min(available_cores, cores_per_node)
            if self.min_cores > cores_per_node:
                # a reduction is not available here: the step has said it
                # cannot run any smaller, and no node is any bigger
                raise ValueError(
                    f'Step {self.name} needs at least {self.min_cores} cores '
                    f'and may not use more than one node, but a node here '
                    f'has {cores_per_node}. If its work can be spread across '
                    f'nodes, set may_span_nodes on the step.'
                )

        if self._cores is not None:
            self.cores = min(self.cores, bound)
            if self.cores < self.min_cores:
                raise ValueError(
                    f'Available cores ({self.cores}) is below the minimum of '
                    f'{self.min_cores} for step {self.name}'
                )
            return

        available_tasks = bound // self.cpus_per_task
        self.ntasks = min(self.ntasks, available_tasks)

        if self.ntasks < self.min_tasks:
            raise ValueError(
                f'Available number of MPI tasks ({self.ntasks}) is below the '
                f'minimum of {self.min_tasks} for step {self.name}'
            )

    def _constrain_memory(self, available_resources):
        """
        Give a step that declared no memory its proportional share of a node.

        Every step uses memory, so unlike GPUs there is no true statement to
        default to and the default has to be an assumption. This one is
        chosen for a property rather than for accuracy: a step's cores times
        the node's memory per core means a run in which every step defaults
        packs on memory exactly as it would have packed on cores, so nothing
        is made worse by memory being accounted for at all. It is rounded
        down so that the total can never exceed what the nodes hold.

        A step that has been measured says what it needs and is scheduled on
        that instead.

        The default lands in ``memory_budget`` and never in ``memory``,
        which stays as the step declared it.  Downstream has to be able to
        tell the two apart: a declared figure may be enforced as a cap,
        because getting it wrong is then immediate and attributable, while
        a defaulted one may not, since capping every step at the
        framework's own guess would make them all carry a measured number
        before they could run.
        """
        cores_per_node = available_resources['cores_per_node']
        memory_per_node = available_resources.get('memory_per_node')

        if self.memory is not None:
            self.memory_budget = self.memory_for_cores(self.cores)
        elif memory_per_node and cores_per_node:
            self.memory_budget = self.cores * memory_per_node // cores_per_node

        if (
            self.memory_budget is not None
            and self.min_memory is not None
            and self.min_memory > self.memory_budget
        ):
            raise ValueError(
                f'Step {self.name} needs at least {self.min_memory} MB of '
                f'memory but has {self.memory_budget} MB.'
            )

    def _constrain_gpus(
        self, available_resources, declared_ntasks, declared_gpus
    ):
        """
        Constrain a step's GPUs, and its tasks, to the GPUs available.

        The step asks for a total, but those GPUs are still spread across its
        tasks, so running fewer tasks means needing fewer GPUs.  What is held
        fixed while scaling down is the proportion the step *declared*: by
        the time this runs, ``ntasks`` may already have been cut back by the
        cores available, and measuring the proportion against that would make
        each surviving task look like it needs more GPUs than it does.
        """
        if declared_gpus <= 0 or not declared_ntasks:
            return

        available_gpus = available_resources.get('gpus')
        if not available_gpus:
            raise ValueError(
                f'Step {self.name} requests {declared_gpus} GPUs but no GPUs '
                f'are available on this machine.'
            )

        gpus_per_node = available_resources.get('gpus_per_node')
        if not self.may_span_nodes and gpus_per_node:
            # a step held to one node has to find its GPUs there too, not
            # its cores on one node and its GPUs on another
            if self.min_gpus > gpus_per_node:
                raise ValueError(
                    f'Step {self.name} needs at least {self.min_gpus} GPUs '
                    f'and may not use more than one node, but a node here '
                    f'has {gpus_per_node}. If its work can be spread across '
                    f'nodes, set may_span_nodes on the step.'
                )
            available_gpus = min(available_gpus, gpus_per_node)

        # a step's GPUs are spread over its tasks, so fewer GPUs means fewer
        # tasks -- but never fewer than one.  A single-task step asking for
        # several GPUs has nothing to scale, and scaling it would take its
        # task count to zero rather than trimming its GPUs.
        available_gpu_tasks = available_gpus * declared_ntasks // declared_gpus
        ntasks = min(self.ntasks, max(available_gpu_tasks, 1))
        # round up, so that scaling down the tasks never scales the GPUs
        # below what the tasks that remain still need
        gpus = -(-declared_gpus * ntasks // declared_ntasks)
        # and however the scaling came out, a step cannot have more GPUs
        # than there are
        self.gpus = min(gpus, available_gpus)
        self.ntasks = ntasks

        if self.gpus < self.min_gpus:
            raise ValueError(
                f'Available GPUs ({self.gpus}) is below the minimum of '
                f'{self.min_gpus} for step {self.name}'
            )

        if self.ntasks < self.min_tasks:
            raise ValueError(
                f'Available number of MPI tasks ({self.ntasks}) is '
                f'below the minimum of {self.min_tasks} for step '
                f'{self.name} after GPU constraints are applied'
            )

    def setup(self):
        """
        Set up the task in the work directory, including downloading any
        dependencies.  The step should override this function to perform setup
        operations such as generating namelist and streams files, adding inputs
        and outputs.
        """
        pass

    def runtime_setup(self):
        """
        Update attributes of the step at runtime before calling the ``run()``
        method.  The most common reason to override this method is to
        determine the number of cores and threads to run with.  It may also
        be useful for performing small (python) tasks such as creating
        graph and partition files before running a parallel command. When
        running with parallel tasks in the future, this method will be called
        for each step in serial before steps are run in task parallel.
        """
        pass

    def run(self):
        """
        Run the step.  Every child class must override this method to perform
        the main work.
        """
        pass

    def run_pieces(self, pieces):
        """
        Run the step by handing out pieces of its work, in place of
        :py:meth:`run`.

        A step that overrides this hands out work.  Its ``cores`` are where
        the pieces run, one piece to a core at a time, and they may come from
        several nodes.  Each piece runs in a child forked for it on the node
        its core is on, so it starts with Polaris imported and none of this
        step's own setup: what it needs has to travel with it, as the rules
        in :ref:`dev-task-parallelism` describe.

        Parameters
        ----------
        pieces : polaris.run.pieces.Pieces
            What hands out the work, as ``pieces.map(function, items)``
        """
        raise NotImplementedError(
            f'Step {self.path} must override run_pieces() to hand out work.'
        )

    def work_path(self, *filenames):
        """
        Get the absolute path to a file or directory in the step's work
        directory

        Steps should use this method (rather than a bare relative filename)
        for any file they open in ``run()``, so that the step does not depend
        on the process working directory being its own work directory.  See
        :ref:`dev-task-parallelism`.

        Parameters
        ----------
        *filenames : str
            One or more path components, relative to the step's work
            directory

        Returns
        -------
        path : str
            The absolute path to the file or directory
        """
        if not self.work_dir:
            raise ValueError(
                f'The work directory of step {self.name} has not been set '
                f'yet, so work_path() cannot be used.'
            )
        return os.path.abspath(os.path.join(self.work_dir, *filenames))

    def add_input_file(
        self,
        filename=None,
        target=None,
        database=None,
        database_component=None,
        url=None,
        work_dir_target=None,
        package=None,
        copy=False,
    ):
        """
        Add an input file to the step (but not necessarily to the MPAS model).
        The file can be local, a symlink to a file that will be created in
        another step, a symlink to a file in one of the databases for files
        cached after download, and/or come from a specified URL.

        Parameters
        ----------
        filename : str, optional
            The relative path of the input file within the step's work
            directory. The default is the file name (without the path) of
            ``target``.

        target : str, optional
            A file that will be the target of a symlink to ``filename``.  If
            ``database`` is not specified, this should be an absolute path or a
            relative path from the step's work directory.  If ``database`` is
            specified, this is a relative path within the database and the name
            of the remote file to download.

        database : str, optional
            The name of a database for caching local files.  This will be a
            subdirectory of the local cache directory for this core.  If
            ``url`` is not provided, the URL for downloading the file will be
            determined by combining the base URL of the data server, the
            relative path for the core, ``database`` and ``target``.

        database_component : {'ocean', 'seaice', 'landice', None}, optional
            The prefix of a database root that the database resides in.  By
            default this is the component name for this step.  The suffix
            ``_database_root`` is appended to this string to determine the
            config option where the database root resides on the local machine.

        url : str, optional
            The URL (including file name) for downloading the file.  This
            option should be set if the file is not in a database on the data
            server. The ``filename``, ``target`` and ``database`` are not
            added to URL even if they are provided.

        work_dir_target : str, optional
            Same as ``target`` but with a path relative to the base work
            directory.  This is useful if it is not easy to determine the
            relative path between the step's work directory and the target.

        package : str or package, optional
            A package within ``polaris`` from which the file should be linked

        copy : bool, optional
            Whether to make a copy of the file, rather than a symlink
        """
        if filename is None:
            if target is None:
                raise ValueError(
                    'At least one of local_name and target are required.'
                )
            filename = os.path.basename(target)

        self.input_data.append(
            dict(
                filename=filename,
                target=target,
                database=database,
                database_component=database_component,
                url=url,
                work_dir_target=work_dir_target,
                package=package,
                copy=copy,
            )
        )

    def add_output_file(
        self,
        filename,
        validate_vars=None,
        check_properties=None,
        check_properties_baseline='init',
        check_properties_time_index_end=-1,
    ):
        """
        Add the output file to the step

        Parameters
        ----------
        filename : str
            The relative path of the output file within the step's work
            directory

        validate_vars : list of str, optional
            A list of variables to validate against a baseline

        check_properties : list of str, optional
            A list of conservation properties to check for this file, e.g.
            ``['mass conservation', 'salt conservation']``.  Any surface
            forcing flux variables present in the file are integrated over
            the duration of the comparison (assuming they are constant in
            time) and used as the expected change in the corresponding
            budget.  Each call adds a single conservation comparison, so
            call this method again (or use
            :py:meth:`add_property_check()`) to check conservation over
            another time interval of the same file.

        check_properties_baseline : {'init'} or int, optional
            The state to compare the conservation properties against, either
            ``'init'`` for the initial condition or a time index in the
            output file

        check_properties_time_index_end : int, optional
            The time index in the output file at the end of the conservation
            comparison
        """
        if filename not in self.outputs:
            self.outputs.append(filename)
        if validate_vars is not None:
            self.validate_vars[filename] = validate_vars
        if check_properties is not None:
            self.add_property_check(
                filename=filename,
                check_properties=check_properties,
                baseline=check_properties_baseline,
                time_index_end=check_properties_time_index_end,
            )

    def add_property_check(
        self,
        filename,
        check_properties,
        baseline='init',
        time_index_end=-1,
    ):
        """
        Add a single conservation comparison for an output file

        Parameters
        ----------
        filename : str
            The relative path of the output file within the step's work
            directory

        check_properties : list of str
            A list of conservation properties to check, e.g.
            ``['mass conservation', 'salt conservation']``

        baseline : {'init'} or int, optional
            The state to compare the conservation properties against, either
            ``'init'`` for the initial condition or a time index in the
            output file

        time_index_end : int, optional
            The time index in the output file at the end of the comparison
        """
        if baseline != 'init' and not isinstance(baseline, int):
            raise ValueError(
                f'Unexpected conservation baseline "{baseline}"; expected '
                "'init' or a time index in the output file"
            )
        self.properties_to_check.append(
            dict(
                filename=filename,
                properties=list(check_properties),
                baseline=baseline,
                time_index_end=time_index_end,
            )
        )

    def add_cf_check(self, filename=None):
        """
        Check an output file for CF compliance after the step runs.  The
        step fails its CF check if the CF checker reports any errors for the
        file.

        Parameters
        ----------
        filename : str, optional
            The relative path of the file within the step's work directory.
            A glob pattern stands for a series of files with the same
            metadata (a time series from one output stream), so only its
            first match is checked, and a pattern with no match is skipped
            as a series that never started.  With no filename, the step is only
            opted into the check, for subclasses that find their output
            files at run time and add them in :py:meth:`check_cf()`.
        """
        self.cf_check = True
        if filename is not None and filename not in self.cf_check_files:
            self.cf_check_files.append(filename)

    def add_dependency(self, step, name=None):
        """
        Add `step` as a dependency of this step (i.e. this step can't run
        until the dependency has finished). A dependency should be used when
        the names of the files produced by the dependency aren't known at setup
        (e.g. because they depend on config options or data read in from
        files). Under other circumstances, a dependency can be established by
        indicating that an output (added with the ``add_output_file()`` method)
        from another step is an input (added with ``add_input_file()``) of this
        step .

        Parameters
        ----------
        step : polaris.Step
            The step that is a dependency

        Adding the same dependency again under the same name does nothing, so
        that a ``get_*_steps()`` helper which wires a dependency outside a step
        constructor is safe to call once per consumer, as shared steps are.
        Adding a *different* step under a name already in use is still an
        error, which is what the ``name`` argument exists to resolve.

        Parameters
        ----------
        step : polaris.Step
            The step that is a dependency

        name : str, optional
            The name of the step used to access it in the ``dependencies``
            dictionary.  By default, it is ``step.name`` but another name may
            be required if 2 dependencies have the same ``step.name``.
        """
        if name is None:
            name = step.name
        if name in self.dependencies:
            if self.dependencies[name] is step:
                # already wired; returning rather than falling through matters
                # because neither add_output_file() nor add_input_file()
                # de-duplicates
                return
            raise ValueError(
                f'A different dependency has already been added as {name!r}.'
            )
        self.dependencies[name] = step
        step.is_dependency = True
        step.add_output_file('step_after_run.pickle')
        filename = f'dependencies/{name}_after_run.pickle'
        target = f'{step.path}/step_after_run.pickle'
        self.add_input_file(filename=filename, work_dir_target=target)

    def check_properties(self):
        """
        Check conservation properties of the output files of this step.
        Subclasses that support property checks should override this method.

        Returns
        -------
        checked : bool
            Whether any properties were checked

        success : bool
            Whether all checked properties were within tolerance
        """
        return False, True

    def check_cf(self):
        """
        Check the files added with :py:meth:`add_cf_check()` for CF
        compliance.  Each file's full report from the checker goes to the
        step's logger, and the results are stored in
        ``self.cf_check_results``.  Subclasses that find their output files
        at run time can add to ``self.cf_check_files`` before calling this
        method.

        Returns
        -------
        checked : bool
            Whether any files were checked

        success : bool
            Whether every checked file was free of errors
        """
        if not self.cf_check or not self.cf_check_files:
            return False, True
        filenames = resolve_cf_check_files(self.cf_check_files, self.work_dir)
        if not filenames:
            # every pattern was a series that never started, so there is
            # nothing to report, as opposed to a pass
            self.cf_check_results = []
            return False, True
        results = check_cf_compliance(filenames, self.work_dir)
        self.cf_check_results = results
        logger = self.logger
        success = True
        for result in results:
            logger.info(result['report'])
            success = success and result['passed']
        return True, success

    def validate_baselines(self):
        """
        Compare variables between output files in this step and in the same
        step from a baseline run if one was provided.

        Writes out either a ``baseline_passed.log`` or ``baseline_failed.log``
        file in the work directory depending on whether all variables passed
        the comparison.  The maximum l1, l2 and l_infinity norm differences
        found for each variable are stored in ``self.baseline_diff_summary``
        and written to ``baseline_diff_summary.json`` in the work directory
        so that they can be summarized by the suite runner.

        Returns
        -------
        compared : bool
            Whether a baseline comparison was performed

        success : bool
            Whether the outputs were successfully validated against a baseline
        """
        if self.work_dir is None:
            raise ValueError(
                'The work directory must be set before the step '
                'outputs can be validated against baselines.'
            )
        compared = False
        success = True
        diff_summary: Dict[str, Dict[str, float]] = {}
        if self.baseline_dir is not None:
            failed_vars = []
            for filename, variables in self.validate_vars.items():
                logger = self.logger
                filename = str(filename)

                this_filename = os.path.join(self.work_dir, filename)
                baseline_filename = os.path.join(self.baseline_dir, filename)
                file_diff_summary: Dict[str, Dict[str, float]] = {}
                result = compare_variables(
                    self.component,
                    variables,
                    this_filename,
                    baseline_filename,
                    logger=logger,
                    config=self.config,
                    diff_summary=file_diff_summary,
                )
                success = success and result
                compared = True
                if not result:
                    failed_vars.extend(variables)
                merge_diff_summary(diff_summary, file_diff_summary)

            self.baseline_diff_summary = diff_summary
            if compared:
                results_filename = os.path.join(
                    self.work_dir, 'baseline_diff_summary.json'
                )
                tmp_filename = f'{results_filename}.tmp'
                with open(tmp_filename, 'w') as handle:
                    json.dump(diff_summary, handle, indent=4, default=str)
                    handle.flush()
                    os.fsync(handle.fileno())
                # rename atomically so that readers never see a partial file
                os.replace(tmp_filename, results_filename)

            if compared and success:
                log_filename = os.path.join(
                    self.work_dir, 'baseline_passed.log'
                )
                with open(log_filename, 'w') as result_log_file:
                    result_log_file.write(
                        'All variables passed baseline comparison.\n'
                    )
            elif compared and not success:
                log_filename = os.path.join(
                    self.work_dir, 'baseline_failed.log'
                )
                failed_vars_str = '\n  '.join(failed_vars)
                with open(log_filename, 'w') as result_log_file:
                    result_log_file.write(
                        f'Baseline comparison failed for:.\n '
                        f'{failed_vars_str}\n'
                    )

        return compared, success

    def set_shared_config(self, config, link=None):
        """
        Replace the step's config parser with the shared config parser

        Parameters
        ----------
        config : polaris.config.PolarisConfigParser
            A shared config parser whose ``filepath`` attribute must have been
            set

        link : str, optional
            A link to the shared config file to go in the step's work
            directory. If not provided, the config file itself must be in
            the step's work directory
        """
        self.has_shared_config = True
        self._set_config(config=config, link=link)

    def process_inputs_and_outputs(self):
        """
        Process the inputs to and outputs from a step added with
        :py:meth:`polaris.Step.add_input_file` and
        :py:meth:`polaris.Step.add_output_file`.  This includes downloading
        files, making symlinks, and converting relative paths to absolute
        paths.
        """
        component = self.component.name
        step_dir = self.work_dir
        config = self.config
        base_work_dir = self.base_work_dir

        # process the outputs first because cached outputs will add more inputs
        if self.cached:
            # forget about the inputs -- we won't used them, but we will add
            # the cached outputs as inputs
            self.input_data = list()
            if len(self.outputs) == 0:
                raise ValueError(
                    f'Step {self.path} is marked as cached but has no '
                    'output files to get from the cache database'
                )
            for output in self.outputs:
                filename = os.path.join(self.path, output)
                if filename not in self.component.cached_files:
                    raise ValueError(
                        f'The file {filename} has not been added '
                        f'to the cache database'
                    )
                target = self.component.cached_files[filename]
                self.add_input_file(
                    filename=output, target=target, database='polaris_cache'
                )

        # a cached step's outputs are not checked, so it needs no tables
        if self.cf_check and not self.cached:
            add_cf_tables(self)

        inputs = []
        databases_with_downloads = set()
        for entry in self.input_data:
            input_file, database_subdirs = Step._process_input(
                entry, config, base_work_dir, component, step_dir
            )
            if database_subdirs is not None:
                databases_with_downloads.update(database_subdirs)
            inputs.append(input_file)
        self.inputs = inputs

        if len(databases_with_downloads) > 0 and config.has_option(
            'e3sm_unified', 'group'
        ):
            group = config.get('e3sm_unified', 'group')
            update_permissions(
                databases_with_downloads, group, group_writable=True
            )

        # inputs are already absolute paths, convert outputs to absolute paths
        self.outputs = [
            os.path.abspath(os.path.join(step_dir, filename))
            for filename in self.outputs
        ]

    def _set_config(self, config, link=None):
        """
        Replace the step's config parser with the shared config parser

        Parameters
        ----------
        config : polaris.config.PolarisConfigParser
            A shared config parser whose ``filepath`` attribute must have been
            set

        link : str, optional
            A link to the shared config file to go in the step's work
            directory. If not provided, the config file itself must be in
            the step's work directory
        """
        self.component.add_config(config)

        self.config = config
        if link is None:
            directory, basename = os.path.split(config.filepath)
            if directory != os.path.join(self.component.name, self.subdir):
                raise ValueError(
                    'No link parameter was provided but the '
                    "config file is not in this step's work "
                    'directory.'
                )
            self.config_filename = basename
        else:
            self.config_filename = link

    @staticmethod
    def _process_input(entry, config, base_work_dir, component, step_dir):
        database_subdirs = None
        filename = entry['filename']
        target = entry['target']
        database = entry['database']
        database_component = entry['database_component']
        url = entry['url']
        work_dir_target = entry['work_dir_target']
        package = entry['package']
        copy = entry['copy']

        if package is not None:
            if target is None:
                target = filename
            resource = imp_res.files(package).joinpath(target)
            with imp_res.as_file(resource) as resource_path:
                target = str(resource_path)

        if work_dir_target is not None:
            target = os.path.join(base_work_dir, work_dir_target)

        if target is not None:
            download_target = target
        else:
            download_target = filename

        download_path = None

        if database is not None:
            # we're downloading a file to a cache of a database (if it's
            # not already there.
            if database_component is None:
                database_component = component

            if url is None:
                base_url = config.get('download', 'server_base_url')
                url = f'{base_url}/{database_component}/{database}/{target}'

            database_root = config.get('paths', 'database_root')
            download_path = os.path.join(
                database_root, database_component, database, download_target
            )
            if not os.path.exists(download_path):
                database_subdirs = {
                    database_root,
                    os.path.join(database_root, database_component),
                    os.path.join(database_root, database_component, database),
                }
        elif url is not None:
            download_path = download_target

        if url is not None:
            download_target = download(url, download_path, config)
            if target is not None:
                # this is the absolute path that we presumably want
                target = download_target

        if target is not None:
            filepath = os.path.join(step_dir, filename)
            dirname = os.path.dirname(filepath)
            if copy:
                shutil.copy(target, filepath)
            else:
                try:
                    os.makedirs(dirname)
                except FileExistsError:
                    pass
                symlink(target, filepath)
            input_file = os.path.join(dirname, target)
        else:
            input_file = os.path.join(step_dir, filename)

        input_file = os.path.abspath(input_file)

        return input_file, database_subdirs


def _warn_if_gpus_per_task(gpus_per_task, min_gpus_per_task):
    """Warn that a per-task GPU count is on its way out."""
    if not gpus_per_task and not min_gpus_per_task:
        return
    warnings.warn(
        'gpus_per_task and min_gpus_per_task are deprecated. Use gpus and '
        'min_gpus, which say how many GPUs the step needs in total. A '
        'per-task count does not confine a step to those GPUs when steps '
        'run at the same time.',
        DeprecationWarning,
        stacklevel=3,
    )
