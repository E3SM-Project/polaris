import os

from polaris.config import PolarisConfigParser
from polaris.step import Step
from polaris.tasks.e3sm.init.topo.cull.steps import get_cull_topo_steps
from polaris.tasks.ocean.realistic_global.forcing.jra55.steps import (
    get_jra55_steps,
)
from polaris.tasks.ocean.realistic_global.forcing.shortwave_extinction.steps import (  # noqa: E501
    get_shortwave_extinction_steps,
)
from polaris.tasks.ocean.realistic_global.hydrography.cfsr.steps import (
    get_cfsr_steps,
)
from polaris.tasks.ocean.realistic_global.hydrography.woa23.steps import (
    get_woa23_steps,
)
from polaris.tasks.ocean.realistic_global.mesh_configs import (
    add_realistic_global_mesh_config,
)
from polaris.tasks.ocean.realistic_global.models import (
    DEFAULT_MODEL,
    model_subdir,
)

from .cfsr_map import CfsrMapStep
from .cull_topo import CullTopoStep
from .forcing import ForcingStep
from .initial_state import InitialStateStep
from .jra55_map import Jra55MapStep
from .pstar_init import RealisticPStarInitStep
from .remap_cfsr import RemapCfsrStep
from .remap_jra55 import RemapJra55Step
from .remap_shortwave_extinction import RemapShortwaveExtinctionStep
from .remap_woa23 import RemapWoa23Step
from .shortwave_extinction_map import ShortwaveExtinctionMapStep
from .viz import VizInitStep
from .woa23_map import Woa23MapStep

CONFIG_FILENAME = 'init.cfg'
HYDROGRAPHY_SOURCES = ('woa23', 'cfsr')


def get_configured_hydrography(
    config: PolarisConfigParser, default: str = 'woa23'
) -> str:
    """
    Read the configured hydrography source (``'woa23'`` or ``'cfsr'``).
    """
    for section in ('component_inputs', 'realistic_global_init'):
        if config.has_option(section, 'hydrography'):
            raw = config.get(section, 'hydrography').strip().lower()
            if raw:
                if raw not in HYDROGRAPHY_SOURCES:
                    raise ValueError(
                        f'Unknown [{section}] hydrography {raw!r}; expected '
                        f'one of {", ".join(HYDROGRAPHY_SOURCES)}.'
                    )
                return raw
    return default


def get_realistic_init_steps(
    component,
    mesh_name,
    include_viz=False,
    model=DEFAULT_MODEL,
    hydrography='woa23',
):
    """
    Get shared steps for the realistic global ocean initialization workflow
    for one MPAS mesh.
    """
    if hydrography not in HYDROGRAPHY_SOURCES:
        raise ValueError(
            f'Unknown hydrography {hydrography!r}; expected one of '
            f'{", ".join(HYDROGRAPHY_SOURCES)}.'
        )
    cull_steps, _ = get_cull_topo_steps(mesh_name=mesh_name, include_viz=False)
    cull_mesh_step = cull_steps['cull_mesh']
    remap_topo_step = cull_steps['remap_smoothed_topo']

    jra55_steps, _ = get_jra55_steps(component=component)
    stress_step = jra55_steps['jra55_stress']

    base_subdir = init_subdir(mesh_name)
    hydro_subdir = (
        base_subdir
        if hydrography == 'woa23'
        else os.path.join(base_subdir, 'cfsr')
    )
    config_filename = CONFIG_FILENAME
    config = _get_init_config(
        component, base_subdir, config_filename, mesh_name
    )
    hydro_config = (
        config
        if hydrography == 'woa23'
        else _get_init_config(
            component, hydro_subdir, config_filename, mesh_name
        )
    )
    model_dir = model_subdir(hydro_subdir, model)
    model_config = _get_init_config(
        component, model_dir, config_filename, mesh_name
    )

    cull_topo_step = component.get_or_create_shared_step(
        step_cls=CullTopoStep,
        subdir=os.path.join(base_subdir, 'cull_topo'),
        config=config,
        config_filename=config_filename,
        remap_topo_step=remap_topo_step,
        cull_mesh_step=cull_mesh_step,
    )

    hydro_steps, map_step, remap_step, remapped_filename, remap_cfsr_step = (
        _build_hydrography_remap_steps(
            component=component,
            mesh_name=mesh_name,
            base_subdir=base_subdir,
            config=hydro_config,
            config_filename=config_filename,
            cull_mesh_step=cull_mesh_step,
            hydrography=hydrography,
        )
    )

    jra55_map_step = component.get_or_create_shared_step(
        step_cls=Jra55MapStep,
        subdir=os.path.join(base_subdir, 'jra55_map'),
        config=config,
        config_filename=config_filename,
        stress_step=stress_step,
        cull_mesh_step=cull_mesh_step,
        mesh_name=mesh_name,
    )

    remap_jra55_step = component.get_or_create_shared_step(
        step_cls=RemapJra55Step,
        subdir=os.path.join(base_subdir, 'remap_jra55'),
        config=config,
        config_filename=config_filename,
        stress_step=stress_step,
        jra55_map_step=jra55_map_step,
        cull_mesh_step=cull_mesh_step,
    )

    extinction_steps, remap_extinction_step = _build_extinction_steps(
        component=component,
        mesh_name=mesh_name,
        base_subdir=base_subdir,
        config=config,
        config_filename=config_filename,
        cull_mesh_step=cull_mesh_step,
        model=model,
    )

    pstar_init_step = component.get_or_create_shared_step(
        step_cls=RealisticPStarInitStep,
        subdir=os.path.join(hydro_subdir, 'pstar_init'),
        config=hydro_config,
        config_filename=config_filename,
        remap_woa23_step=remap_step,
        cull_mesh_step=cull_mesh_step,
        cull_topo_step=cull_topo_step,
        remapped_filename=remapped_filename,
    )

    init_step_kwargs = {
        'pstar_init_step': pstar_init_step,
        'cull_mesh_step': cull_mesh_step,
    }
    if remap_cfsr_step is not None:
        init_step_kwargs['remap_cfsr_step'] = remap_cfsr_step

    init_step = component.get_or_create_shared_step(
        step_cls=InitialStateStep,
        subdir=os.path.join(model_dir, 'initial_state'),
        config=model_config,
        config_filename=config_filename,
        **init_step_kwargs,
    )

    forcing_step = component.get_or_create_shared_step(
        step_cls=ForcingStep,
        subdir=os.path.join(model_dir, 'forcing'),
        config=model_config,
        config_filename=config_filename,
        remap_jra55_step=remap_jra55_step,
    )

    viz_step = component.get_or_create_shared_step(
        step_cls=VizInitStep,
        subdir=os.path.join(model_dir, 'viz'),
        config=model_config,
        config_filename=config_filename,
        init_step=init_step,
        cull_mesh_step=cull_mesh_step,
        remap_jra55_step=remap_jra55_step,
        remap_extinction_step=remap_extinction_step,
    )

    steps: dict[str, Step] = dict(cull_steps)
    steps.update(hydro_steps)
    steps.update(jra55_steps)
    steps[cull_topo_step.name] = cull_topo_step
    steps[map_step.name] = map_step
    steps[remap_step.name] = remap_step
    steps[jra55_map_step.name] = jra55_map_step
    steps[remap_jra55_step.name] = remap_jra55_step
    steps.update(extinction_steps)
    steps[pstar_init_step.name] = pstar_init_step
    steps[init_step.name] = init_step
    steps[forcing_step.name] = forcing_step
    if include_viz:
        steps[viz_step.name] = viz_step
    return steps, config


def init_subdir(mesh_name):
    """
    The work directory the init steps for a mesh live under.
    """
    return f'spherical/realistic_global/{mesh_name}/init'


def _build_hydrography_remap_steps(
    component,
    mesh_name,
    base_subdir,
    config,
    config_filename,
    cull_mesh_step,
    hydrography,
):
    if hydrography == 'cfsr':
        cfsr_steps, _ = get_cfsr_steps(component=component)
        extrapolate_step = cfsr_steps['cfsr_extrapolate']
        map_step = component.get_or_create_shared_step(
            step_cls=CfsrMapStep,
            subdir=os.path.join(base_subdir, 'cfsr_map'),
            config=config,
            config_filename=config_filename,
            extrapolate_step=extrapolate_step,
            cull_mesh_step=cull_mesh_step,
            mesh_name=mesh_name,
        )
        remap_step = component.get_or_create_shared_step(
            step_cls=RemapCfsrStep,
            subdir=os.path.join(base_subdir, 'remap_cfsr'),
            config=config,
            config_filename=config_filename,
            extrapolate_step=extrapolate_step,
            cfsr_map_step=map_step,
        )
        return (
            cfsr_steps,
            map_step,
            remap_step,
            RemapCfsrStep.output_filename,
            remap_step,
        )

    woa23_steps, _ = get_woa23_steps(component=component)
    extrapolate_step = woa23_steps['woa23_extrapolate']
    map_step = component.get_or_create_shared_step(
        step_cls=Woa23MapStep,
        subdir=os.path.join(base_subdir, 'woa23_map'),
        config=config,
        config_filename=config_filename,
        extrapolate_step=extrapolate_step,
        cull_mesh_step=cull_mesh_step,
        mesh_name=mesh_name,
    )
    remap_step = component.get_or_create_shared_step(
        step_cls=RemapWoa23Step,
        subdir=os.path.join(base_subdir, 'remap_woa23'),
        config=config,
        config_filename=config_filename,
        extrapolate_step=extrapolate_step,
        woa23_map_step=map_step,
    )
    return woa23_steps, map_step, remap_step, 'woa23_on_mesh.nc', None


def _build_extinction_steps(
    component,
    mesh_name,
    base_subdir,
    config,
    config_filename,
    cull_mesh_step,
    model,
):
    if model != 'omega':
        return {}, None
    extinction_product_steps, _ = get_shortwave_extinction_steps(
        component=component
    )
    extinction_product_step = extinction_product_steps['extinction_product']
    extinction_map_step = component.get_or_create_shared_step(
        step_cls=ShortwaveExtinctionMapStep,
        subdir=os.path.join(base_subdir, 'shortwave_extinction_map'),
        config=config,
        config_filename=config_filename,
        extinction_step=extinction_product_step,
        cull_mesh_step=cull_mesh_step,
        mesh_name=mesh_name,
    )
    remap_extinction_step = component.get_or_create_shared_step(
        step_cls=RemapShortwaveExtinctionStep,
        subdir=os.path.join(base_subdir, 'remap_shortwave_extinction'),
        config=config,
        config_filename=config_filename,
        extinction_map_step=extinction_map_step,
    )
    extinction_steps: dict[str, Step] = {
        **extinction_product_steps,
        extinction_map_step.name: extinction_map_step,
        remap_extinction_step.name: remap_extinction_step,
    }
    return extinction_steps, remap_extinction_step


def _get_init_config(component, subdir, config_filename, mesh_name):
    filepath = os.path.join(component.name, subdir, config_filename)

    def create():
        config = PolarisConfigParser(filepath=filepath)
        config.add_from_package('polaris.remap', 'mapping.cfg')
        config.add_from_package(
            'polaris.tasks.ocean.realistic_global.init',
            config_filename,
        )
        add_realistic_global_mesh_config(config=config, mesh_name=mesh_name)
        return config

    return component.get_or_create_shared_config(
        filepath=filepath, create=create
    )
