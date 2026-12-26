import os
from functools import partial

from polaris.config import PolarisConfigParser
from polaris.e3sm.init.topo import format_lat_lon_resolution_name
from polaris.step import Step
from polaris.tasks.e3sm.init import e3sm_init
from polaris.tasks.e3sm.init.topo.combine import (
    get_combine_topo_symlinks,
    get_lat_lon_topo_steps,
)
from polaris.tasks.e3sm.init.topo.combine.step import (
    CombineStep as TopoCombineStep,
)

from .extrapolate import ExtrapolateStep
from .prepare import PrepareStep
from .viz import CfsrVizStep


def get_cfsr_steps(component, include_viz=False):
    """
    Get the shared steps for building the reusable CFSR/CFSv2 hydrography
    product.
    """
    subdir = 'spherical/realistic_global/hydrography/cfsr'
    config_filename = 'cfsr.cfg'
    filepath = os.path.join(component.name, subdir, config_filename)
    config = component.get_or_create_shared_config(
        filepath=filepath,
        create=partial(_build_cfsr_config, filepath=filepath),
    )

    topo_steps, _ = get_lat_lon_topo_steps(
        component=e3sm_init, resolution=0.25, include_viz=False
    )
    topo_res_name = format_lat_lon_resolution_name(0.25)
    combine_topo_name = TopoCombineStep.get_name('lat_lon', topo_res_name)
    combine_topo_step = topo_steps[combine_topo_name]
    topo_symlinks = get_combine_topo_symlinks(
        combine_topo_step, 'combine_topo'
    )

    prepare_step = component.get_or_create_shared_step(
        step_cls=PrepareStep,
        subdir=os.path.join(subdir, 'prepare'),
        config=config,
        config_filename=config_filename,
    )

    extrapolate_step = component.get_or_create_shared_step(
        step_cls=ExtrapolateStep,
        subdir=os.path.join(subdir, 'extrapolate'),
        config=config,
        config_filename=config_filename,
        prepare_step=prepare_step,
        combine_topo_step=combine_topo_step,
    )

    steps: dict[str, Step] = dict(topo_symlinks)
    steps['cfsr_prepare'] = prepare_step
    steps['cfsr_extrapolate'] = extrapolate_step

    if include_viz:
        viz_step = component.get_or_create_shared_step(
            step_cls=CfsrVizStep,
            subdir=os.path.join(subdir, 'viz'),
            config=config,
            config_filename=config_filename,
            extrapolate_step=extrapolate_step,
            combine_topo_step=combine_topo_step,
        )
        steps['cfsr_viz'] = viz_step

    return steps, config


def _build_cfsr_config(filepath):
    config = PolarisConfigParser(filepath=filepath)
    config.add_from_package(
        'polaris.tasks.ocean.realistic_global.hydrography.cfsr',
        'cfsr.cfg',
    )
    return config
