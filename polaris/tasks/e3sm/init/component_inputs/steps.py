import os
from functools import partial

from polaris.config import PolarisConfigParser
from polaris.mesh.spherical.unified import UNIFIED_MESH_NAMES
from polaris.step import Step
from polaris.tasks.e3sm.init import e3sm_init
from polaris.tasks.e3sm.init.component_inputs.assemble import (
    ComponentInputsAssembleStep,
    target_products,
)
from polaris.tasks.e3sm.init.component_inputs.base_mesh import BaseMeshStep
from polaris.tasks.e3sm.init.component_inputs.moc_masks import (
    MESH_FILENAME as MOC_MESH_FILENAME,
)
from polaris.tasks.e3sm.init.component_inputs.moc_masks import MocMasksStep
from polaris.tasks.e3sm.init.component_inputs.ocean_graph_partition import (
    OceanGraphPartitionStep,
)
from polaris.tasks.e3sm.init.component_inputs.ocean_initial_condition import (
    OceanInitialConditionStep,
)
from polaris.tasks.e3sm.init.component_inputs.ocean_mesh import OceanMeshStep
from polaris.tasks.e3sm.init.component_inputs.omega_initial_condition import (
    OmegaInitialConditionStep,
)
from polaris.tasks.e3sm.init.component_inputs.scrip import ScripStep
from polaris.tasks.e3sm.init.component_inputs.seaice_graph_partition import (
    SeaiceGraphPartitionStep,
)
from polaris.tasks.e3sm.init.component_inputs.seaice_initial_condition import (
    SeaiceInitialConditionStep,
)
from polaris.tasks.e3sm.init.component_inputs.seaice_mesh import SeaiceMeshStep
from polaris.tasks.e3sm.init.component_inputs.seaice_partition_map import (
    SeaicePartitionMapStep,
)
from polaris.tasks.e3sm.init.topo.cull.steps import get_cull_topo_steps
from polaris.tasks.mesh.spherical.feature_masks.moc import MOC_MASK_GROUP
from polaris.tasks.ocean import ocean
from polaris.tasks.ocean.realistic_global.dynamic_adjustment.steps import (
    get_realistic_dynamic_adjustment_steps,
)
from polaris.tasks.ocean.realistic_global.init.steps import (
    HYDROGRAPHY_SOURCES,
    get_realistic_init_steps,
)
from polaris.tasks.ocean.realistic_global.models import model_subdir

CONFIG_FILENAME = 'component_inputs.cfg'
CONFIG_PACKAGE = 'polaris.tasks.e3sm.init.component_inputs'


def get_component_inputs_steps(
    mesh_name, target='all', model=None, hydrography='woa23'
):
    """
    Get shared steps for staging E3SM component input files for one mesh.
    """
    if hydrography not in HYDROGRAPHY_SOURCES:
        raise ValueError(
            f'Unknown hydrography {hydrography!r}; expected one of '
            f'{", ".join(HYDROGRAPHY_SOURCES)}.'
        )
    products = target_products(target, model)
    component = e3sm_init
    cull_steps, _ = get_cull_topo_steps(mesh_name=mesh_name, include_viz=False)
    base_mesh_step = cull_steps['base_mesh']
    cull_mesh_step = cull_steps['cull_mesh']

    base_subdir = component_inputs_subdir(mesh_name)
    config = get_component_inputs_config(mesh_name)

    steps: dict[str, Step] = dict(cull_steps)
    with_maps = mesh_name in UNIFIED_MESH_NAMES

    base_mesh = component.get_or_create_shared_step(
        step_cls=BaseMeshStep,
        subdir=os.path.join(base_subdir, 'base_mesh'),
        config=config,
        config_filename=CONFIG_FILENAME,
        base_mesh_step=base_mesh_step,
        cull_mesh_step=cull_mesh_step,
        with_maps=with_maps,
    )
    steps['staged_base_mesh'] = base_mesh

    scrip = component.get_or_create_shared_step(
        step_cls=ScripStep,
        subdir=os.path.join(base_subdir, 'scrip'),
        config=config,
        config_filename=CONFIG_FILENAME,
        cull_mesh_step=cull_mesh_step,
    )
    steps['scrip'] = scrip

    if model is None:
        assemble_subdir = os.path.join(base_subdir, 'assemble', target)
        task_config = config
    else:
        hydro_base = (
            base_subdir
            if hydrography == 'woa23'
            else os.path.join(base_subdir, 'cfsr')
        )
        model_config = get_component_inputs_config(
            mesh_name, model=model, hydrography=hydrography
        )
        _add_ocean_steps(
            steps=steps,
            config=config,
            model_config=model_config,
            base_subdir=base_subdir,
            hydro_base=hydro_base,
            mesh_name=mesh_name,
            cull_mesh_step=cull_mesh_step,
            model=model,
            hydrography=hydrography,
        )
        assemble_subdir = os.path.join(
            model_subdir(hydro_base, model), 'assemble', target
        )
        task_config = model_config
    if 'seaice_initial_condition' in products:
        _add_seaice_steps(
            steps=steps,
            config=config,
            base_subdir=base_subdir,
            cull_mesh_step=cull_mesh_step,
        )

    assemble = component.get_or_create_shared_step(
        step_cls=ComponentInputsAssembleStep,
        subdir=assemble_subdir,
        config=task_config,
        config_filename=CONFIG_FILENAME,
        target=target,
        model=model,
        product_steps=steps,
        cull_mesh_step=cull_mesh_step,
    )
    steps[f'assemble_{target}'] = assemble

    return steps, task_config


def _add_seaice_steps(steps, config, base_subdir, cull_mesh_step):
    seaice_mesh = e3sm_init.get_or_create_shared_step(
        step_cls=SeaiceMeshStep,
        subdir=os.path.join(base_subdir, 'seaice_mesh'),
        config=config,
        config_filename=CONFIG_FILENAME,
        cull_mesh_step=cull_mesh_step,
    )
    steps['seaice_mesh'] = seaice_mesh

    seaice_initial_condition = e3sm_init.get_or_create_shared_step(
        step_cls=SeaiceInitialConditionStep,
        subdir=os.path.join(base_subdir, 'seaice_initial_condition'),
        config=config,
        config_filename=CONFIG_FILENAME,
        cull_mesh_step=cull_mesh_step,
    )
    steps['seaice_initial_condition'] = seaice_initial_condition

    seaice_partition_map = e3sm_init.get_or_create_shared_step(
        step_cls=SeaicePartitionMapStep,
        subdir=os.path.join(base_subdir, 'seaice_partition_map'),
        config=config,
        config_filename=CONFIG_FILENAME,
        seaice_mesh_step=seaice_mesh,
    )
    steps['seaice_partition_map'] = seaice_partition_map

    seaice_graph_partition = e3sm_init.get_or_create_shared_step(
        step_cls=SeaiceGraphPartitionStep,
        subdir=os.path.join(base_subdir, 'seaice_graph_partition'),
        config=config,
        config_filename=CONFIG_FILENAME,
        seaice_mesh_step=seaice_mesh,
        partition_map_step=seaice_partition_map,
    )
    steps['seaice_graph_partition'] = seaice_graph_partition


def _add_ocean_steps(
    steps,
    config,
    model_config,
    base_subdir,
    hydro_base,
    mesh_name,
    cull_mesh_step,
    model,
    hydrography,
):
    model_dir = model_subdir(hydro_base, model)
    if hydrography == 'cfsr':
        upstream_steps, _ = get_realistic_init_steps(
            component=ocean,
            mesh_name=mesh_name,
            include_viz=False,
            model=model,
            hydrography='cfsr',
        )
        steps.update(upstream_steps)
        forward_step = None
        check_step = None
        restart_out = None
    else:
        upstream_steps, _, stages = get_realistic_dynamic_adjustment_steps(
            component=ocean,
            mesh_name=mesh_name,
            include_viz=False,
            model=model,
        )
        steps.update(upstream_steps)
        final_stage = stages[-1]
        forward_step = upstream_steps[final_stage.name]
        check_step = upstream_steps[f'{final_stage.name}_check']
        restart_out = (
            final_stage.restart_files(model)[1]
            if model == 'omega'
            else final_stage.restart_out
        )

    if model == 'omega':
        steps['ocean_initial_condition'] = e3sm_init.get_or_create_shared_step(
            step_cls=OmegaInitialConditionStep,
            subdir=os.path.join(model_dir, 'ocean_initial_condition'),
            config=model_config,
            config_filename=CONFIG_FILENAME,
            init_step=upstream_steps['initial_state'],
            forward_step=forward_step,
            check_step=check_step,
            extinction_step=upstream_steps['remap_shortwave_extinction'],
            restart_filename=restart_out,
        )
        return

    steps['ocean_mesh'] = e3sm_init.get_or_create_shared_step(
        step_cls=OceanMeshStep,
        subdir=os.path.join(model_dir, 'ocean_mesh'),
        config=model_config,
        config_filename=CONFIG_FILENAME,
        init_step=upstream_steps['initial_state'],
    )

    steps['ocean_initial_condition'] = e3sm_init.get_or_create_shared_step(
        step_cls=OceanInitialConditionStep,
        subdir=os.path.join(model_dir, 'ocean_initial_condition'),
        config=model_config,
        config_filename=CONFIG_FILENAME,
        forward_step=forward_step,
        check_step=check_step,
        restart_filename=restart_out,
        init_step=upstream_steps['initial_state'],
    )

    steps['ocean_graph_partition'] = e3sm_init.get_or_create_shared_step(
        step_cls=OceanGraphPartitionStep,
        subdir=os.path.join(base_subdir, 'ocean_graph_partition'),
        config=config,
        config_filename=CONFIG_FILENAME,
        cull_mesh_step=cull_mesh_step,
    )

    config.set('feature_masks', 'mesh_name', mesh_name)
    config.set('feature_masks', 'mask_group', MOC_MASK_GROUP)
    config.set('feature_masks', 'mesh_filename', MOC_MESH_FILENAME)

    steps['ocean_moc_masks'] = e3sm_init.get_or_create_shared_step(
        step_cls=MocMasksStep,
        subdir=os.path.join(base_subdir, 'moc_masks'),
        config=config,
        config_filename=CONFIG_FILENAME,
        cull_mesh_step=cull_mesh_step,
        mesh_name=mesh_name,
    )


def component_inputs_subdir(mesh_name):
    """
    The work directory the component-input steps for a mesh live under.
    """
    return os.path.join(mesh_name, 'component_inputs')


def get_component_inputs_config(mesh_name, model=None, hydrography='woa23'):
    """
    Get or create the shared per-mesh config for the component-input steps.
    """
    subdir = component_inputs_subdir(mesh_name)
    if hydrography != 'woa23':
        subdir = os.path.join(subdir, hydrography)
    if model is not None:
        subdir = model_subdir(subdir, model)
    filepath = os.path.join(e3sm_init.name, subdir, CONFIG_FILENAME)
    return e3sm_init.get_or_create_shared_config(
        filepath=filepath,
        create=partial(_build_config, filepath=filepath, mesh_name=mesh_name),
    )


def _build_config(filepath, mesh_name):
    config = PolarisConfigParser(filepath=filepath)
    config.add_from_package('polaris.remap', 'mapping.cfg')
    config.add_from_package(
        'polaris.tasks.mesh.spherical.feature_masks', 'feature_masks.cfg'
    )
    config.add_from_package(CONFIG_PACKAGE, CONFIG_FILENAME)
    if mesh_name in UNIFIED_MESH_NAMES:
        config.add_from_package(
            'polaris.mesh.spherical.unified', 'unified_mesh.cfg'
        )
        config.add_from_package(
            'polaris.mesh.spherical.unified', f'{mesh_name}.cfg'
        )
    return config
