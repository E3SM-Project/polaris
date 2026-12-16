#!/usr/bin/env python
"""
Make the figures for the unified-mesh pages of the User's Guide.

The figures are drawn with mosaic from the files E3SM reads, in the E3SM
inputdata directory on LCRC, plus a few Polaris work directories for files
that were never staged there.  Run it from a Polaris environment on
Chrysalis, on a compute node for the global maps of the finest meshes:

    python make_figures.py
    python make_figures.py --figures parts_u03 coast_zoom_u02

Each figure is a function below, named in ``FIGURES``.
"""

import argparse
import os

import cartopy.crs as ccrs
import cmocean  # noqa: F401
import matplotlib.colors as mcolors
import matplotlib.patches as mpatches
import matplotlib.pyplot as plt
import mosaic
import mosaic.utils
import numpy as np
import scipy.sparse
import xarray as xr

INPUTDATA = '/lcrc/group/e3sm/data/inputdata'

# u01-u03 predate the staging of base meshes and base-to-culled maps in
# inputdata, so their base meshes and cull masks come from the work
# directories that made them
LEGACY_DIR = '/lcrc/group/e3sm/ac.xylar/unified-mesh-candidates/20260811'

# the regional-refinement example is not an E3SM mesh, so it comes from a
# Polaris work directory too
SO12TO30_BASE_MESH = (
    '/lcrc/group/e3sm/ac.xylar/polaris_1.3/chrysalis/unified_mesh_docs/'
    'so12to30/mesh/spherical/unified/u-oi-so12to30-lr10/base_mesh/'
    'build/base_mesh.nc'
)

MESHES = {
    'u01': dict(
        short='u01-oi6to18-lr6to10',
        grid='u01-oi6to18',
        land_grid='u01-lr6to10',
        legacy='u.oi6to18.lr6to10',
        date='20260811',
    ),
    'u02': dict(
        short='u02-oi30-lr10',
        grid='u02-oi30',
        land_grid='u02-lr10',
        legacy='u.oi30.lr10',
        date='20260811',
    ),
    'u03': dict(
        short='u03-oi240-lr240',
        grid='u03-oi240',
        land_grid='u03-lr240',
        legacy='u.oi240.lr240',
        date='20260811',
    ),
    'u04': dict(
        short='u04-oi6to18-lr12p5',
        grid='u04-oi6to18',
        land_grid='u04-lr12p5',
        legacy=None,
        date='20261020',
    ),
    'u05': dict(
        short='u05-oi6to18-lr25',
        grid='u05-oi6to18',
        land_grid='u05-lr25',
        legacy=None,
        date='20261020',
    ),
}

# the colors of the two parts of a unified mesh, used in every figure that
# shows them
OCEAN_COLOR = '#4f87b8'
LAND_COLOR = '#c8ad7f'

# one color scale for the cell width in every global map, so the maps can be
# compared
WIDTH_NORM = mcolors.LogNorm(vmin=5.0, vmax=250.0)
WIDTH_TICKS = [6, 10, 18, 30, 60, 120, 240]
WIDTH_CMAP = 'viridis'

DPI = 150

CONNECTIVITY = [
    'cellsOnEdge',
    'cellsOnVertex',
    'verticesOnEdge',
    'verticesOnCell',
    'edgesOnVertex',
]

MESH_VARIABLES = [
    'lonCell',
    'latCell',
    'lonEdge',
    'latEdge',
    'lonVertex',
    'latVertex',
    'areaCell',
] + CONNECTIVITY


def main():
    """
    Make the figures named on the command line, or all of them
    """
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[1])
    parser.add_argument(
        '--figures',
        nargs='+',
        choices=list(FIGURES),
        default=list(FIGURES),
        help='The figures to make (default: all)',
    )
    parser.add_argument(
        '--out-dir',
        default=os.path.join(
            os.path.dirname(os.path.abspath(__file__)), '..', 'images'
        ),
        help='The directory to write the figures to',
    )
    args = parser.parse_args()
    os.makedirs(args.out_dir, exist_ok=True)
    for name in args.figures:
        print(f'{name}...', flush=True)
        FIGURES[name](args.out_dir)


def parts_u03(out_dir):
    """
    The two parts of the coarsest mesh, with its cells drawn
    """
    ds = _open_base_mesh('u03')
    ocean = _ocean_cells_on_base('u03')
    parts = xr.DataArray(ocean.astype(float), dims='nCells')
    cmap = mcolors.ListedColormap([LAND_COLOR, OCEAN_COLOR])

    fig, ax, descriptor = _global_axes(ds, figsize=(8, 4.3))
    mosaic.polypcolor(
        ax,
        descriptor,
        parts,
        cmap=cmap,
        vmin=0,
        vmax=1,
        edgecolors='white',
        linewidths=0.25,
    )
    _add_parts_legend(ax)
    _save(fig, out_dir, 'parts_u03.png')


def coast_zoom_u02(out_dir):
    """
    Cell width across the Gulf of Mexico coast on u02, with the boundary
    between the parts
    """
    ds = _open_base_mesh('u02')
    ocean = _ocean_cells_on_base('u02')
    extent = (-98.0, -80.0, 24.0, 33.0)
    keep = _cells_in_box(ds, extent, margin=4.0)
    ds_region = _cull_to_cells(ds, keep)

    projection = ccrs.LambertConformal(
        central_longitude=-89.0, standard_parallels=(25.0, 32.0)
    )
    fig = plt.figure(figsize=(8, 4.6))
    ax = fig.add_subplot(111, projection=projection)
    ax.set_extent(extent, crs=ccrs.PlateCarree())
    descriptor = _descriptor(ds_region, projection)
    width = _cell_width_km(ds_region)
    pc = mosaic.polypcolor(
        ax,
        descriptor,
        width,
        cmap=WIDTH_CMAP,
        norm=mcolors.Normalize(vmin=5.0, vmax=35.0),
        edgecolors='0.3',
        linewidths=0.15,
    )
    _draw_part_boundary(ax, ds, keep, ocean, projection)
    _add_gridlines(ax)
    fig.colorbar(pc, ax=ax, shrink=0.8, label='cell width (km)')
    _save(fig, out_dir, 'coast_zoom_u02.png')


def cell_width_u01(out_dir):
    """Global cell width of u01"""
    _cell_width_global('u01', out_dir)


def cell_width_u02(out_dir):
    """Global cell width of u02"""
    _cell_width_global('u02', out_dir)


def cell_width_u03(out_dir):
    """Global cell width of u03"""
    _cell_width_global('u03', out_dir)


def cell_width_u04(out_dir):
    """Global cell width of u04"""
    _cell_width_global('u04', out_dir)


def cell_width_u05(out_dir):
    """Global cell width of u05"""
    _cell_width_global('u05', out_dir)


def cell_width_so12to30(out_dir):
    """
    Global cell width of the regional-refinement example, which is not an
    E3SM mesh
    """
    ds = _open_mesh(SO12TO30_BASE_MESH)
    fig, ax, descriptor = _global_axes(ds, figsize=(8, 4.3))
    pc = mosaic.polypcolor(
        ax,
        descriptor,
        _cell_width_km(ds),
        cmap=WIDTH_CMAP,
        norm=WIDTH_NORM,
        edgecolors='face',
    )
    _add_width_colorbar(fig, ax, pc)
    ax.set_title(f'u-oi-so12to30-lr10: {ds.sizes["nCells"]:,} cells')
    _save(fig, out_dir, 'cell_width_so12to30.png')


def land_resolution_u04_u05(out_dir):
    """
    The same ocean with two land resolutions: u04 and u05 over northern
    Europe
    """
    extent = (-12.0, 32.0, 52.0, 67.0)
    projection = ccrs.LambertConformal(
        central_longitude=10.0, standard_parallels=(55.0, 64.0)
    )
    fig = plt.figure(figsize=(9, 4.2))
    norm = mcolors.Normalize(vmin=5.0, vmax=30.0)
    for index, mesh in enumerate(['u04', 'u05']):
        ds = _open_base_mesh(mesh)
        ocean = _ocean_cells_on_base(mesh)
        keep = _cells_in_box(ds, extent, margin=15.0)
        ds_region = _cull_to_cells(ds, keep)
        ax = fig.add_subplot(1, 2, index + 1, projection=projection)
        ax.set_extent(extent, crs=ccrs.PlateCarree())
        descriptor = _descriptor(ds_region, projection)
        pc = mosaic.polypcolor(
            ax,
            descriptor,
            _cell_width_km(ds_region),
            cmap=WIDTH_CMAP,
            norm=norm,
            edgecolors='face',
        )
        _draw_part_boundary(ax, ds, keep, ocean, projection)
        ax.set_title(MESHES[mesh]['short'])
    fig.colorbar(
        pc,
        ax=fig.axes,
        orientation='horizontal',
        shrink=0.5,
        pad=0.05,
        label='cell width (km)',
    )
    _save(fig, out_dir, 'land_resolution_u04_u05.png')


def ocean_ic_u04(out_dir):
    """
    Sea-surface temperature and bottom depth from the u04 ocean initial
    condition
    """
    ds = _open_ocean_ic('u04')
    sst = ds.temperature.isel(Time=0, nVertLevels=0).load()
    depth = ds.bottomDepth.load()
    fig = plt.figure(figsize=(8, 7.6), layout='constrained')
    projection = ccrs.Robinson()
    descriptor = _descriptor(ds, projection)
    panels = [
        (sst, 'cmo.thermal', mcolors.Normalize(-2.0, 30.0), 'SST (°C)'),
        (depth, 'cmo.deep', mcolors.Normalize(0.0, 6000.0), 'depth (m)'),
    ]
    for index, (field, cmap, norm, label) in enumerate(panels):
        ax = fig.add_subplot(2, 1, index + 1, projection=projection)
        ax.set_global()
        ax.set_facecolor(LAND_COLOR)
        pc = mosaic.polypcolor(
            ax, descriptor, field, cmap=cmap, norm=norm, edgecolors='face'
        )
        fig.colorbar(pc, ax=ax, shrink=0.7, label=label)
    _save(fig, out_dir, 'ocean_ic_u04.png')


def partitions_u03(out_dir):
    """
    The ocean and sea-ice graph partitions of u03 for 32 cores, with one
    core's cells in black
    """
    info = MESHES['u03']
    ds = _open_ocean_ic('u03')
    ocean_file = os.path.join(
        INPUTDATA,
        'ocn/mpas-o',
        info['grid'],
        'partitions',
        f'mpas-o.graph.info.{info["date"]}.part.32',
    )
    seaice_file = os.path.join(
        INPUTDATA,
        'ice/mpas-seaice',
        info['grid'],
        'partitions',
        f'mpas-seaice.graph.info.{info["date"]}.part.32',
    )
    # tab20 without its two grays, which would look like the background
    colors = plt.get_cmap('tab20')(np.arange(20))
    colors = np.delete(colors, [14, 15], axis=0)
    rng = np.random.default_rng(seed=7)
    colors = colors[rng.permutation(len(colors))]
    shown_core = 0

    fig = plt.figure(figsize=(8, 7.6), layout='constrained')
    projection = ccrs.Robinson()
    descriptor = _descriptor(ds, projection)
    panels = [(ocean_file, 'MPAS-Ocean'), (seaice_file, 'MPAS-Seaice')]
    for index, (filename, title) in enumerate(panels):
        part = np.loadtxt(filename, dtype=int)
        rgb = colors[part % len(colors)]
        rgb[part == shown_core] = (0.0, 0.0, 0.0, 1.0)
        ax = fig.add_subplot(2, 1, index + 1, projection=projection)
        ax.set_global()
        ax.set_facecolor('0.4')
        _polypcolor_rgb(ax, descriptor, rgb, edgecolors='face')
        ax.set_title(f'{title}: 32 partitions')
    _save(fig, out_dir, 'partitions_u03.png')


def moc_masks_u02(out_dir):
    """
    The MOC basins and their southern-boundary transects on u02
    """
    info = MESHES['u02']
    ds = _open_ocean_ic('u02')
    filename = os.path.join(
        INPUTDATA,
        'ocn/mpas-o',
        info['grid'],
        f'{info["short"]}.mocBasinsAndTransects20210623.{info["date"]}.nc',
    )
    ds_masks = xr.open_dataset(filename)
    basin = np.zeros(ds.sizes['nCells'])
    basin[_region_mask(ds_masks, 'AtlanticMed_MOC')] = 2.0
    basin[_region_mask(ds_masks, 'Atlantic_MOC')] = 1.0
    basin[_region_mask(ds_masks, 'IndoPacific_MOC')] = 3.0
    basin[_region_mask(ds_masks, 'Pacific_MOC')] = 4.0
    basin[_region_mask(ds_masks, 'Indian_MOC')] = 5.0
    labels = [
        'other',
        'Atlantic',
        'Mediterranean',
        'Indo-Pacific',
        'Pacific',
        'Indian',
    ]
    colors = ['0.85', '#1b9e77', '#66c2a5', '#b3b0d6', '#7570b3', '#d95f02']
    cmap = mcolors.ListedColormap(colors)

    transects = ds_masks.transectEdgeMasks.values.any(axis=1)
    on_transect = np.where(transects, 1.0, np.nan)

    fig = plt.figure(figsize=(8, 4.6))
    projection = ccrs.Robinson()
    ax = fig.add_subplot(111, projection=projection)
    ax.set_global()
    ax.set_facecolor(LAND_COLOR)
    descriptor = _descriptor(ds, projection)
    mosaic.polypcolor(
        ax,
        descriptor,
        xr.DataArray(basin, dims='nCells'),
        cmap=cmap,
        vmin=-0.5,
        vmax=5.5,
        edgecolors='face',
    )
    _polypcolor_edges(ax, descriptor, on_transect, 'black', linewidths=1.5)
    handles = [
        mpatches.Patch(color=color, label=label)
        for color, label in zip(colors, labels, strict=True)
    ]
    handles.append(
        mpatches.Patch(color='black', label='southern-boundary transects')
    )
    ax.legend(
        handles=handles,
        loc='upper center',
        bbox_to_anchor=(0.5, -0.02),
        ncol=3,
        frameon=False,
    )
    _save(fig, out_dir, 'moc_masks_u02.png')


def mosart_drainage_u04(out_dir):
    """
    MOSART's upstream drainage area on the u04 land mesh over North America
    """
    info = MESHES['u04']
    land_mesh = os.path.join(
        INPUTDATA,
        'share/meshes/mpas/unified/u04',
        f'{info["short"]}.land.{info["date"]}.nc',
    )
    ds = _open_mesh(land_mesh)
    ds_mosart = xr.open_dataset(
        os.path.join(INPUTDATA, 'rof/mosart', f'MOSART_{info["short"]}.nc')
    )
    _check_same_cells(ds, ds_mosart)
    area = 1e-6 * ds_mosart.areaTotal.values

    extent = (-128.0, -62.0, 22.0, 58.0)
    keep = _cells_in_box(ds, extent, margin=10.0)
    ds_region = _cull_to_cells(ds, keep)

    projection = ccrs.LambertConformal(
        central_longitude=-95.0, standard_parallels=(33.0, 45.0)
    )
    fig = plt.figure(figsize=(8, 5.4))
    ax = fig.add_subplot(111, projection=projection)
    ax.set_extent(extent, crs=ccrs.PlateCarree())
    ax.set_facecolor(OCEAN_COLOR)
    descriptor = _descriptor(ds_region, projection)
    pc = mosaic.polypcolor(
        ax,
        descriptor,
        xr.DataArray(area[keep], dims='nCells'),
        cmap='cmo.ice_r',
        norm=mcolors.LogNorm(vmin=1e2, vmax=3e6),
        edgecolors='face',
    )
    _add_gridlines(ax)
    fig.colorbar(
        pc, ax=ax, shrink=0.8, label='upstream drainage area (km$^2$)'
    )
    _save(fig, out_dir, 'mosart_drainage_u04.png')


def runoff_maps_u04(out_dir):
    """
    Around Antarctica, how much the current and the planned river-to-ocean
    maps concentrate runoff that falls evenly on land
    """
    info = MESHES['u04']
    ds = _open_ocean_ic('u04')
    keep = np.rad2deg(ds.latCell.values) < -50.0
    ds_region = _cull_to_cells(ds, keep)
    maps = [
        (
            f'map_{info["land_grid"]}_to_{info["grid"]}_r50e100.cstmnn.'
            '20261022.nc',
            'current map (nearest neighbor, smoothed)',
        ),
        (
            f'map_{info["land_grid"]}_to_{info["grid"]}_snowcap.20261215.nc',
            'planned snow-capping map',
        ),
    ]
    projection = ccrs.SouthPolarStereo()
    fig = plt.figure(figsize=(9, 5.0))
    norm = mcolors.LogNorm(vmin=0.1, vmax=300.0)
    descriptor = _descriptor(ds_region, projection)
    for index, (filename, title) in enumerate(maps):
        concentration = _land_to_ocean_concentration(
            os.path.join(INPUTDATA, 'cpl/cpl6', filename),
            ds.sizes['nCells'],
        )
        ax = fig.add_subplot(1, 2, index + 1, projection=projection)
        ax.set_extent((-180.0, 180.0, -90.0, -60.0), ccrs.PlateCarree())
        ax.set_facecolor(LAND_COLOR)
        pc = mosaic.polypcolor(
            ax,
            descriptor,
            xr.DataArray(concentration[keep], dims='nCells'),
            cmap='cmo.amp',
            norm=norm,
            edgecolors='face',
        )
        ax.set_title(title)
    fig.colorbar(
        pc,
        ax=fig.axes,
        orientation='horizontal',
        shrink=0.5,
        pad=0.05,
        extend='both',
        label='runoff per unit ocean area / runoff per unit land area',
    )
    _save(fig, out_dir, 'runoff_maps_u04.png')


def calving_front_u04(out_dir):
    """
    The Ross Ice Shelf on u04: the ocean ends at the ice-shelf front
    """
    ds = _open_base_mesh('u04')
    ocean = _ocean_cells_on_base('u04')
    extent = (155.0, 210.0, -81.0, -70.0)
    # near the pole, the map's corners reach far beyond its longitude range
    keep = np.rad2deg(ds.latCell.values) < -60.0
    ds_region = _cull_to_cells(ds, keep)
    ocean_region = ocean[keep]

    ds_ic = _open_ocean_ic('u04')
    ocean_index = (
        xr.open_dataset(_base_mesh_path('u04'))
        .mapBaseToOceanCell.values[keep]
        .astype(int)
    )
    depth_ocean = ds_ic.bottomDepth.values
    depth = np.full(ocean_region.shape, np.nan)
    depth[ocean_region] = depth_ocean[ocean_index[ocean_region] - 1]

    projection = ccrs.SouthPolarStereo(central_longitude=180.0)
    fig = plt.figure(figsize=(8, 6.0))
    ax = fig.add_subplot(111, projection=projection)
    ax.set_extent(extent, crs=ccrs.PlateCarree())
    descriptor = _descriptor(ds_region, projection)
    land = np.where(ocean_region, np.nan, 1.0)
    mosaic.polypcolor(
        ax,
        descriptor,
        xr.DataArray(land, dims='nCells'),
        cmap=mcolors.ListedColormap([LAND_COLOR]),
        edgecolors='face',
    )
    pc = mosaic.polypcolor(
        ax,
        descriptor,
        xr.DataArray(depth, dims='nCells'),
        cmap='cmo.deep',
        norm=mcolors.Normalize(0.0, 1500.0),
        edgecolors='face',
    )
    _draw_part_boundary(ax, ds, keep, ocean, projection)
    _add_gridlines(ax)
    fig.colorbar(pc, ax=ax, shrink=0.8, label='ocean depth (m)')
    _save(fig, out_dir, 'calving_front_u04.png')


FIGURES = {
    func.__name__: func
    for func in [
        parts_u03,
        coast_zoom_u02,
        cell_width_u01,
        cell_width_u02,
        cell_width_u03,
        cell_width_u04,
        cell_width_u05,
        cell_width_so12to30,
        land_resolution_u04_u05,
        ocean_ic_u04,
        partitions_u03,
        moc_masks_u02,
        mosart_drainage_u04,
        runoff_maps_u04,
        calving_front_u04,
    ]
}


def _cell_width_global(mesh, out_dir):
    """
    A global map of a mesh's cell width
    """
    ds = _open_base_mesh(mesh)
    fig, ax, descriptor = _global_axes(ds, figsize=(8, 4.3))
    pc = mosaic.polypcolor(
        ax,
        descriptor,
        _cell_width_km(ds),
        cmap=WIDTH_CMAP,
        norm=WIDTH_NORM,
        edgecolors='face',
    )
    _add_width_colorbar(fig, ax, pc)
    ax.set_title(f'{MESHES[mesh]["short"]}: {ds.sizes["nCells"]:,} cells')
    _save(fig, out_dir, f'cell_width_{mesh}.png')


def _base_mesh_path(mesh):
    """
    The path to a mesh's base mesh
    """
    info = MESHES[mesh]
    if info['legacy'] is None:
        return os.path.join(
            INPUTDATA,
            'share/meshes/mpas/unified',
            mesh,
            f'{info["short"]}.base.{info["date"]}.nc',
        )
    return os.path.join(
        LEGACY_DIR,
        info['legacy'].replace('u.', f'{mesh}.', 1),
        'mesh/spherical/unified',
        info['legacy'],
        'base_mesh/build/base_mesh.nc',
    )


def _open_base_mesh(mesh):
    """
    Open the base mesh of one of the E3SM unified meshes
    """
    return _open_mesh(_base_mesh_path(mesh))


def _ocean_cells_on_base(mesh):
    """
    Which base-mesh cells are in the ocean part.  Every other cell is in the
    land part.
    """
    info = MESHES[mesh]
    if info['legacy'] is None:
        ds = xr.open_dataset(_base_mesh_path(mesh))
        return ds.mapBaseToOceanCell.values > 0
    filename = os.path.join(
        LEGACY_DIR,
        info['legacy'].replace('u.', f'{mesh}.', 1),
        'e3sm/init',
        info['legacy'],
        'topo/cull/mesh/cull_masks.nc',
    )
    ds = xr.open_dataset(filename)
    return ds.oceanCullMask.values == 0


def _open_ocean_ic(mesh):
    """
    Open a mesh's MPAS-Ocean initial condition, which holds the culled ocean
    mesh
    """
    info = MESHES[mesh]
    filename = os.path.join(
        INPUTDATA,
        'ocn/mpas-o',
        info['grid'],
        f'mpaso.{info["grid"]}.{info["date"]}.nc',
    )
    ds = xr.open_dataset(filename)
    ds.attrs['is_periodic'] = 'NO'
    return ds


def _open_mesh(filename):
    """
    Open the variables of an MPAS mesh that mosaic needs
    """
    ds = xr.open_dataset(filename)
    on_a_sphere = ds.attrs.get('on_a_sphere', 'YES')
    ds = ds[MESH_VARIABLES].load()
    ds.attrs['on_a_sphere'] = on_a_sphere
    ds.attrs['is_periodic'] = 'NO'
    return ds


def _cull_to_cells(ds, keep):
    """
    Cull a mesh to the cells in ``keep``, so a regional map need not build
    patches for the whole globe.  ``mosaic.utils.cull_mesh()`` expects
    zero-based connectivity, so it is shifted into that convention and back
    again around the call, as in ``polaris.viz.spherical``.
    """
    ds = ds[[name for name in MESH_VARIABLES if name in ds]].copy()
    ds.attrs['on_a_sphere'] = 'YES'
    ds.attrs['is_periodic'] = 'NO'
    for name in CONNECTIVITY:
        ds[name] = ds[name] - 1
    ds_culled = mosaic.utils.cull_mesh(ds, ~keep)
    for name in CONNECTIVITY:
        ds_culled[name] = ds_culled[name] + 1
    ds_culled.attrs = ds.attrs
    return ds_culled


def _cells_in_box(ds, extent, margin):
    """
    The cells within a longitude-latitude box, which may cross the
    antimeridian
    """
    lon_min, lon_max, lat_min, lat_max = extent
    lon = np.rad2deg(ds.lonCell.values)
    lat = np.rad2deg(ds.latCell.values)
    width = lon_max - lon_min + 2.0 * margin
    in_lon = np.mod(lon - (lon_min - margin), 360.0) <= width
    in_lat = np.logical_and(lat >= lat_min - margin, lat <= lat_max + margin)
    return np.logical_and(in_lon, in_lat)


def _descriptor(ds, projection):
    """
    A mosaic descriptor for a mesh in a projection
    """
    return mosaic.Descriptor(
        ds, projection=projection, transform=ccrs.Geodetic(), use_latlon=True
    )


def _global_axes(ds, figsize):
    """
    A figure with a global Robinson map and a descriptor for the mesh in it
    """
    projection = ccrs.Robinson()
    fig = plt.figure(figsize=figsize)
    ax = fig.add_subplot(111, projection=projection)
    ax.set_global()
    descriptor = _descriptor(ds, projection)
    return fig, ax, descriptor


def _cell_width_km(ds):
    """
    The width of each cell: the distance between the centers of neighboring
    regular hexagons with the cell's area
    """
    width = 1e-3 * np.sqrt(2.0 * ds.areaCell.values / np.sqrt(3.0))
    return xr.DataArray(width, dims='nCells')


def _draw_part_boundary(ax, ds, keep, ocean, projection):
    """
    Draw the boundary between the ocean and land parts in black, as the
    coastline of the ocean cells in a region
    """
    ds_ocean = _cull_to_cells(ds, np.logical_and(keep, ocean))
    # mosaic draws a coastline only where a mesh has no neighbor, not where
    # one was culled, so mark the culled neighbors as missing.  The edge of
    # the region becomes coastline too, outside the map.
    cells_on_edge = ds_ocean.cellsOnEdge
    ds_ocean['cellsOnEdge'] = cells_on_edge.where(cells_on_edge != -1, 0)
    descriptor = _descriptor(ds_ocean, projection)
    mosaic.coastlines(ax, descriptor, color='black', linewidth=0.8, zorder=3)


def _polypcolor_edges(ax, descriptor, values, color, linewidths):
    """
    Fill the edge patches where ``values`` is not NaN with one color
    """
    cmap = mcolors.ListedColormap([color])
    cmap.set_bad(alpha=0.0)
    mosaic.polypcolor(
        ax,
        descriptor,
        xr.DataArray(values, dims='nEdges'),
        cmap=cmap,
        edgecolors='face',
        linewidths=linewidths,
        zorder=3,
    )


def _polypcolor_rgb(ax, descriptor, rgb, **kwargs):
    """
    Fill each cell with its own color
    """
    count = rgb.shape[0]
    cmap = mcolors.ListedColormap(rgb)
    mosaic.polypcolor(
        ax,
        descriptor,
        xr.DataArray(np.arange(count, dtype=float), dims='nCells'),
        cmap=cmap,
        vmin=-0.5,
        vmax=count - 0.5,
        **kwargs,
    )


def _region_mask(ds_masks, name):
    """
    The cells in one region of a region-mask file
    """
    names = [str(name) for name in ds_masks.regionNames.values.astype(str)]
    return ds_masks.regionCellMasks.values[:, names.index(name)] > 0


def _land_to_ocean_concentration(filename, ocean_cells):
    """
    The runoff per unit area each ocean cell gets from a land-to-ocean map
    when one unit of runoff per unit area falls on every land cell
    """
    ds = xr.open_dataset(filename)
    n_a = ds.sizes['n_a']
    n_b = ds.sizes['n_b']
    if n_b != ocean_cells:
        raise ValueError(
            f'{filename} maps to {n_b} cells, not the {ocean_cells} of the '
            f'ocean mesh'
        )
    weights = scipy.sparse.csr_matrix(
        (ds.S.values, (ds.row.values - 1, ds.col.values - 1)),
        shape=(n_b, n_a),
    )
    return weights @ np.ones(n_a)


def _check_same_cells(ds_mesh, ds_mosart):
    """
    Make sure the MOSART file's grid cells are the mesh's cells, in order
    """
    lat = np.rad2deg(ds_mesh.latCell.values)
    lon = np.rad2deg(ds_mesh.lonCell.values)
    if ds_mosart.sizes['gridcell'] != lat.size:
        raise ValueError('The MOSART file and land mesh differ in size')
    dlat = np.abs(ds_mosart.lat.values - lat).max()
    dlon = np.abs(np.mod(ds_mosart.lon.values - lon + 180.0, 360.0) - 180.0)
    if dlat > 1e-4 or dlon.max() > 1e-4:
        raise ValueError(
            'The MOSART file is not on the land mesh: cell centers differ by '
            f'up to {dlat:g} degrees latitude, {dlon.max():g} longitude'
        )


def _add_width_colorbar(fig, ax, pc):
    """
    The colorbar shared by the global cell-width maps
    """
    cbar = fig.colorbar(pc, ax=ax, shrink=0.75, label='cell width (km)')
    cbar.set_ticks(WIDTH_TICKS)
    cbar.set_ticklabels([str(tick) for tick in WIDTH_TICKS])
    cbar.minorticks_off()


def _add_parts_legend(ax):
    """
    A legend naming the two parts of a unified mesh
    """
    handles = [
        mpatches.Patch(color=OCEAN_COLOR, label='ocean and sea ice (oi)'),
        mpatches.Patch(color=LAND_COLOR, label='land and river (lr)'),
    ]
    ax.legend(
        handles=handles,
        loc='upper center',
        bbox_to_anchor=(0.5, -0.02),
        ncol=2,
        frameon=False,
    )


def _add_gridlines(ax):
    """
    Labeled gridlines for a regional map
    """
    gl = ax.gridlines(
        color='gray',
        linestyle=':',
        linewidth=0.5,
        draw_labels=True,
        x_inline=False,
        y_inline=False,
    )
    gl.right_labels = False
    gl.top_labels = False


def _save(fig, out_dir, filename):
    """
    Write a figure and close it
    """
    fig.savefig(os.path.join(out_dir, filename), dpi=DPI, bbox_inches='tight')
    plt.close(fig)


if __name__ == '__main__':
    main()
