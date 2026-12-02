import grp
import os
import shutil
from datetime import datetime

from mache.permissions import update_permissions

from polaris import Step
from polaris.analysis.manifest import FRAGMENT_FILENAME
from polaris.analysis.publish import publish, publish_provenance
from polaris.analysis.site import generate_site
from polaris.provenance import get_path as get_provenance_path
from polaris.provenance import get_summary

#: The subdirectory the fragments are linked into, one per step
FRAGMENTS_DIRNAME = 'fragments'

#: The subdirectory holding the copies of the user's config files made at
#: setup
USER_CONFIGS_DIRNAME = 'user_configs'


class PublishStep(Step):
    """
    A step that publishes what product steps made and generates the gallery
    over it

    This is the only step that knows how results are presented.  It reads
    each step's manifest fragment, copies the products into the staging
    tree, renders a thumbnail for each plot, writes the merged manifest, and
    generates the site.  Working from the fragments rather than from the
    directory structure is what lets the work be re-chunked later without
    disturbing output paths, links, or the gallery.

    The step never looks for its inputs.  Each fragment is a declared input,
    linked into ``fragments/`` from the step that wrote it, so Polaris checks
    before this step runs that every one of them is there and names the ones
    that are not.  Each of those steps is also declared as a dependency,
    which is what reaches anything knowable only after a step has run and
    what names a step that never ran at all.  Nothing reorders steps, so the
    task has to list this one last.

    Every step that makes products writes a fragment, even when it made
    nothing: an empty product list is what a step with nothing to publish
    writes, and it is what lets the fragment be declared rather than looked
    for.

    The step reads its options from one config section, which holds
    ``output_path``, ``simulation_name``, ``copy_netcdf``,
    ``thumbnail_size``, ``thumbnail_scale``, ``thumbnail_format`` and
    ``thumbnail_quality``.

    Each analysis is published into a directory of its own under
    ``output_path``, named by :py:meth:`site_dirname()`, so that analyzing
    another range of a simulation adds a gallery beside the earlier ones
    rather than replacing them.  The step owns that directory and nothing
    else under ``output_path``: it removes what it no longer publishes from
    there, and makes it readable by everyone so that a web server can serve
    it.

    Every page links to the files that record what produced it: the user's
    config files, the combined config, the setup provenance and whatever a
    subclass adds in :py:meth:`provenance_sources()`.  Each publication puts
    them in a directory of its own in the analysis's directory, so that pages
    an earlier publication left there go on linking to the files that
    produced them.

    Attributes
    ----------
    section : str
        The config section the step's options are in

    fragment_filenames : list of str
        The fragments, as local paths within this step's work directory, in
        the order the steps that wrote them are listed
    """

    def __init__(self, component, subdir, product_steps, section):
        """
        Create the publish step

        Parameters
        ----------
        component : polaris.Component
            The component the step belongs to

        subdir : str
            The subdirectory for the step

        product_steps : list of polaris.analysis.product_step.ProductStep
            The steps whose products are published.  Each that sets
            ``makes_products`` becomes a dependency, and the rest are left
            out.

        section : str
            The config section the step's options are in
        """
        super().__init__(
            component=component,
            name='publish',
            subdir=subdir,
            ntasks=1,
            cpus_per_task=1,
        )
        self.section = section
        self.fragment_filenames: list = []
        for step in product_steps:
            if getattr(step, 'makes_products', False):
                self._add_product_dependency(step)

    def run(self):
        """
        Publish every product the fragments describe and generate the gallery
        """
        section = self.config[self.section]
        output_path = self.output_path()
        site_path = self.site_path()
        created = _make_directories(site_path)

        published, _ = publish(
            fragment_filenames=[
                self.work_path(filename)
                for filename in self.fragment_filenames
            ],
            output_path=site_path,
            logger=self.logger,
            thumbnail_size=tuple(
                self.config.getlist(self.section, 'thumbnail_size', dtype=int)
            ),
            thumbnail_scale=section.getfloat('thumbnail_scale'),
            thumbnail_format=section.get('thumbnail_format'),
            thumbnail_quality=section.getint('thumbnail_quality'),
            copy_data=section.getboolean('copy_netcdf'),
        )

        # one time names the directory the provenance files go in and is the
        # "generated" time on the pages that link to them
        now = datetime.now()
        provenance = get_summary(config=self.config)
        provenance['generated'] = now.isoformat(timespec='seconds')
        provenance_files = publish_provenance(
            sources=_unique_names(self.provenance_sources()),
            output_path=site_path,
            stamp=now.strftime('%Y%m%dT%H%M%S'),
            logger=self.logger,
        )

        generate_site(
            published=published,
            output_path=site_path,
            simulation_name=section.get('simulation_name'),
            provenance=provenance,
            provenance_files=provenance_files,
        )
        self._make_readable(
            site_path=site_path,
            directories=_unique([output_path] + created),
        )
        self.logger.info(f'published to {site_path}')

    def site_dirname(self):
        """
        Get the directory under ``output_path`` this analysis is published
        into

        A subclass names it for whatever distinguishes one analysis of a
        simulation from another, such as the ranges of years it covers.

        Returns
        -------
        dirname : str or None
            The directory, or ``None`` to publish into ``output_path``
            itself
        """
        return None

    def site_path(self):
        """
        Get the directory this analysis is published into

        Returns
        -------
        site_path : str
            :py:meth:`site_dirname()` under :py:meth:`output_path()`
        """
        output_path = self.output_path()
        dirname = self.site_dirname()
        if dirname is None:
            return output_path
        return os.path.join(output_path, dirname)

    def setup(self):
        """
        Keep a copy of the user's config files, which only setup knows about

        At run time the step reads its options back from the combined config
        file, which records which user config file set each option but not
        the file itself.  The copy is what is published, so the pages show
        the file as it was when the analysis was set up.
        """
        snapshot_path = os.path.join(self.work_dir, USER_CONFIGS_DIRNAME)
        if os.path.isdir(snapshot_path):
            shutil.rmtree(snapshot_path)
        os.makedirs(snapshot_path)
        for name, source in _unique_basenames(_user_config_files(self.config)):
            shutil.copyfile(source, os.path.join(snapshot_path, name))

    def provenance_sources(self):
        """
        Get the files that record what produced the results, which every page
        links to

        A subclass adds its own, such as the configuration of the simulation
        that was analyzed, to what this returns.

        Returns
        -------
        sources : list of tuple of str
            Each file as ``(label, source, name)``: how a page labels it,
            where it is, and the name to publish it under.  A file that is
            not on disk is reported and left out when it is published.
        """
        sources = []
        snapshot_path = os.path.join(self.work_dir, USER_CONFIGS_DIRNAME)
        if os.path.isdir(snapshot_path):
            for name in sorted(os.listdir(snapshot_path)):
                sources.append(
                    ('user config', os.path.join(snapshot_path, name), name)
                )
        if self.config_filename:
            # the step's config as it was set up, with the file each option
            # came from
            sources.append(
                (
                    'combined config',
                    self.work_path(self.config_filename),
                    os.path.basename(self.config_filename),
                )
            )
        sources.append(
            (
                'setup provenance',
                get_provenance_path(self.base_work_dir),
                'provenance.txt',
            )
        )
        return sources

    def output_path(self):
        """
        Get the root of the staging tree results are published into

        Returns
        -------
        output_path : str
            The ``output_path`` config option, or ``analysis_output`` in the
            base work directory if it is not set
        """
        output_path = self.config.get(self.section, 'output_path')
        if not output_path:
            output_path = os.path.join(self.base_work_dir, 'analysis_output')
        return output_path

    def _add_product_dependency(self, step):
        """
        Declare one step's fragment as an input and the step as a dependency,
        naming both for its work directory so that two keys of one product
        do not collide

        A task that rebuilds its steps whenever the config is read asks a
        step whose work directory did not change a second time for the
        pickle it already owes.  ``add_output_file()`` keeps only the first
        of those, so the pickle is listed once however often the step is
        rebuilt.
        """
        name = step.subdir.replace('/', '_')
        self.add_dependency(step, name=name)

        filename = os.path.join(FRAGMENTS_DIRNAME, f'{name}.json')
        self.add_input_file(
            filename=filename,
            work_dir_target=f'{step.path}/{FRAGMENT_FILENAME}',
        )
        self.fragment_filenames.append(filename)

    def _make_readable(self, site_path, directories):
        """
        Let everyone read what was published, as a web server has to

        The analysis's own directory is updated throughout, and each
        directory above it only itself, so that nothing else under
        ``output_path`` is touched.  A path someone else owns is left as it
        is.
        """
        group = _publish_group(self.config, site_path)
        update_permissions(
            site_path,
            group,
            show_progress=False,
            group_writable=True,
            other_readable=True,
        )
        if directories:
            update_permissions(
                directories,
                group,
                show_progress=False,
                group_writable=True,
                other_readable=True,
                recursive=False,
            )


def _make_directories(path):
    """
    Make a directory and any missing above it, returning the ones made,
    outermost first
    """
    missing = []
    parent = os.path.abspath(path)
    while not os.path.isdir(parent):
        missing.append(parent)
        parent = os.path.dirname(parent)
    os.makedirs(path, exist_ok=True)
    return list(reversed(missing))


def _unique(paths):
    """The paths in order, each absolute and named once"""
    return list(dict.fromkeys(os.path.abspath(path) for path in paths))


def _publish_group(config, path):
    """
    The group to give what is published: the machine's shared group if it has
    one, and otherwise the group the directory already has
    """
    if config.has_option('e3sm_unified', 'group'):
        return config.get('e3sm_unified', 'group')
    return grp.getgrgid(os.stat(path).st_gid).gr_name


def _user_config_files(config):
    """
    The user config files that set any option, in the order they first set
    one
    """
    filenames: dict = {}
    for section in config.sections():
        for option in config.options(section):
            try:
                explained = config.explain(section, option)
            except KeyError:
                continue
            source = explained['source']
            # an option set in code with ``user=True``, such as one from a
            # command-line flag, has the Python file that set it as its source
            if (
                explained['layer'] == 'user'
                and not source.endswith('.py')
                and os.path.isfile(source)
            ):
                filenames.setdefault(os.path.abspath(source), None)
    return list(filenames)


def _unique_basenames(filenames):
    """Pair each file with a name to copy it to that no other file has"""
    names = _deduplicate([os.path.basename(name) for name in filenames])
    return list(zip(names, filenames, strict=True))


def _unique_names(sources):
    """Give each provenance file a published name no other one has"""
    names = _deduplicate([name for _, _, name in sources])
    return [
        (label, source, name)
        for (label, source, _), name in zip(sources, names, strict=True)
    ]


def _deduplicate(names):
    """Prefix a counter to any name already taken, keeping the first as is"""
    unique: list = []
    for name in names:
        candidate = name
        count = 1
        while candidate in unique:
            count += 1
            candidate = f'{count}_{name}'
        unique.append(candidate)
    return unique
