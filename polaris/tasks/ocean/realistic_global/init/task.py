from polaris import Task
from polaris.tasks.ocean.realistic_global.models import (
    DEFAULT_MODEL,
    get_configured_model,
    replace_steps,
)

from .steps import (
    CONFIG_FILENAME,
    get_configured_hydrography,
    get_realistic_init_steps,
    init_subdir,
)


class RealisticGlobalInit(Task):
    """
    A task for creating a realistic global ocean initial condition on one
    MPAS mesh for the configured target ocean model and hydrography product.
    """

    def __init__(self, component, mesh_name):
        super().__init__(
            component=component,
            name='realistic_global_init',
            subdir=init_subdir(mesh_name),
        )
        self.mesh_name = mesh_name
        self.model = DEFAULT_MODEL
        self.hydrography = 'woa23'

        steps, config = get_realistic_init_steps(
            component=component,
            mesh_name=mesh_name,
            include_viz=True,
            model=self.model,
            hydrography=self.hydrography,
        )
        self.set_shared_config(config, link=CONFIG_FILENAME)
        self._init_steps = steps

        for symlink, step in steps.items():
            self.add_step(step, symlink=symlink)

    def configure(self):
        """
        Swap in the configured ocean model and hydrography steps.
        """
        super().configure()
        model = get_configured_model(self.config, self.model)
        hydrography = get_configured_hydrography(self.config, self.hydrography)
        if model == self.model and hydrography == self.hydrography:
            return

        steps, _ = get_realistic_init_steps(
            component=self.component,
            mesh_name=self.mesh_name,
            include_viz=True,
            model=model,
            hydrography=hydrography,
        )
        replace_steps(self, self._init_steps, steps)
        self._init_steps = steps
        self.model = model
        self.hydrography = hydrography
