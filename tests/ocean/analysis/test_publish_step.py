import json
import logging
import os
import stat

import pytest
from PIL import Image

from polaris.analysis.manifest import FRAGMENT_FILENAME
from polaris.analysis.publish import (
    MERGED_FILENAME,
    PLOTS_DIRNAME,
    PROVENANCE_DIRNAME,
)
from polaris.analysis.site import GALLERIES_DIRNAME, INDEX_FILENAME
from polaris.analysis.thumbnail import THUMBNAILS_DIRNAME
from polaris.tasks.ocean import Ocean
from polaris.tasks.ocean.analysis import add_analysis_tasks
from tests.analysis.test_publish import write_plot
from tests.ocean.analysis.test_analysis_tasks import (
    PRODUCT_TASK_SUBDIRS,
    TASK_SUBDIRS,
)

PUBLISH_SUBDIR = 'analysis/publish'


def _make_component(climatology=(1, 10), time_series=(1, 10)):
    """The analysis tasks, set up for years 1 to 10 of both ranges"""
    component = Ocean()
    add_analysis_tasks(component)
    _set_range(component, 'ocean_analysis_climatology', *climatology)
    _set_range(component, 'ocean_analysis_time_series', *time_series)
    _configure(component, TASK_SUBDIRS)
    return component


def _site_path(tmp_path, ts='0001-0010', climo='0001-0010'):
    """Where an analysis of the given ranges is published"""
    return str(tmp_path / 'output' / f'ts_{ts}_climo_{climo}')


def _publish_step(component):
    return component.tasks[PUBLISH_SUBDIR].steps['publish']


def _product_steps(component):
    """Every step of the other tasks that makes products, in suite order"""
    steps = {}
    for task_subdir in PRODUCT_TASK_SUBDIRS:
        for step in component.tasks[task_subdir].steps.values():
            if step.makes_products:
                steps[step.subdir] = step
    return steps


def _configure(component, order):
    """Configure the tasks in the order given, as a set would in any order"""
    for task_subdir in order:
        component.tasks[task_subdir].configure()


def _set_range(component, section, start_year, end_year):
    config = component.tasks[PUBLISH_SUBDIR].config
    config.set(section, 'start_year', str(start_year), user=True)
    config.set(section, 'end_year', str(end_year), user=True)


def test_the_publish_step_depends_on_every_step_that_makes_products():
    component = _make_component()
    step = _publish_step(component)

    products = _product_steps(component)
    assert len(products) > 1
    assert [dep.subdir for dep in step.dependencies.values()] == list(products)
    # the dependency's name is its work directory, so two ranges of one
    # product do not collide
    assert 'analysis_global_stats_0001-0010' in step.dependencies


def test_every_fragment_is_a_declared_input():
    """Declared, so Polaris checks it is there and names it if it is not."""
    component = _make_component()
    step = _publish_step(component)

    declared = {
        entry['filename']: entry['work_dir_target']
        for entry in step.input_data
        if entry['filename'].startswith('fragments/')
    }
    assert step.fragment_filenames == list(declared)
    assert len(declared) == len(_product_steps(component))
    for subdir, product in _product_steps(component).items():
        name = subdir.replace('/', '_')
        assert (
            declared[f'fragments/{name}.json']
            == f'{product.path}/{FRAGMENT_FILENAME}'
        )


def test_the_climatology_is_not_a_dependency():
    """It makes what the maps are plotted from, and publishes nothing."""
    component = _make_component()
    step = _publish_step(component)

    subdirs = [dep.subdir for dep in step.dependencies.values()]
    assert 'analysis/climatology/0001-0010' not in subdirs
    climatology = component.tasks['analysis/climatology_maps'].steps[
        'climatology'
    ]
    assert not climatology.makes_products


@pytest.mark.parametrize('order', ['publish first', 'publish last'])
def test_the_dependencies_are_the_steps_that_are_set_up(order):
    """Tasks are configured in an arbitrary order, so this cannot depend on
    it: Polaris checks that a dependency is a step object that was set up,
    and a task discards its steps and builds new ones every time it is
    configured."""
    component = _make_component()
    _set_range(component, 'ocean_analysis_climatology', 21, 40)
    _set_range(component, 'ocean_analysis_time_series', 1, 60)

    subdirs = TASK_SUBDIRS
    if order == 'publish first':
        subdirs = [PUBLISH_SUBDIR] + PRODUCT_TASK_SUBDIRS
    _configure(component, subdirs)

    products = _product_steps(component)
    dependencies = _publish_step(component).dependencies
    assert [dep.subdir for dep in dependencies.values()] == list(products)
    for dependency in dependencies.values():
        # the same object, not one that merely names the same directory
        assert dependency is products[dependency.subdir]
    assert 'analysis/global_stats/0001-0060' in products


def test_a_dependency_is_asked_for_one_pickle_however_often_it_rebuilds():
    component = _make_component()
    _configure(component, TASK_SUBDIRS)
    _configure(component, TASK_SUBDIRS)

    for step in _product_steps(component).values():
        assert step.outputs.count('step_after_run.pickle') == 1


def _run_product_step(base_work_dir, step, seasons):
    """Run a step the way the runner would, and have it make its products

    The step writes its own fragment: an empty one from ``runtime_setup()``,
    which is what a step with nothing to publish leaves behind, and a product
    at a time after that.
    """
    step.work_dir = os.path.join(base_work_dir, step.path)
    os.makedirs(step.work_dir, exist_ok=True)
    step.runtime_setup()
    for season in seasons:
        plot = f'{step.name}_{season}.png'
        data = f'{step.name}_{season}.nc'
        write_plot(os.path.join(step.work_dir, plot))
        with open(os.path.join(step.work_dir, data), 'w') as out:
            out.write(data)
        step.add_product(
            plot=plot,
            data=data,
            group='climatology_maps',
            gallery=step.name,
            title=f'{step.name}, {season}',
            season=season,
        )


def _ready_to_run(component, tmp_path, plotted, output_path=None):
    """Set the publish step up the way ``polaris setup`` would have

    Every step it depends on runs and writes a fragment; the ones not named
    in ``plotted`` make nothing and write an empty one.  The fragments are
    linked into the step's work directory, since they are declared inputs.
    """
    step = _publish_step(component)
    base_work_dir = str(tmp_path / 'work')
    if output_path is None:
        output_path = str(tmp_path / 'output')
    step.config.set('ocean_analysis', 'output_path', output_path, user=True)
    step.base_work_dir = base_work_dir
    step.work_dir = os.path.join(base_work_dir, step.path)
    step.logger = logging.getLogger('test_publish_step')

    for subdir, product in _product_steps(component).items():
        _run_product_step(base_work_dir, product, plotted.get(subdir, []))

    os.makedirs(os.path.join(step.work_dir, 'fragments'), exist_ok=True)
    for name, dependency in step.dependencies.items():
        os.symlink(
            os.path.join(base_work_dir, dependency.path, FRAGMENT_FILENAME),
            os.path.join(step.work_dir, 'fragments', f'{name}.json'),
        )
    return step


def test_the_step_publishes_the_fragments_of_the_steps_it_depends_on(
    tmp_path,
):
    component = _make_component()
    site_path = _site_path(tmp_path)
    # every other step ran and wrote an empty fragment, which is not an error
    step = _ready_to_run(
        component, tmp_path, {'analysis/moc/0001-0010': ['ANN']}
    )

    step.run()

    with open(os.path.join(site_path, MERGED_FILENAME)) as data:
        published = json.load(data)['products']
    assert len(published) == 1
    assert published[0]['plot'] == os.path.join(
        PLOTS_DIRNAME, 'climatology_maps_moc_ANN_0001-0010.png'
    )
    # the thumbnail and the gallery are made from what was published
    assert os.path.exists(os.path.join(site_path, published[0]['thumbnail']))
    assert os.path.exists(os.path.join(site_path, INDEX_FILENAME))
    assert os.listdir(os.path.join(site_path, GALLERIES_DIRNAME)) == [
        'climatology_maps_moc_0001-0010.html'
    ]


def test_the_simulations_omega_config_is_published(tmp_path):
    """The simulation's own configuration is part of what produced the
    results, so every page links to a copy of it."""
    component = _make_component()
    step = _ready_to_run(component, tmp_path, {})
    omega_config = tmp_path / 'run' / 'omega.yml'
    omega_config.parent.mkdir()
    omega_config.write_text('Omega:\n  TimeIntegration: {}\n')
    step.config.set(
        'ocean_analysis',
        'omega_config_filename',
        str(omega_config),
        user=True,
    )

    step.run()

    site_path = step.site_path()
    (stamp,) = os.listdir(os.path.join(site_path, PROVENANCE_DIRNAME))
    published = os.path.join(site_path, PROVENANCE_DIRNAME, stamp)
    assert 'omega.yml' in os.listdir(published)
    with open(os.path.join(site_path, INDEX_FILENAME)) as index:
        text = index.read()
    assert '<dt>simulation config</dt>' in text
    assert f'href="{PROVENANCE_DIRNAME}/{stamp}/omega.yml"' in text


def test_the_step_reads_the_thumbnail_options_from_the_config(tmp_path):
    component = _make_component()
    site_path = _site_path(tmp_path)
    step = _ready_to_run(
        component, tmp_path, {'analysis/moc/0001-0010': ['ANN']}
    )
    config = step.config
    config.set('ocean_analysis', 'thumbnail_size', '40, 40', user=True)
    config.set('ocean_analysis', 'thumbnail_scale', '1', user=True)
    config.set('ocean_analysis', 'thumbnail_format', 'webp', user=True)
    config.set('ocean_analysis', 'thumbnail_quality', '50', user=True)

    step.run()

    thumbnails = os.listdir(os.path.join(site_path, THUMBNAILS_DIRNAME))
    assert thumbnails == ['climatology_maps_moc_ANN_0001-0010.webp']
    with Image.open(
        os.path.join(site_path, THUMBNAILS_DIRNAME, thumbnails[0])
    ) as image:
        # the stand-in plot is larger than the box, so this is the box at
        # the scale asked for rather than the default
        assert max(image.size) == 40


@pytest.mark.parametrize('copy_netcdf', [False, True])
def test_the_step_reads_copy_netcdf_from_the_config(tmp_path, copy_netcdf):
    component = _make_component()
    site_path = _site_path(tmp_path)
    step = _ready_to_run(
        component, tmp_path, {'analysis/moc/0001-0010': ['ANN']}
    )
    step.config.set(
        'ocean_analysis', 'copy_netcdf', str(copy_netcdf), user=True
    )

    step.run()

    names = os.listdir(os.path.join(site_path, PLOTS_DIRNAME))
    assert ('climatology_maps_moc_ANN_0001-0010.nc' in names) == copy_netcdf


def test_a_suite_that_made_nothing_publishes_an_empty_gallery(tmp_path):
    """Every step ran and wrote a fragment, and every one of them is empty.
    This is the state a suite whose steps make nothing yet really reaches: a
    step that wrote no fragment at all stops publish before it runs."""
    component = _make_component()
    site_path = _site_path(tmp_path)
    step = _ready_to_run(component, tmp_path, {})

    step.run()

    with open(os.path.join(site_path, MERGED_FILENAME)) as data:
        assert json.load(data)['products'] == []
    assert os.path.exists(os.path.join(site_path, INDEX_FILENAME))


def test_the_output_path_defaults_to_the_work_directory(tmp_path):
    component = _make_component()
    step = _publish_step(component)
    step.base_work_dir = str(tmp_path)

    assert step.output_path() == os.path.join(str(tmp_path), 'analysis_output')


def test_the_gallery_directory_is_named_as_zppy_names_mpas_analysis():
    """``ts_<years>_climo_<years>``, so the two sit side by side on a web
    portal and read the same way."""
    component = _make_component(climatology=(21, 40), time_series=(1, 60))
    step = _publish_step(component)
    assert step.site_dirname() == 'ts_0001-0060_climo_0021-0040'


def test_another_range_is_published_beside_the_first(tmp_path):
    """Analyzing more of a simulation adds a gallery rather than replacing
    the one already published."""
    output_path = str(tmp_path / 'output')
    first = _ready_to_run(
        _make_component(),
        tmp_path / 'first',
        {'analysis/moc/0001-0010': ['ANN']},
        output_path=output_path,
    )
    first.run()
    second = _ready_to_run(
        _make_component(climatology=(11, 20), time_series=(1, 20)),
        tmp_path / 'second',
        {'analysis/moc/0011-0020': ['ANN']},
        output_path=output_path,
    )
    second.run()

    assert sorted(os.listdir(output_path)) == [
        'ts_0001-0010_climo_0001-0010',
        'ts_0001-0020_climo_0011-0020',
    ]
    for site_path, key in [
        (_site_path(tmp_path), '0001-0010'),
        (_site_path(tmp_path, ts='0001-0020', climo='0011-0020'), '0011-0020'),
    ]:
        with open(os.path.join(site_path, INDEX_FILENAME)) as page:
            assert f'climatology_maps_moc_{key}.html' in page.read()
        assert os.listdir(os.path.join(site_path, PLOTS_DIRNAME)) == [
            f'climatology_maps_moc_ANN_{key}.png'
        ]


def test_what_is_published_can_be_read_by_everyone(tmp_path):
    """A web server reads the tree as nobody in particular, so a umask that
    keeps files private would otherwise leave the portal refusing them."""
    output_path = str(tmp_path / 'www' / 'case' / 'output')
    step = _ready_to_run(
        _make_component(),
        tmp_path,
        {'analysis/moc/0001-0010': ['ANN']},
        output_path=output_path,
    )
    umask = os.umask(0o077)
    try:
        step.run()
    finally:
        os.umask(umask)

    site_path = step.site_path()
    paths = [site_path]
    for root, dirnames, filenames in os.walk(site_path):
        paths.extend(os.path.join(root, name) for name in dirnames)
        paths.extend(os.path.join(root, name) for name in filenames)
    # and every directory the step made on the way to it
    paths.extend([output_path, os.path.dirname(output_path)])
    for path in paths:
        mode = os.stat(path).st_mode
        assert mode & stat.S_IROTH, path
        if os.path.isdir(path):
            assert mode & stat.S_IXOTH, path
    # but not a directory that was there already
    assert not os.stat(str(tmp_path)).st_mode & stat.S_IWOTH
