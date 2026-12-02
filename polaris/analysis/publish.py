import json
import os
import shutil

from polaris.analysis.manifest import range_key, read_fragment
from polaris.analysis.thumbnail import (
    DEFAULT_FORMAT,
    DEFAULT_QUALITY,
    DEFAULT_SCALE,
    DEFAULT_SIZE,
    THUMBNAILS_DIRNAME,
    image_size,
    make_thumbnail,
    thumbnail_name,
)

#: The subdirectory of the staging tree holding the published products
PLOTS_DIRNAME = 'plots'

#: The merged manifest at the root of the staging tree
MERGED_FILENAME = 'manifest.json'

#: The subdirectory of the staging tree holding the files that record what
#: produced each publication, one subdirectory per publication
PROVENANCE_DIRNAME = 'provenance'


def published_basename(product, filename):
    """
    Get the name one of a product's files is published under

    The name is the facets in a fixed order, so that it sorts usefully, greps
    usefully, and cannot collide between two date ranges.

    Parameters
    ----------
    product : polaris.analysis.manifest.Product
        The product the file belongs to

    filename : str
        The name of the file within the step's work directory

    Returns
    -------
    basename : str
        The name to publish it under
    """
    stem, suffix = os.path.splitext(os.path.basename(filename))
    parts = [product.group, stem]
    key = range_key(product.facets)
    if key is not None:
        parts.append(key)
    return f'{"_".join(parts)}{suffix}'


def publish(
    fragment_filenames,
    output_path,
    logger=None,
    thumbnail_size=DEFAULT_SIZE,
    thumbnail_scale=DEFAULT_SCALE,
    thumbnail_format=DEFAULT_FORMAT,
    thumbnail_quality=DEFAULT_QUALITY,
    copy_data=False,
):
    """
    Publish every product the fragments describe into the staging tree

    Products are published by copying them from the step that owns them, not
    by symlink, so that the staging tree can be served from a web portal
    that cannot read the work directory.  A web server only follows a link
    if it can read every directory on the way to its target, and a work
    directory on scratch space normally does not allow that.  The plots are
    always copied, since they are small.  The data files are only copied if
    ``copy_data`` is set, since for a large mesh they can be most of the
    size of the analysis; a product whose data file is not copied is
    published without one.

    The staging tree belongs to one analysis, and the merged manifest
    defines what is in it, so any plot, data file or thumbnail it no longer
    names is removed: one published by an earlier run, for a product no
    longer made, or before ``copy_data`` was turned off.

    Parameters
    ----------
    fragment_filenames : list of str
        The manifest fragments to publish, one per step that makes products.
        Every such step writes one, empty if it made nothing, which is what
        lets a step declare them as inputs and have Polaris check them.  A
        fragment that is not on disk is nonetheless reported here rather than
        raising, so that this is usable on a list nothing has checked; the
        ``publish`` step does not rely on it, since a declared input that is
        missing stops it before it runs.

    output_path : str
        The root of the staging tree for this analysis

    logger : logging.Logger, optional
        A logger for reporting what was published, which steps published
        nothing, and what was missing

    thumbnail_size : tuple of int, optional
        The bounding box, in displayed pixels, each thumbnail is scaled to
        fit inside

    thumbnail_scale : float, optional
        The number of image pixels rendered per displayed pixel, so that a
        thumbnail is sharp on a high-resolution display; it need not be a
        whole number

    thumbnail_format : {'jpeg', 'webp'}, optional
        The format thumbnails are written in

    thumbnail_quality : int, optional
        The compression quality of thumbnails, from 1 to 100

    copy_data : bool, optional
        Whether to copy each product's data file into the staging tree beside
        its plot

    Returns
    -------
    published : list of dict
        One entry per published product, as written to the merged manifest

    missing : list of str
        The paths that are not on disk: first the fragments that were named
        but never written, then the files a fragment named.  Both are
        reported rather than silently omitted, and neither appears in the
        merged manifest, which is what defines the published set.  A fragment
        that was never written is only worth a message, since whoever called
        this may not have had it checked; a fragment that promised a file
        that is not there is worth a warning.
    """
    plots_path = os.path.join(output_path, PLOTS_DIRNAME)
    thumbnails_path = os.path.join(output_path, THUMBNAILS_DIRNAME)
    os.makedirs(plots_path, exist_ok=True)
    os.makedirs(thumbnails_path, exist_ok=True)

    published: list[dict] = []
    unwritten: list[str] = []
    missing: list[str] = []
    empty: list[str] = []
    for fragment_filename in fragment_filenames:
        if not os.path.exists(fragment_filename):
            unwritten.append(fragment_filename)
            continue
        manifest = read_fragment(fragment_filename)
        if not manifest.products:
            empty.append(manifest.step_name)
        # a product is named relative to the step that wrote the fragment,
        # and the fragment is normally reached through a symlink into that
        # step, so the step's directory is the real one rather than the one
        # the link sits in
        step_path = os.path.dirname(os.path.realpath(fragment_filename))
        for product in manifest.products:
            entry = _publish_product(
                product=product,
                step_path=step_path,
                plots_path=plots_path,
                step_name=manifest.step_name,
                missing=missing,
                copy_data=copy_data,
            )
            if entry is not None:
                published.append(entry)

    rendered = _add_thumbnails(
        published=published,
        output_path=output_path,
        size=thumbnail_size,
        scale=thumbnail_scale,
        image_format=thumbnail_format,
        quality=thumbnail_quality,
    )

    removed = _remove_unpublished(published, output_path)

    _report(
        published=published,
        fragment_count=len(fragment_filenames),
        empty=empty,
        unwritten=unwritten,
        missing=missing,
        rendered=rendered,
        removed=removed,
        logger=logger,
    )
    write_merged_manifest(published, output_path)
    return published, unwritten + missing


def publish_provenance(sources, output_path, stamp, logger=None):
    """
    Publish the files that record what produced a publication

    The files are copied into a directory of their own, named for the
    publication, rather than over the files of an earlier one.  Gallery pages
    an earlier publication left in the same directory must go on linking to
    the config files that produced them, not to the ones of a later
    publication.

    Parameters
    ----------
    sources : list of tuple of str
        The files to publish, each as ``(label, source, name)``: how the
        page labels it, where it is now, and the name to publish it under

    output_path : str
        The directory the analysis is published into

    stamp : str
        The name of the directory the files are published into, unique to
        this publication, such as the time it was made

    logger : logging.Logger, optional
        A logger for naming any file that is not on disk and so was not
        published

    Returns
    -------
    files : list of dict
        One entry per published file, each with its ``label``, its ``name``
        and its ``path`` relative to ``output_path``, in the order of
        ``sources``
    """
    directory = os.path.join(PROVENANCE_DIRNAME, stamp)
    os.makedirs(os.path.join(output_path, directory), exist_ok=True)

    files = []
    for label, source, name in sources:
        if not os.path.isfile(source):
            if logger is not None:
                logger.warning(
                    f'the {label} is not on disk, so it was not published: '
                    f'{source}'
                )
            continue
        path = os.path.join(directory, name)
        shutil.copyfile(source, os.path.join(output_path, path))
        files.append({'label': label, 'name': name, 'path': path})
    return files


def write_merged_manifest(published, output_path):
    """
    Write the merged manifest that defines the published set

    Parameters
    ----------
    published : list of dict
        The published products, in the order they were published

    output_path : str
        The root of the staging tree

    Returns
    -------
    filename : str
        The path of the manifest that was written
    """
    filename = os.path.join(output_path, MERGED_FILENAME)
    with open(filename, 'w') as out:
        json.dump({'products': published}, out, indent=2)
        out.write('\n')
    return filename


def _publish_product(
    product, step_path, plots_path, step_name, missing, copy_data
):
    """Copy one product's files, or record it as missing"""
    sources = {'plot': product.plot}
    if product.data is not None:
        sources['data'] = product.data

    targets = {}
    for key, filename in sources.items():
        source = os.path.join(step_path, filename)
        if not os.path.exists(source):
            missing.append(source)
            return None
        targets[key] = (source, published_basename(product, filename))

    entry = product.to_dict()
    entry['step'] = step_name
    for key, (source, basename) in targets.items():
        destination = os.path.join(plots_path, basename)
        if key == 'data' and not copy_data:
            entry[key] = None
            continue
        _copy(source, destination)
        entry[key] = os.path.join(PLOTS_DIRNAME, basename)
    return entry


def _copy(source, destination):
    """
    Copy source to destination unless an earlier run already did, replacing
    a symlink left by an earlier version of Polaris
    """
    if _is_current_copy(source, destination):
        return
    _remove(destination)
    shutil.copyfile(source, destination)
    # the copy keeps the source's modification time, so that an unchanged
    # file is not copied again and its thumbnail is not rendered again; the
    # permissions are left to the umask, as for any new file
    mtime = os.stat(source).st_mtime_ns
    os.utime(destination, ns=(mtime, mtime))


def _is_current_copy(source, destination):
    """Whether destination is a copy of source as it is now"""
    if os.path.islink(destination) or not os.path.isfile(destination):
        return False
    source_stat = os.stat(source)
    destination_stat = os.stat(destination)
    return (
        source_stat.st_size == destination_stat.st_size
        and source_stat.st_mtime_ns == destination_stat.st_mtime_ns
    )


def _remove(path):
    """Remove a file or symlink if there is one"""
    if os.path.islink(path) or os.path.exists(path):
        os.remove(path)


def _add_thumbnails(
    published, output_path, size, scale, image_format, quality
):
    """Render a thumbnail for each published plot and record it"""
    # the box is in displayed pixels, and the image has ``scale`` times as
    # many along each side so that it is sharp on a high-resolution display
    pixels = (round(size[0] * scale), round(size[1] * scale))
    rendered = 0
    for entry in published:
        basename = os.path.basename(entry['plot'])
        name = thumbnail_name(basename, image_format)
        filename = os.path.join(output_path, THUMBNAILS_DIRNAME, name)
        if make_thumbnail(
            plot_filename=os.path.join(output_path, entry['plot']),
            thumbnail_filename=filename,
            size=pixels,
            image_format=image_format,
            quality=quality,
        ):
            rendered += 1
        entry['thumbnail'] = os.path.join(THUMBNAILS_DIRNAME, name)
        # the generated page gives every image its own width and height, in
        # displayed pixels, so that lazy loading does not make the page
        # reflow as they arrive
        width, height = image_size(filename)
        entry['thumbnail_width'] = round(width / scale)
        entry['thumbnail_height'] = round(height / scale)
    return rendered


def _remove_unpublished(published, output_path):
    """
    Remove the plots, data files and thumbnails the merged manifest no longer
    names, which an earlier publish of the same analysis left behind
    """
    kept = set()
    for entry in published:
        for key in ('plot', 'data', 'thumbnail'):
            if entry.get(key) is not None:
                kept.add(os.path.normpath(entry[key]))
    removed = 0
    for dirname in (PLOTS_DIRNAME, THUMBNAILS_DIRNAME):
        for name in sorted(os.listdir(os.path.join(output_path, dirname))):
            relative = os.path.join(dirname, name)
            path = os.path.join(output_path, relative)
            if relative in kept or os.path.isdir(path):
                continue
            _remove(path)
            removed += 1
    return removed


def _report(
    published,
    fragment_count,
    empty,
    unwritten,
    missing,
    rendered,
    removed,
    logger,
):
    """Say what was published, and name anything that was not"""
    if logger is None:
        return
    logger.info(
        f'published {len(published)} products from {fragment_count} '
        f'manifests, rendering {rendered} thumbnails'
    )
    if removed:
        logger.info(
            f'removed {removed} files that an earlier publish left and that '
            f'are no longer published'
        )
    if empty:
        # a step that ran and made nothing is an absence in the gallery, so
        # the log is the only place it is named at all
        logger.info(f'{len(empty)} steps published nothing:')
        for step_name in empty:
            logger.info(f'  {step_name}')
    if unwritten:
        logger.info(
            f'{len(unwritten)} manifests were named but never written, so '
            f'nothing from them was published:'
        )
        for filename in unwritten:
            logger.info(f'  {filename}')
    if missing:
        logger.warning(
            f'{len(missing)} products were described by a manifest but their '
            f'files are not on disk, so they were not published:'
        )
        for source in missing:
            logger.warning(f'  {source}')
