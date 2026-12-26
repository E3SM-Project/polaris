from polaris.mesh.base import get_base_mesh_step_names
from polaris.mesh.spherical.unified import UNIFIED_MESH_NAMES
from polaris.tasks.e3sm.init.component_inputs.assemble import OCEAN_PRODUCTS
from polaris.tasks.e3sm.init.component_inputs.task import ComponentInputsTask


def add_component_inputs_tasks(component):
    """
    Add tasks per spherical and unified mesh for staging E3SM component input
    files.
    """
    mesh_names = list(get_base_mesh_step_names()) + list(UNIFIED_MESH_NAMES)
    for mesh_name in mesh_names:
        component.add_task(
            ComponentInputsTask(
                component=component, mesh_name=mesh_name, target='seaice'
            )
        )
        for model in OCEAN_PRODUCTS:
            for target in ['ocean', 'all']:
                component.add_task(
                    ComponentInputsTask(
                        component=component,
                        mesh_name=mesh_name,
                        target=target,
                        model=model,
                    )
                )
