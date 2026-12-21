import os

import pytest

from polaris.config import PolarisConfigParser
from polaris.tasks.e3sm.init import e3sm_init
from polaris.tasks.e3sm.init.component_inputs import names
from polaris.tasks.e3sm.init.component_inputs.snow_capping_runoff_map import (
    GLACIER_FILENAME,
    LAND_SCRIP_FILENAME,
    MAP_FILENAME,
    MOSART_FILENAME,
    OCEAN_MESH_FILENAME,
    inputdata_inputs,
)
from polaris.tasks.e3sm.init.component_inputs.snow_capping_runoff_task import (
    SECTION,
    SnowCappingRunoffMapTask,
)

INPUTDATA = '/machine/inputdata'


def _config(**options):
    """
    The map's default options for u04, with the machine's inputdata, plus
    any options given.
    """
    config = PolarisConfigParser()
    config.add_from_package(
        'polaris.tasks.e3sm.init.component_inputs',
        'snow_capping_runoff_map.cfg',
    )
    config.set('inputdata', 'base_path', INPUTDATA)
    config.set(SECTION, 'mesh_short_name', 'u04-oi6to18-lr12p5')
    config.set(SECTION, 'mesh_creation_date', '20261020')
    config.set(
        SECTION,
        'mosart_parameter_file',
        'rof/mosart/MOSART_u04-oi6to18-lr12p5.nc',
    )
    for option, value in options.items():
        config.set(SECTION, option, value)
    return config


def test_the_grids_are_named_for_each_half_of_the_short_name():
    assert names.land_grid_name('u04-oi6to18-lr12p5') == 'u04-lr12p5'
    assert names.ocean_grid_name('u04-oi6to18-lr12p5') == 'u04-oi6to18'


def test_a_mesh_without_land_has_no_land_grid():
    with pytest.raises(ValueError, match='no land part'):
        names.land_grid_name('u03-oi240')


def test_the_map_is_staged_beside_todays_runoff_maps():
    assert names.snow_capping_runoff_map_path(
        'u01-oi6to18-lr6to10', '20261214'
    ) == (
        'inputdata/cpl/cpl6/map_u01-lr6to10_to_u01-oi6to18_snowcap.20261214.nc'
    )


def test_the_inputs_default_to_the_staged_mesh_files():
    config = _config()
    inputs = inputdata_inputs(config)
    mesh_dir = f'{INPUTDATA}/share/meshes/mpas/unified/u04'
    assert inputs == {
        OCEAN_MESH_FILENAME: (
            f'{mesh_dir}/u04-oi6to18-lr12p5.ocean.20261020.nc'
        ),
        LAND_SCRIP_FILENAME: (
            f'{mesh_dir}/u04-oi6to18-lr12p5.land.scrip.20261020.nc'
        ),
        MOSART_FILENAME: (
            f'{INPUTDATA}/rof/mosart/MOSART_u04-oi6to18-lr12p5.nc'
        ),
        GLACIER_FILENAME: os.path.join(
            INPUTDATA, config.get(SECTION, 'glacier_file')
        ),
    }


def test_a_file_staged_elsewhere_can_be_named():
    ocean_mesh = 'ocn/mpas-o/u01-oi6to18/mpaso.u01-oi6to18.20260825.nc'
    land_scrip = '/elsewhere/land.scrip.nc'
    inputs = inputdata_inputs(
        _config(ocean_mesh_file=ocean_mesh, land_scrip_file=land_scrip)
    )
    assert inputs[OCEAN_MESH_FILENAME] == os.path.join(INPUTDATA, ocean_mesh)
    assert inputs[LAND_SCRIP_FILENAME] == land_scrip


def test_an_inputdata_dir_replaces_the_machines():
    inputs = inputdata_inputs(_config(inputdata_dir='/my/inputdata'))
    assert all(path.startswith('/my/inputdata/') for path in inputs.values())


@pytest.mark.parametrize(
    'option',
    ['mesh_short_name', 'mesh_creation_date', 'mosart_parameter_file'],
)
def test_the_required_options_must_be_set(option):
    with pytest.raises(ValueError, match=option):
        inputdata_inputs(_config(**{option: ''}))


def test_without_machine_inputdata_the_dir_must_be_set():
    config = _config()
    config.set('inputdata', 'base_path', '')
    with pytest.raises(ValueError, match='inputdata_dir'):
        inputdata_inputs(config)


def test_the_task_builds_the_map_and_then_stages_it():
    task = SnowCappingRunoffMapTask(component=e3sm_init)
    assert task.subdir == os.path.join(
        'component_inputs', 'snow_capping_runoff_map'
    )
    assert list(task.steps) == ['map', 'assemble']
    map_path = task.steps['map'].path
    assert any(
        entry['work_dir_target'] == os.path.join(map_path, MAP_FILENAME)
        for entry in task.steps['assemble'].input_data
    )
