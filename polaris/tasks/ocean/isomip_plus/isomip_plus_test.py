from polaris.ocean.ice_shelf import IceShelfTask
from polaris.tasks.ocean.isomip_plus.init import Init


class IsomipPlusTest(IceShelfTask):
    """
    An ISOMIP+ test case

    Attributes
    ----------
    resolution : float
        The horizontal resolution (km) of the test case

    experiment : str
        The ISOMIP+ experiment

    vertical_coordinate : str
            The type of vertical coordinate (``z-star``, ``z-level``, etc.)

    variant : str or None
        The variant of the default task, which adds a level to the task
        path, or None for the default task

    tidal_forcing: bool
        Whether the case has tidal forcing

    thin_film: bool
        Whether a thin film is present under grounded ice, as it is for
        experiments with time-varying geometry
    """

    def __init__(
        self,
        component,
        resdir,
        resolution,
        experiment,
        vertical_coordinate,
        shared_steps,
        config,
        variant=None,
        tidal_forcing=False,
    ):
        """
        Create the test case

        Parameters
        ----------
        component : polaris.Component
            The component the task belongs to

        resdir : str
            The subdirectory in the component for ISOMIP+ experiments of the
            given resolution

        resolution : float
            The horizontal resolution (km) of the test case

        experiment : str
            The ISOMIP+ experiment

        vertical_coordinate : str
            The type of vertical coordinate (``z-star``, ``z-level``, etc.)

        shared_steps : dict
            The shared step for creating a topography mapping file from
            the ISOMIP+ input data to the base mesh

        config : polaris.config.PolarisConfigParser
            A config parser shared by the task and its steps, whose file is
            in the task's work directory

        variant : str, optional
            The variant of the default task, which adds a level to the task
            path

        tidal_forcing: bool, optional
            Whether the run includes a single-period tidal forcing
        """  # noqa: E501
        name = experiment
        if tidal_forcing:
            name = f'tidal_forcing_{name}'

        self.resolution = resolution
        self.experiment = experiment
        self.vertical_coordinate = vertical_coordinate
        self.variant = variant
        self.thin_film = experiment in ['wetting', 'drying']
        self.tidal_forcing = tidal_forcing
        if variant is None:
            subdir = f'{resdir}/{vertical_coordinate}/{name}'
        else:
            subdir = f'{resdir}/{vertical_coordinate}/{variant}/{name}'
        super().__init__(
            component=component,
            min_resolution=resolution,
            name=name,
            subdir=subdir,
        )
        self.set_shared_config(config)

        for symlink, step in shared_steps.items():
            if symlink == 'topo_final':
                continue
            self.add_step(step, symlink=symlink)

        init = Init(
            component=component,
            indir=subdir,
            culled_mesh=shared_steps['topo/cull_mesh'],
            topo=shared_steps['topo_final'],
            experiment=experiment,
            thin_film=self.thin_film,
        )
        init.set_shared_config(config, link='isomip_plus.cfg')
        self.add_step(init)
