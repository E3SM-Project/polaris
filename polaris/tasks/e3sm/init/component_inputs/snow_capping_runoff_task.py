import os

from polaris.e3sm.init.assemble import AssembleStep
from polaris.e3sm.init.inputdata import get_creation_date, set_creation_date
from polaris.task import Task
from polaris.tasks.e3sm.init.component_inputs import names
from polaris.tasks.e3sm.init.component_inputs.snow_capping_runoff_map import (
    MAP_FILENAME,
    SnowCappingRunoffMapStep,
)

#: The config section with the map's options, including the mesh it is for
SECTION = 'snow_capping_runoff_map'

#: The config file with the map's options
CONFIG_FILENAME = 'snow_capping_runoff_map.cfg'

#: The README staged at the top of the assembled tree
README_FILENAME = 'README_snow_capping_runoff_map'


class SnowCappingRunoffMapTask(Task):
    """
    A task for the snow-capping runoff map of an existing unified mesh.

    The mesh and its MOSART parameter file are read from an inputdata
    directory named in ``[snow_capping_runoff_map]``, so the task works for
    meshes that are already released, which cannot be rebuilt bit for bit,
    and for meshes in a machine's own inputdata that are not public yet.
    Since a user config file says which mesh, there is one task, not one per
    mesh.
    """

    def __init__(self, component):
        """
        Create the task.

        Parameters
        ----------
        component : polaris.Component
            The component the task belongs to.
        """
        super().__init__(
            component=component,
            name='component_inputs_snow_capping_runoff_map',
            subdir=os.path.join('component_inputs', 'snow_capping_runoff_map'),
        )
        self.config.add_from_package(__package__, CONFIG_FILENAME)

        map_step = SnowCappingRunoffMapStep(
            component=component,
            subdir=os.path.join(self.subdir, 'map'),
            name='map',
        )
        self.add_step(map_step)
        self.add_step(
            SnowCappingRunoffMapAssembleStep(
                component=component,
                subdir=os.path.join(self.subdir, 'assemble'),
                map_step=map_step,
            )
        )

    def configure(self):
        """
        Fill in the map's creation date, so a re-run keeps the staged name.
        """
        super().configure()
        set_creation_date(self.config, SECTION)


class SnowCappingRunoffMapAssembleStep(AssembleStep):
    """
    A step for staging the snow-capping runoff map in the inputdata layout,
    where E3SM's ``ROF2OCN_ICE_RMAPNAME`` can point to it.
    """

    def __init__(self, component, subdir, map_step):
        """
        Create a new step.

        Parameters
        ----------
        component : polaris.Component
            The component the step belongs to.

        subdir : str
            The subdirectory for the step.

        map_step : polaris.tasks.e3sm.init.component_inputs.snow_capping_runoff_map.SnowCappingRunoffMapStep
            The step that builds the map.
        """  # noqa: E501
        super().__init__(
            component=component,
            name='assemble',
            subdir=subdir,
            readme_package=__package__,
            readme_filename=README_FILENAME,
        )
        self.add_input_file(
            filename=MAP_FILENAME,
            work_dir_target=os.path.join(map_step.path, MAP_FILENAME),
        )

    def run(self):
        """
        Stage the map under the mesh's short name and the creation date.
        """
        super().run()
        short_name = self.config.get(SECTION, 'mesh_short_name').strip()
        creation_date = get_creation_date(self.config, SECTION)
        self.stage(
            MAP_FILENAME,
            names.snow_capping_runoff_map_path(short_name, creation_date),
        )
