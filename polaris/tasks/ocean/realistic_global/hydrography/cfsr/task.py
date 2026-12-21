from polaris import Task
from polaris.tasks.ocean.realistic_global.hydrography.cfsr.steps import (
    get_cfsr_steps,
)


class Cfsr(Task):
    """
    A task for building a reusable CFSR/CFSv2 hydrography product.
    """

    def __init__(self, component):
        subdir = 'spherical/realistic_global/hydrography/cfsr'
        super().__init__(component=component, name='cfsr', subdir=subdir)

        steps, config = get_cfsr_steps(
            component=component,
            include_viz=True,
        )
        self.set_shared_config(config)

        for symlink, step in steps.items():
            self.add_step(
                step, symlink=symlink, run_by_default=symlink != 'cfsr_viz'
            )
            if symlink in ('cfsr_prepare', 'cfsr_extrapolate'):
                self.free_running_steps.add(step.subdir)
