import os

from polaris import Task
from polaris.e3sm.init.inputdata import set_creation_date
from polaris.tasks.e3sm.init.component_inputs.models import check_ocean_model
from polaris.tasks.e3sm.init.component_inputs.steps import (
    CONFIG_FILENAME,
    component_inputs_subdir,
    get_component_inputs_config,
    get_component_inputs_steps,
)
from polaris.tasks.ocean.realistic_global.init.steps import (
    get_configured_hydrography,
)
from polaris.tasks.ocean.realistic_global.models import replace_steps


class ComponentInputsTask(Task):
    """
    A task for staging the E3SM component input files for one mesh.
    """

    def __init__(self, component, mesh_name, target, model=None):
        base_subdir = component_inputs_subdir(mesh_name)
        if model is None:
            name = f'{mesh_name}_component_inputs_{target}'
            subdir = os.path.join(base_subdir, 'tasks', target)
        else:
            name = f'{mesh_name}_component_inputs_{model}_{target}'
            subdir = os.path.join(base_subdir, 'tasks', model, target)
        super().__init__(component=component, name=name, subdir=subdir)
        self.mesh_name = mesh_name
        self.target = target
        self.model = model
        self.hydrography = 'woa23'

        steps, config = get_component_inputs_steps(
            mesh_name=mesh_name,
            target=target,
            model=model,
            hydrography=self.hydrography,
        )
        self.set_shared_config(config, link=CONFIG_FILENAME)
        self._steps = steps

        for symlink, step in steps.items():
            self.add_step(step, symlink=symlink)

    def configure(self):
        """
        Check the ocean model, swap to the direct CFSR initial-state chain if
        configured, and fill in the creation dates.
        """
        super().configure()
        if self.model is not None:
            hydrography = get_configured_hydrography(
                self.config, self.hydrography
            )
            if hydrography != self.hydrography:
                prior_config = self.config
                steps, new_config = get_component_inputs_steps(
                    mesh_name=self.mesh_name,
                    target=self.target,
                    model=self.model,
                    hydrography=hydrography,
                )
                new_config.prepend(prior_config)
                new_config.combine()
                replace_steps(self, self._steps, steps)
                self.set_shared_config(new_config, link=CONFIG_FILENAME)
                self._steps = steps
                self.hydrography = hydrography

        neutral_config = get_component_inputs_config(self.mesh_name)
        mesh_date = set_creation_date(
            self.config,
            'component_inputs',
            recorded_in=neutral_config.filepath,
        )
        if self.model is None:
            return

        check_ocean_model(self.model)
        neutral_config.set('component_inputs', 'creation_date', mesh_date)
        set_creation_date(
            self.config, 'component_inputs', option='ocean_creation_date'
        )
