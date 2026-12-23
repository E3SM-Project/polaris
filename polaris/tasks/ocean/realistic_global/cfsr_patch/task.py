import os
from functools import partial

from polaris import Task
from polaris.config import PolarisConfigParser
from polaris.e3sm.init.inputdata import set_creation_date

from .step import CfsrPatchStep


class CfsrPatch(Task):
    """
    A task for offline patching of an existing MPAS-Ocean or Omega initial
    condition or restart with CFSR/CFSv2 temperature, salinity, and optional
    SSH.
    """

    def __init__(self, component):
        subdir = 'spherical/realistic_global/cfsr_patch'
        super().__init__(component=component, name='cfsr_patch', subdir=subdir)

        config_filename = 'cfsr_patch.cfg'
        filepath = os.path.join(component.name, subdir, config_filename)
        config = component.get_or_create_shared_config(
            filepath=filepath,
            create=partial(_build_patch_config, filepath=filepath),
        )
        self.set_shared_config(config, link=config_filename)

        patch_step = component.get_or_create_shared_step(
            step_cls=CfsrPatchStep,
            subdir=os.path.join(subdir, 'patch'),
            config=config,
            config_filename=config_filename,
        )
        self.add_step(patch_step)
        self.free_running_steps.add(patch_step.subdir)

    def configure(self):
        """
        Stamp a stable creation date in the work-directory config.
        """
        super().configure()
        set_creation_date(self.config, 'cfsr_patch')


def _build_patch_config(filepath):
    config = PolarisConfigParser(filepath=filepath)
    config.add_from_package(
        'polaris.tasks.ocean.realistic_global.hydrography.cfsr',
        'cfsr.cfg',
    )
    config.add_from_package(
        'polaris.tasks.ocean.realistic_global.cfsr_patch',
        'cfsr_patch.cfg',
    )
    return config
