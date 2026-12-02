import json
import logging
import os

from polaris import Component
from polaris.analysis.manifest import FRAGMENT_FILENAME
from polaris.analysis.product_step import ProductStep
from polaris.analysis.publish import (
    MERGED_FILENAME,
    PLOTS_DIRNAME,
    PROVENANCE_DIRNAME,
)
from polaris.analysis.publish_step import USER_CONFIGS_DIRNAME, PublishStep
from polaris.analysis.site import INDEX_FILENAME
from polaris.config import PolarisConfigParser
from tests.analysis.test_publish import write_plot

#: The config section of the stand-in component's analysis
SECTION = 'stand_in_analysis'


class _Plots(ProductStep):
    """A plotting step of a component that is not the ocean"""

    def __init__(self, component):
        super().__init__(component=component, name='plots', subdir='a/plots')


class _Intermediate(ProductStep):
    """A step that only computes what another step plots"""

    makes_products = False

    def __init__(self, component):
        super().__init__(
            component=component, name='intermediate', subdir='a/intermediate'
        )


def _config(tmp_path):
    config = PolarisConfigParser()
    for option, value in [
        ('output_path', str(tmp_path / 'output')),
        ('simulation_name', 'stand-in'),
        ('copy_netcdf', 'True'),
        ('thumbnail_size', '40, 40'),
        ('thumbnail_scale', '1.0'),
        ('thumbnail_format', 'jpeg'),
        ('thumbnail_quality', '75'),
    ]:
        config.set(SECTION, option, value)
    return config


def test_a_product_step_of_any_component_writes_a_fragment(tmp_path):
    """The fragment is a declared output and is written before the step
    runs, whatever component the step belongs to."""
    component = Component(name='stand_in')
    step = _Plots(component)
    assert FRAGMENT_FILENAME in step.outputs

    step.work_dir = str(tmp_path)
    step.runtime_setup()

    with open(tmp_path / FRAGMENT_FILENAME) as fragment:
        assert json.load(fragment)['products'] == []


def test_a_step_that_makes_no_products_declares_no_fragment():
    component = Component(name='stand_in')
    step = _Intermediate(component)

    assert FRAGMENT_FILENAME not in step.outputs


def test_a_publish_step_reads_its_options_from_its_own_section(tmp_path):
    """A component other than the ocean publishes a gallery, with its
    options in a section of its own."""
    component = Component(name='stand_in')
    plots = _Plots(component)
    intermediate = _Intermediate(component)
    publish = PublishStep(
        component=component,
        subdir='a/publish',
        product_steps=[plots, intermediate],
        section=SECTION,
    )
    # only the step that makes products is a dependency
    assert list(publish.dependencies) == ['a_plots']

    config = _config(tmp_path)
    base_work_dir = str(tmp_path / 'work')
    plots.config = config
    plots.work_dir = os.path.join(base_work_dir, plots.path)
    os.makedirs(plots.work_dir)
    plots.runtime_setup()
    write_plot(os.path.join(plots.work_dir, 'field.png'))
    with open(os.path.join(plots.work_dir, 'field.nc'), 'w') as out:
        out.write('field')
    plots.add_product(
        plot='field.png',
        data='field.nc',
        group='maps',
        gallery='field',
        title='A field',
    )

    publish.config = config
    publish.base_work_dir = base_work_dir
    publish.work_dir = os.path.join(base_work_dir, publish.path)
    publish.logger = logging.getLogger('test_product_and_publish_steps')
    os.makedirs(os.path.join(publish.work_dir, 'fragments'))
    os.symlink(
        os.path.join(plots.work_dir, FRAGMENT_FILENAME),
        os.path.join(publish.work_dir, 'fragments', 'a_plots.json'),
    )
    publish.fragment_filenames = [os.path.join('fragments', 'a_plots.json')]

    publish.run()

    output_path = str(tmp_path / 'output')
    assert publish.output_path() == output_path
    with open(os.path.join(output_path, MERGED_FILENAME)) as data:
        published = json.load(data)['products']
    assert len(published) == 1
    names = os.listdir(os.path.join(output_path, PLOTS_DIRNAME))
    assert any(name.endswith('.nc') for name in names)
    assert os.path.exists(os.path.join(output_path, INDEX_FILENAME))


def test_the_config_files_are_published_with_the_gallery(tmp_path):
    """The user's config file is copied at setup, since only setup knows it,
    and published with the combined config and the setup provenance."""
    component = Component(name='stand_in')
    publish = PublishStep(
        component=component,
        subdir='a/publish',
        product_steps=[],
        section=SECTION,
    )

    user_config = tmp_path / 'my_run.cfg'
    user_config.write_text(f'[{SECTION}]\nsimulation_name = my_run\n')
    config = _config(tmp_path)
    config.add_user_config(str(user_config))
    # as setup does for a command-line flag, which records this test module
    # as its source, and that is not a config file to publish
    config.set(SECTION, 'copy_netcdf', 'False', user=True)

    base_work_dir = str(tmp_path / 'work')
    publish.config = config
    publish.base_work_dir = base_work_dir
    publish.work_dir = os.path.join(base_work_dir, publish.path)
    publish.logger = logging.getLogger('test_product_and_publish_steps')
    publish.setup()

    snapshot = os.path.join(publish.work_dir, USER_CONFIGS_DIRNAME)
    assert os.listdir(snapshot) == ['my_run.cfg']
    # the published copy is the one made at setup, not the file as it is
    # when the step runs
    user_config.write_text('# edited after setup\n')

    publish.config_filename = 'publish.cfg'
    with open(publish.work_path('publish.cfg'), 'w') as out:
        out.write('# the combined config\n')
    with open(os.path.join(base_work_dir, 'provenance'), 'w') as out:
        out.write('command: polaris setup\n')

    publish.run()

    output_path = str(tmp_path / 'output')
    (stamp,) = os.listdir(os.path.join(output_path, PROVENANCE_DIRNAME))
    published_path = os.path.join(output_path, PROVENANCE_DIRNAME, stamp)
    assert sorted(os.listdir(published_path)) == [
        'my_run.cfg',
        'provenance.txt',
        'publish.cfg',
    ]
    with open(os.path.join(published_path, 'my_run.cfg')) as published:
        assert 'simulation_name = my_run' in published.read()
    with open(os.path.join(output_path, INDEX_FILENAME)) as index:
        text = index.read()
    for name in ['my_run.cfg', 'provenance.txt', 'publish.cfg']:
        assert f'href="{PROVENANCE_DIRNAME}/{stamp}/{name}"' in text
