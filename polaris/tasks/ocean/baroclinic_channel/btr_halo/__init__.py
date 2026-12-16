from polaris import Task as Task
from polaris.ocean.model import omega_runs_on_gpus
from polaris.tasks.ocean.baroclinic_channel.forward import Forward as Forward
from polaris.tasks.ocean.baroclinic_channel.validate import (
    Validate as Validate,
)


class BtrHalo(Task):
    """
    A baroclinic channel barotropic halo task, which makes sure Omega's
    split-explicit time stepper produces identical results when the
    barotropic decomposition has the same halo width as the 3D
    decomposition and when its halo is wider.

    Attributes
    ----------
    btr_halo_factors : list of int
        The ``BarotropicHaloWidth`` of each forward run as a multiple of the
        3D decomposition's ``HaloWidth``
    """

    btr_halo_factors = [1, 3]

    def __init__(self, component, resolution, indir, init):
        """
        Create the task

        Parameters
        ----------
        component : polaris.tasks.ocean.Ocean
            The ocean component that this task belongs to

        resolution : float
            The resolution of the task in km

        indir : str
            The directory the task is in, to which ``name`` will be appended

        init : polaris.tasks.ocean.baroclinic_channel.init.Init
            A shared step for creating the initial state
        """

        super().__init__(component=component, name='btr_halo', indir=indir)

        self.add_step(init, symlink='init')

        subdirs = list()
        for btr_halo_factor in self.btr_halo_factors:
            name = f'btr_halo{btr_halo_factor}x'
            self.add_step(
                Forward(
                    component=component,
                    init=init,
                    name=name,
                    indir=self.subdir,
                    ntasks=4,
                    min_tasks=4,
                    openmp_threads=1,
                    resolution=resolution,
                    run_time_steps=3,
                    graph_target=f'{init.path}/culled_graph.info',
                    btr_halo_factor=btr_halo_factor,
                )
            )
            subdirs.append(name)
        self.add_step(
            Validate(
                component=component, step_subdirs=subdirs, indir=self.subdir
            )
        )

    def configure(self):
        """
        Leave the task out for MPAS-Ocean, which has no barotropic
        decomposition, and run each step on 2 GPUs when Omega runs on GPUs
        """
        super().configure()
        if self.config.get('ocean', 'model') != 'omega':
            self.skip_reason = (
                'only Omega has a separate barotropic decomposition'
            )
        elif omega_runs_on_gpus(self.config, self.component):
            for name, step in self.steps.items():
                if name.startswith('btr_halo'):
                    step.ntasks = 2
                    step.min_tasks = 2
