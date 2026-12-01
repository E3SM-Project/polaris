"""
What is free, what is taken, and what a step may be given.

The pool is what keeps the machine from being oversubscribed.  It hands out
reservations, and for an ordinary step the reservation is also the placement
its launch is given -- but the two are not the same idea, and the difference
matters where they diverge.  Memory is reserved and never placed, because no
launcher acts on it.  The pool's accounting has to cover everything a step
claims whether or not any of it reaches a launcher.

Three rules shape the packing and each of them is a constraint rather than a
total:

**A step that may not span nodes takes everything from one node.** An
allocation with cores free on several nodes and none of them holding enough
cannot start such a step, however much it shows free, and the pool says so
rather than deadlocking or overcommitting. Cores and GPUs come from the same
node: a step needing both must find both together.

**A step that may not span nodes takes them from the node the scheduler is
on.** Such a step does its work in its own process, and the only thing that
can confine that process is the executor, which can only reach the node it
is running on.  This caps Python concurrency at one node's worth of cores,
which is the ceiling Phase C exists to lift.

It is conservative for one case worth naming: an MPI step at width one may
not span by Polaris's default, and its launcher could perfectly well put it
on another node.  Two steps in Polaris are like that today.  The fix is for
such a step to declare ``may_span_nodes=True``, which is what the property
is for, rather than for the pool to guess from the shape of a step.

**A step that hands out work takes any free cores, on the fewest nodes
that hold enough.** Its pieces are forked onto those cores by each node's
resident, which binds each child to its own core, so no launcher applies one
node's mask list to every node and the cores need not be the same ids on
each.  Nor does it need the scheduler's node, even when it may not span:
whichever node its cores are on, the resident there forks its pieces.

**A step's memory is charged in proportion to the cores it took on each
node.** A step that declares nothing is budgeted at its proportional share
of a node, so charging it proportionally means a run in which nothing
declares memory packs exactly as it would with no memory accounting at all.
Memory can then only ever remove a schedule that a measured declaration says
would not have fit.
"""

from dataclasses import dataclass, field
from typing import Collection, Dict, List, Optional, Tuple

from mache.parallel import ResourcePlacement

from polaris.run.allocation import NodeResources


@dataclass
class _Node:
    """What one node has left."""

    name: str
    free_cores: List[int]
    free_gpus: List[int]
    free_memory: Optional[int]
    memory: Optional[int]
    resident: List[str] = field(default_factory=list)


@dataclass(frozen=True)
class Reservation:
    """
    What a step was given, and what has to be handed back when it ends.

    Attributes
    ----------
    step_path : str
        The step this belongs to.

    placement : mache.parallel.ResourcePlacement
        Which nodes, cores and GPUs its launch is confined to.

    cores : dict
        The cores taken on each node, so that exactly those go back.

    gpus : dict
        The GPUs taken on each node.

    memory : dict
        The memory in MiB charged against each node.  Nothing acts on this
        but the pool: it is admission control and not a reservation the
        machine will honor.
    """

    step_path: str
    placement: ResourcePlacement
    cores: Dict[str, Tuple[int, ...]]
    gpus: Dict[str, Tuple[int, ...]]
    memory: Dict[str, int]


class ResourcePool:
    """
    The allocation's free resources, and what may be started against them.

    Attributes
    ----------
    local_node : str
        The node the scheduler itself is running on, which is the only one
        it can confine an unlaunched step to.
    """

    def __init__(
        self,
        nodes: List[NodeResources],
        local_node: Optional[str] = None,
        names_gpus: bool = True,
    ):
        """
        Parameters
        ----------
        nodes : list of polaris.run.allocation.NodeResources
            What the allocation holds, as its nodes reported it

        local_node : str, optional
            The node the scheduler is on.  Defaults to the first, which is
            where a batch script runs.

        names_gpus : bool, optional
            Whether a placement names the GPUs it gives.  Not where the
            batch system reserves GPUs by count, since it picks which itself
        """
        self._nodes = [
            _Node(
                name=node.name,
                free_cores=list(node.core_ids),
                free_gpus=list(range(node.gpus)),
                free_memory=node.memory,
                memory=node.memory,
            )
            for node in nodes
        ]
        self._by_name = {node.name: node for node in self._nodes}
        self._held = list(nodes)
        if local_node is None:
            local_node = self._nodes[0].name if self._nodes else ''
        self.local_node = local_node
        self._names_gpus = names_gpus

    def why_impossible(
        self, step, elsewhere: Collection[str] = ()
    ) -> Optional[str]:
        """
        Say why a step could never run here, or ``None`` if it could.

        Asked once per step before anything starts, because a step that can
        never run should stop the run at second one rather than be
        discovered when its turn comes and never arrives.  It is asked
        against an empty copy of the allocation, so the answer is about the
        machine rather than about what happens to be running.

        Parameters
        ----------
        step : polaris.Step
            The step to ask about, with its resources already constrained
            against the whole allocation

        elsewhere : collection of str, optional
            The nodes besides the scheduler's the step may be given, as in
            :py:meth:`reserve`

        Returns
        -------
        reason : str or None
            What it needs that the allocation does not have
        """
        empty = ResourcePool(
            self._held,
            local_node=self.local_node,
            names_gpus=self._names_gpus,
        )
        if empty.reserve(step, elsewhere=elsewhere) is not None:
            return None

        budget = step.memory_budget
        memory = 'no declared memory' if budget is None else f'{budget} MiB'
        if step.may_span_nodes:
            where = 'this allocation'
        elif step.hands_out_work or elsewhere:
            where = (
                'any one node, which is all it may use because it has said '
                'its resources may not span nodes'
            )
        else:
            where = (
                f'node {self.local_node}, which is the only one it may use '
                f'because it has not said its resources may span nodes'
            )
        return (
            f'Step {step.path} needs {step.cores} cores, {step.gpus or 0} '
            f'gpus and {memory}, which {where} cannot provide even with '
            f'nothing else running.'
        )

    def reserve(
        self, step, elsewhere: Collection[str] = ()
    ) -> Optional[Reservation]:
        """
        Give a step what it needs, if what it needs is free right now.

        Parameters
        ----------
        step : polaris.Step
            The step to try to start, with its resources already
            constrained against the whole allocation

        elsewhere : collection of str, optional
            The nodes besides the scheduler's that a step held to one node
            may be given, which are those whose resident could fork it.
            The scheduler's node is still tried first, since a step forked
            there needs nothing more.

        Returns
        -------
        reservation : polaris.run.pool.Reservation or None
            What it was given, or ``None`` if it does not fit yet
        """
        layout = self._fit(step, elsewhere)
        if layout is None:
            return None
        return self._take(step, layout)

    def fits(self, step, elsewhere: Collection[str] = ()) -> bool:
        """
        Whether a step would fit in what is free, without reserving it.

        Parameters
        ----------
        step : polaris.Step
            The step to ask about, with its resources already constrained

        elsewhere : collection of str, optional
            The other nodes it may be forked on, as for :py:meth:`reserve`

        Returns
        -------
        fits : bool
            Whether :py:meth:`reserve` would succeed for it right now
        """
        return self._fit(step, elsewhere) is not None

    def free_cores(
        self, may_span_nodes: bool, elsewhere: Collection[str] = ()
    ) -> int:
        """
        How many cores are free where a step could take them.

        Parameters
        ----------
        may_span_nodes : bool
            Whether the step may take cores from every node, rather than
            only from one

        elsewhere : collection of str, optional
            The nodes besides the scheduler's that a step held to one node
            may be forked on, as for :py:meth:`reserve`

        Returns
        -------
        cores : int
            The number of free cores it could draw on: on every node for a
            step that may span them, and otherwise on the one node, of those
            it may run on, that has the most free
        """
        if may_span_nodes:
            return sum(len(node.free_cores) for node in self._nodes)
        names = {self.local_node, *elsewhere}
        candidates = [
            len(node.free_cores) for node in self._nodes if node.name in names
        ]
        return max(candidates, default=0)

    def release(self, reservation: Reservation) -> None:
        """
        Hand back everything a step was given.

        Parameters
        ----------
        reservation : polaris.run.pool.Reservation
            What the step held
        """
        for name, cores in reservation.cores.items():
            node = self._by_name[name]
            node.free_cores = sorted(node.free_cores + list(cores))
        for name, gpus in reservation.gpus.items():
            node = self._by_name[name]
            node.free_gpus = sorted(node.free_gpus + list(gpus))
        for name, memory in reservation.memory.items():
            node = self._by_name[name]
            if node.free_memory is not None:
                node.free_memory += memory
        for name in reservation.cores:
            resident = self._by_name[name].resident
            if reservation.step_path in resident:
                resident.remove(reservation.step_path)

    @property
    def node_names(self) -> List[str]:
        """The allocation's nodes, by name, in the order it lists them."""
        return [node.name for node in self._nodes]

    def resident(self, node_name: str) -> Tuple[str, ...]:
        """
        The steps on one node right now.

        This is what the report for a step killed by the node is built
        from: the victim is identifiable and the culprit is not, so naming
        the neighbors is the most that can honestly be said.

        Parameters
        ----------
        node_name : str
            The node to ask about

        Returns
        -------
        steps : tuple of str
            The paths of the steps resident on it
        """
        node = self._by_name.get(node_name)
        return () if node is None else tuple(node.resident)

    def _empty_view(self) -> List[_Node]:
        """The nodes as they would be with nothing running."""
        return [
            _Node(
                name=node.name,
                free_cores=list(range(len(node.free_cores))),
                free_gpus=list(range(len(node.free_gpus))),
                free_memory=node.memory,
                memory=node.memory,
            )
            for node in self._nodes
        ]

    def _fit(self, step, elsewhere: Collection[str] = ()):
        """Lay a step out in what is free, or say it does not fit."""
        if step.hands_out_work:
            return self._fit_pieces(step)
        if step.may_span_nodes:
            return self._fit_across_nodes(step)
        layout = self._fit_on_one_node(step)
        if layout is None and elsewhere:
            layout = self._fit_on_another_node(step, elsewhere)
        return layout

    def _fit_on_one_node(self, step):
        """Fit a step that has to take everything from the scheduler's node."""
        node = self._by_name.get(self.local_node)
        if node is None:
            return None
        cores = step.cores
        gpus = step.gpus or 0
        if len(node.free_cores) < cores or len(node.free_gpus) < gpus:
            return None
        charge = step.memory_budget
        if not _memory_fits(node, charge):
            return None
        return [
            (
                node,
                tuple(node.free_cores[:cores]),
                tuple(node.free_gpus[:gpus]),
                charge or 0,
            )
        ]

    def _fit_on_another_node(self, step, elsewhere: Collection[str]):
        """
        Fit a step held to one node on another of the nodes it may use.

        Of the nodes with room, the fullest is taken, so that whole nodes
        stay free for as long as possible for the steps that need them.
        """
        cores = step.cores
        gpus = step.gpus or 0
        charge = step.memory_budget
        fits = [
            node
            for node in self._nodes
            if node.name != self.local_node
            and node.name in elsewhere
            and len(node.free_cores) >= cores
            and len(node.free_gpus) >= gpus
            and _memory_fits(node, charge)
        ]
        if not fits:
            return None
        node = min(fits, key=lambda node: len(node.free_cores))
        return [
            (
                node,
                tuple(node.free_cores[:cores]),
                tuple(node.free_gpus[:gpus]),
                charge or 0,
            )
        ]

    def _fit_pieces(self, step):
        """
        Fit a step that hands out work: any free cores, on the fewest nodes
        that hold enough of them and of memory.

        A step that hands out work runs one piece per core, so its memory is
        spread over its cores evenly, and a node can take only as many of
        them as its free memory holds pieces.  A step whose pieces need more
        memory than a node's cores' share is therefore spread over more
        nodes, with cores left free on each, rather than given cores whose
        memory is not there.  For a step that declared nothing, a core's
        share of memory is a core's share of a node, so it packs on cores
        alone.

        The nodes able to take the most are taken first, which is what
        keeps the count of nodes down.  Among nodes that are equally able,
        the scheduler's own node comes last, since a step that has to take
        everything from it can run nowhere else, and a stable sort keeps the
        choice repeatable.
        """
        wanted = step.cores
        budget = step.memory_budget or 0

        def able(node):
            cores = len(node.free_cores)
            if budget and node.free_memory is not None:
                # the pieces whose share of the budget fits in what is free
                cores = min(cores, node.free_memory * wanted // budget)
            return cores

        candidates = sorted(
            self._nodes,
            key=lambda node: (able(node), node.name != self.local_node),
            reverse=True,
        )
        if not step.may_span_nodes:
            candidates = candidates[:1]

        chosen: List[Tuple[_Node, int]] = []
        found = 0
        for node in candidates:
            if found == wanted:
                break
            take = min(able(node), wanted - found)
            if take > 0:
                chosen.append((node, take))
                found += take
        if found < wanted:
            return None

        layout = []
        charged = 0
        for index, (node, take) in enumerate(chosen):
            if index == len(chosen) - 1:
                charge = budget - charged
            else:
                charge = budget * take // wanted
            charged += charge
            if not _memory_fits(node, charge if step.memory_budget else None):
                return None
            layout.append((node, tuple(node.free_cores[:take]), (), charge))
        return layout

    def _fit_across_nodes(self, step):
        """
        Fit a step whose launcher spreads it over several nodes.

        The launchers distribute tasks evenly over the nodes they are given,
        so the nodes have to be able to serve that distribution rather than
        merely to add up: the cores a node provides are the cores of the
        tasks that land on it.  The fewest nodes that can do it is the
        answer, so that a step does not spread further than it must.
        """
        for count in range(1, len(self._nodes) + 1):
            layout = self._fit_on_n_nodes(step, count)
            if layout is not None:
                return layout
        return None

    def _fit_on_n_nodes(self, step, count):
        """Try to lay a step out over exactly ``count`` nodes."""
        total_cores = step.cores
        gpus = step.gpus or 0
        ntasks = max(step.ntasks or 1, 1)
        cpus_per_task = max(step.cpus_per_task or 1, 1)

        if ntasks > 1:
            # ranks fill each node in turn, and a node's cores are the cores
            # of the ranks that land on it
            # the launchers *balance* tasks over the nodes they are
            # given, they do not fill each one in turn and leave the
            # remainder on the last.  Getting this wrong under-reserves on
            # the nodes that end up with more tasks than the model expected:
            # 800 tasks over 13 nodes is seven nodes of 62 and six of 61,
            # where filling in turn would say twelve of 62 and one of 56.
            # Measured on Chrysalis, where the last node was reserved 56
            # cores and Slurm put 61 tasks on it, and the placement check
            # reported a launch allowed more cores than it was given.
            #
            # It only shows when the tasks do not divide evenly by the
            # nodes, which is why 192 over 3 and 320 over 5 never did.
            base, extra = divmod(ntasks, count)
            wanted = [
                (base + (1 if index < extra else 0)) * cpus_per_task
                for index in range(count)
            ]
            wanted = [cores for cores in wanted if cores > 0]
        else:
            # one process, so there are no ranks to spread; its cores are
            # divided as evenly as they go
            per_node = -(-total_cores // count)
            wanted = []
            left = total_cores
            for _ in range(count):
                take = min(per_node, left)
                if take > 0:
                    wanted.append(take)
                left -= take
        if sum(wanted) != total_cores:
            return None

        # GPUs are spread over the nodes the way the ranks are, so a node
        # with one rank fewer is given one GPU fewer when there is one per
        # rank
        gpus_by_node = _balance(gpus, len(wanted))
        gpus_per_node = gpus_by_node[0] if gpus_by_node else 0
        chosen = self._choose_nodes(wanted, gpus_per_node)
        if chosen is None:
            return None

        gpu_ids = self._shared_gpu_ids(chosen, gpus_per_node)
        if gpu_ids is None:
            return None

        return self._charge_memory(
            step,
            chosen,
            wanted,
            [gpu_ids[:count] for count in gpus_by_node],
            total_cores,
        )

    def _choose_nodes(self, wanted, gpus_per_node):
        """Pick nodes that can serve each rank group, in pool order."""
        chosen: List[_Node] = []
        for node in self._nodes:
            if len(chosen) == len(wanted):
                break
            cores_here = wanted[len(chosen)]
            if len(node.free_cores) < cores_here:
                continue
            if len(node.free_gpus) < gpus_per_node:
                continue
            chosen.append(node)
        return chosen if len(chosen) == len(wanted) else None

    def _shared_gpu_ids(self, chosen, gpus_per_node):
        """
        The GPU indices to use, which are the same on every node.

        The indices are node-local, and PALS -- the launcher that needs them
        named -- applies one node's binding list to every node, as it does
        the CPU list.  So a launch spanning nodes has to use the same ones on
        each, and a node with fewer ranks uses the front of the same list.
        """
        if gpus_per_node == 0:
            return ()
        shared = set(chosen[0].free_gpus)
        for node in chosen[1:]:
            shared &= set(node.free_gpus)
        if len(shared) < gpus_per_node:
            return None
        return tuple(sorted(shared)[:gpus_per_node])

    def _charge_memory(
        self, step, chosen, wanted, gpu_ids_by_node, total_cores
    ):
        """
        Charge each node in proportion to the cores taken on it.

        Rounding goes to the last node so that the charges add up to the
        budget exactly rather than to a little less than it.

        A step on several nodes takes the *same* core numbers on each of
        them.  That is not tidiness, it is the only thing a launcher can
        express: Slurm's ``--cpu-bind=mask_cpu`` assigns masks by a task's
        index *on its own node* and reuses the list on every node, so the
        first node's masks are what every node applies.  Give two nodes
        different core sets and the second one silently runs on the first
        one's cores -- measured on Chrysalis, where three launches of
        omega_pr did exactly that and every one of them succeeded while the
        pool believed cores were free that were not.

        Taking a prefix of one shared ordering also serves the uneven case,
        where a node with fewer ranks needs fewer cores: its set is then the
        front of the same list, which is what the launcher would apply to it
        anyway.
        """
        budget = step.memory_budget or 0
        shared = _shared_cores(chosen) if len(chosen) > 1 else None
        layout = []
        charged = 0
        for index, node in enumerate(chosen):
            cores_here = wanted[index]
            available = node.free_cores if shared is None else shared
            if len(available) < cores_here:
                # the nodes are free enough separately but do not have these
                # cores free in common; another moment may do
                return None
            if index == len(chosen) - 1:
                charge = budget - charged
            else:
                charge = budget * cores_here // total_cores
            charged += charge
            if not _memory_fits(node, charge if step.memory_budget else None):
                return None
            layout.append(
                (
                    node,
                    tuple(available[:cores_here]),
                    gpu_ids_by_node[index],
                    charge,
                )
            )
        return layout

    def _take(self, step, layout) -> Reservation:
        """Remove what a layout uses from the pool and describe it."""
        cores: Dict[str, Tuple[int, ...]] = {}
        gpus: Dict[str, Tuple[int, ...]] = {}
        memory: Dict[str, int] = {}
        for node, node_cores, node_gpus, charge in layout:
            node.free_cores = [
                core for core in node.free_cores if core not in node_cores
            ]
            node.free_gpus = [
                gpu for gpu in node.free_gpus if gpu not in node_gpus
            ]
            if node.free_memory is not None:
                node.free_memory -= charge
            node.resident.append(step.path)
            cores[node.name] = node_cores
            gpus[node.name] = node_gpus
            memory[node.name] = charge

        names = tuple(node.name for node, _, _, _ in layout)
        # the device indices are named one set per node, which PALS, where
        # nothing assigns GPUs, needs: a launch it was not told about sees
        # every device on its nodes.  Measured on Aurora, where a 25 km
        # Omega step on two nodes was refused before mache could name its
        # GPUs per node.  Where the batch system assigns GPUs they are left
        # unnamed: it picks its own, and the placement check would hold a
        # step to the pool's.  On Frontier, omega_pr reported two one-node
        # steps in one run and four in the next that had four devices but
        # not the pool's four: 4-7 where it had counted 0-3, for one.
        total_gpus = step.gpus or 0
        gpu_ids = (
            tuple(node_gpus for _, _, node_gpus, _ in layout)
            if total_gpus > 0 and self._names_gpus
            else None
        )
        placement = ResourcePlacement(
            nodes=tuple(name for name in names if name != ''),
            cores=tuple(node_cores for _, node_cores, _, _ in layout),
            gpus=total_gpus,
            gpu_ids=gpu_ids,
        )
        return Reservation(
            step_path=step.path,
            placement=placement,
            cores=cores,
            gpus=gpus,
            memory=memory,
        )


def _balance(total: int, count: int) -> List[int]:
    """Divide ``total`` over ``count`` as the launchers balance ranks."""
    if count <= 0:
        return []
    base, extra = divmod(total, count)
    return [base + (1 if index < extra else 0) for index in range(count)]


def _shared_cores(chosen: List[_Node]) -> List[int]:
    """The cores free on every one of these nodes, in a stable order."""
    common = set(chosen[0].free_cores)
    for node in chosen[1:]:
        common &= set(node.free_cores)
    return sorted(common)


def _memory_fits(node: _Node, charge: Optional[int]) -> bool:
    """Whether a node can carry this much more memory."""
    if charge is None or node.free_memory is None:
        # a machine that has not said how much memory a node holds cannot
        # have memory accounted for, and packs on cores as it always did
        return True
    return charge <= node.free_memory
