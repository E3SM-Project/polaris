import numpy as np
import xarray as xr
from mpas_tools.io import write_netcdf


def check_ocean_dc_edge(
    ds_base_mesh,
    ocean_cull_mask,
    ds_sizing,
    min_ratio,
    max_ratio,
    min_abs_ratio,
    logger,
    out_filename='ocean_dc_edge_diagnostics.nc',
    max_clusters=10,
):
    """
    Check that ``dcEdge`` in the ocean/sea-ice domain stays within
    bounds relative to the local cell width.

    Edges whose two adjacent cells are both kept by the ocean cull mask
    (the interior edges of the future culled ocean mesh) are compared
    against cell widths sampled from the unified sizing field at the edge
    location.  The lower bound is relative to the ocean background cell
    width.  The upper bound is relative to the coarser of the ocean
    background and the final cell width, since the cull may keep cells
    that the sizing field put on land at land resolution.  A diagnostics
    file with the per-edge ratios and violation masks is written, and a
    ``ValueError`` is raised if any ratio falls out of bounds.

    Parameters
    ----------
    ds_base_mesh : xarray.Dataset
        The base MPAS mesh, with ``dcEdge``, ``latEdge``, ``lonEdge``
        and ``cellsOnEdge``

    ocean_cull_mask : xarray.DataArray or numpy.ndarray
        The ocean cull mask on base-mesh cells (1 where cells are
        culled, 0 where they are kept as ocean/sea-ice)

    ds_sizing : xarray.Dataset
        The unified sizing field, with ``ocean_background_cell_width``
        and ``cellWidth`` (km) on ``lat``/``lon`` coordinates (degrees)

    min_ratio : float
        The minimum allowed ratio of ``dcEdge`` to the *local* ocean
        background cell width.  This guards against land/river resolution
        leaking into the ocean, which shows up as a locally anomalous
        ratio.

    max_ratio : float
        The maximum allowed ratio of ``dcEdge`` to the coarser of the
        local ocean background and final cell widths

    min_abs_ratio : float
        The minimum allowed ratio of the *shortest* ``dcEdge`` anywhere in
        the domain to the *finest* ocean background cell width anywhere in
        it.  This is the CFL guard: the time step is set by the shortest
        edge globally, and a mesh is already sized for its finest intended
        resolution, so an edge that is short only relative to a coarse
        local background costs nothing.

    logger : logging.Logger
        The logger for summary output

    out_filename : str, optional
        The name of the diagnostics file to write

    max_clusters : int, optional
        The maximum number of violation clusters to report

    Raises
    ------
    ValueError
        If any ocean-interior edge violates the ratio bounds, or if the
        shortest edge violates the absolute bound
    """
    dc_edge = ds_base_mesh.dcEdge.values / 1e3
    lat_edge = np.degrees(ds_base_mesh.latEdge.values)
    lon_edge = np.degrees(ds_base_mesh.lonEdge.values)
    cells_on_edge = ds_base_mesh.cellsOnEdge.values

    kept = np.asarray(ocean_cull_mask) == 0

    # ocean-interior edges: both adjacent cells exist and are kept
    valid = np.all(cells_on_edge > 0, axis=1)
    cell0 = np.maximum(cells_on_edge[:, 0] - 1, 0)
    cell1 = np.maximum(cells_on_edge[:, 1] - 1, 0)
    ocean_edge = valid & kept[cell0] & kept[cell1]

    lat_sizing = ds_sizing.lat.values
    lon_sizing = ds_sizing.lon.values
    background = _sample_nearest(
        ds_sizing.ocean_background_cell_width.values,
        lat_sizing,
        lon_sizing,
        lat_edge,
        lon_edge,
    )
    cell_width = _sample_nearest(
        ds_sizing.cellWidth.values,
        lat_sizing,
        lon_sizing,
        lat_edge,
        lon_edge,
    )
    # the cull can keep cells the sizing field put on land, where the mesh
    # is as coarse as the land resolution asks for
    coarse_width = np.maximum(background, cell_width)

    ratio = np.full(dc_edge.shape, np.nan)
    ratio[ocean_edge] = dc_edge[ocean_edge] / background[ocean_edge]
    coarse_ratio = np.full(dc_edge.shape, np.nan)
    coarse_ratio[ocean_edge] = dc_edge[ocean_edge] / coarse_width[ocean_edge]

    too_small = ocean_edge & (ratio < min_ratio)
    too_large = ocean_edge & (coarse_ratio > max_ratio)

    ds_out = xr.Dataset()
    ds_out['oceanEdgeMask'] = (
        ('nEdges',),
        ocean_edge.astype(np.int32),
        {'long_name': 'mask of ocean-interior edges'},
    )
    ds_out['dcEdgeRatio'] = (
        ('nEdges',),
        ratio,
        {
            'long_name': 'ratio of dcEdge to the ocean background cell width',
            'units': '1',
        },
    )
    ds_out['dcEdgeCoarseRatio'] = (
        ('nEdges',),
        coarse_ratio,
        {
            'long_name': 'ratio of dcEdge to the coarser of the ocean '
            'background and final cell widths',
            'units': '1',
        },
    )
    ds_out['dcEdgeTooSmallMask'] = (
        ('nEdges',),
        too_small.astype(np.int32),
        {'long_name': 'mask of edges below the minimum dcEdge ratio'},
    )
    ds_out['dcEdgeTooLargeMask'] = (
        ('nEdges',),
        too_large.astype(np.int32),
        {'long_name': 'mask of edges above the maximum dcEdge ratio'},
    )
    ds_out.attrs['min_dc_edge_ratio'] = min_ratio
    ds_out.attrs['max_dc_edge_ratio'] = max_ratio
    ds_out.attrs['min_dc_edge_abs_ratio'] = min_abs_ratio
    write_netcdf(ds_out, out_filename)

    n_ocean = int(ocean_edge.sum())
    if n_ocean == 0:
        logger.info('dcEdge diagnostic: no ocean-interior edges found.')
        return

    min_found = float(ratio[ocean_edge].min())
    max_found = float(coarse_ratio[ocean_edge].max())
    logger.info(
        f'dcEdge diagnostic: {n_ocean} ocean-interior edges, '
        f'ratio range [{min_found:.3f}, {max_found:.3f}], '
        f'allowed [{min_ratio}, {max_ratio}].  The minimum is relative to '
        f'the ocean background, the maximum to the coarser of the ocean '
        f'background and final cell widths.'
    )

    dc_ocean = dc_edge[ocean_edge]
    background_ocean = background[ocean_edge]
    finest_background = float(background_ocean.min())
    shortest_edge = float(dc_ocean.min())
    abs_ratio = shortest_edge / finest_background
    logger.info(
        f'dcEdge CFL guard: shortest ocean edge {shortest_edge:.3f} km '
        f'against a finest ocean background of {finest_background:.3f} km, '
        f'ratio {abs_ratio:.3f}, minimum allowed {min_abs_ratio}.'
    )

    n_small = int(too_small.sum())
    n_large = int(too_large.sum())
    if abs_ratio < min_abs_ratio:
        index = int(np.argmin(dc_ocean))
        lon = float(np.mod(lon_edge[ocean_edge][index] + 180.0, 360.0) - 180.0)
        lat = float(lat_edge[ocean_edge][index])
        message = (
            f'The shortest edge in the culled ocean/sea-ice domain is '
            f'{shortest_edge:.3f} km, only {abs_ratio:.3f} times the '
            f'{finest_background:.3f} km finest ocean background, below the '
            f'{min_abs_ratio} minimum.  This sets the forward-run time step '
            f'(see {out_filename}).  Worst edge at lon={lon:.3f}, '
            f'lat={lat:.3f}.'
        )
        logger.error(message)
        raise ValueError(message)

    if n_small == 0 and n_large == 0:
        logger.info('dcEdge diagnostic passed.')
        return

    lines = []
    for label, mask, mask_ratio in [
        ('below min_dc_edge_ratio', too_small, ratio),
        ('above max_dc_edge_ratio', too_large, coarse_ratio),
    ]:
        count = int(mask.sum())
        if count == 0:
            continue
        lines.append(f'{count} ocean-interior edges {label}:')
        clusters = _cluster_violations(
            lat_edge[mask], lon_edge[mask], mask_ratio[mask]
        )
        for lon, lat, n_members, worst in clusters[:max_clusters]:
            lines.append(
                f'  lon={lon:8.2f} lat={lat:7.2f} n={n_members:5d} '
                f'worst ratio={worst:.3f}'
            )

    message = (
        'The culled ocean/sea-ice domain contains edges whose dcEdge '
        f'is out of bounds relative to the local cell width (see '
        f'{out_filename}).  Edges below the minimum usually mean that '
        'resolution intended for the land/river domain has leaked into '
        'the ocean:\n' + '\n'.join(lines)
    )
    logger.error(message)
    raise ValueError(message)


def check_ocean_dv_edge(
    ds_base_mesh,
    ocean_no_cavities_cull_mask,
    ds_sizing,
    min_abs_ratio,
    logger,
    out_filename='ocean_dv_edge_diagnostics.nc',
):
    """
    Check that the shortest ``dvEdge`` in the sea-ice domain, the ocean
    without ice-shelf cavities, is not too short for the sea-ice time step.

    ``dvEdge`` is the length of a cell side.  MPAS-Seaice's incremental
    remapping needs the distance ice travels in one dynamics time step to
    stay below the shortest side meeting at each vertex, so the shortest
    ``dvEdge`` in the domain limits the sea-ice time step much as the
    shortest ``dcEdge`` limits the ocean's (see
    :py:func:`check_ocean_dc_edge`).

    Edges are measured against the side of a regular hexagon whose
    cell-center spacing is the ocean background cell width, which is the
    background divided by sqrt(3), so a perfect hexagonal mesh has a ratio
    of 1.  Every edge of a kept cell is checked, including edges on the
    coastline, because sea-ice advection uses those too.  A diagnostics
    file with the per-edge ratio to the local background is written, and
    a ``ValueError`` is raised if the shortest edge, measured against the
    finest ocean background anywhere in the domain, falls below
    ``min_abs_ratio``.

    Parameters
    ----------
    ds_base_mesh : xarray.Dataset
        The base MPAS mesh, with ``dvEdge``, ``latEdge``, ``lonEdge``
        and ``cellsOnEdge``

    ocean_no_cavities_cull_mask : xarray.DataArray or numpy.ndarray
        The ocean-without-cavities cull mask on base-mesh cells (1 where
        cells are culled, 0 where they are kept as ocean and sea ice)

    ds_sizing : xarray.Dataset
        The unified sizing field, with ``ocean_background_cell_width``
        (km) on ``lat``/``lon`` coordinates (degrees)

    min_abs_ratio : float
        The minimum allowed ratio of the shortest ``dvEdge`` anywhere in
        the domain to the regular-hexagon side at the finest ocean
        background anywhere in it

    logger : logging.Logger
        The logger for summary output

    out_filename : str, optional
        The name of the diagnostics file to write

    Raises
    ------
    ValueError
        If the shortest edge violates the absolute bound
    """
    dv_edge = ds_base_mesh.dvEdge.values / 1e3
    lat_edge = np.degrees(ds_base_mesh.latEdge.values)
    lon_edge = np.degrees(ds_base_mesh.lonEdge.values)
    cells_on_edge = ds_base_mesh.cellsOnEdge.values

    kept = np.asarray(ocean_no_cavities_cull_mask) == 0

    # edges of kept cells, including those on the coastline
    exists = cells_on_edge > 0
    cells = np.maximum(cells_on_edge - 1, 0)
    domain_edge = np.any(exists & kept[cells], axis=1)

    background = _sample_nearest(
        ds_sizing.ocean_background_cell_width.values,
        ds_sizing.lat.values,
        ds_sizing.lon.values,
        lat_edge,
        lon_edge,
    )
    hexagon_side = background / np.sqrt(3.0)

    ratio = np.full(dv_edge.shape, np.nan)
    ratio[domain_edge] = dv_edge[domain_edge] / hexagon_side[domain_edge]

    ds_out = xr.Dataset()
    ds_out['oceanDomainEdgeMask'] = (
        ('nEdges',),
        domain_edge.astype(np.int32),
        {'long_name': 'mask of edges of kept sea-ice cells'},
    )
    ds_out['dvEdgeRatio'] = (
        ('nEdges',),
        ratio,
        {
            'long_name': 'ratio of dvEdge to the side of a regular hexagon '
            'at the ocean background cell width',
            'units': '1',
        },
    )
    ds_out.attrs['min_dv_edge_abs_ratio'] = min_abs_ratio
    write_netcdf(ds_out, out_filename)

    if not np.any(domain_edge):
        logger.info('dvEdge diagnostic: no sea-ice edges found.')
        return

    dv_domain = dv_edge[domain_edge]
    index = int(np.argmin(dv_domain))
    shortest_edge = float(dv_domain[index])
    finest_side = float(hexagon_side[domain_edge].min())
    abs_ratio = shortest_edge / finest_side
    lon = float(np.mod(lon_edge[domain_edge][index] + 180.0, 360.0) - 180.0)
    lat = float(lat_edge[domain_edge][index])
    logger.info(
        f'dvEdge CFL guard: shortest sea-ice edge {shortest_edge:.3f} '
        f'km at lon={lon:.3f}, lat={lat:.3f}, against a regular-hexagon '
        f'side of {finest_side:.3f} km at the finest ocean background, '
        f'ratio {abs_ratio:.3f}, minimum allowed {min_abs_ratio}.  The '
        f'sea-ice dynamics time step times the fastest ice speed must stay '
        f'below {shortest_edge:.3f} km.'
    )

    if abs_ratio < min_abs_ratio:
        message = (
            f'The shortest edge in the culled sea-ice domain is '
            f'{shortest_edge:.3f} km long, only {abs_ratio:.3f} times the '
            f'{finest_side:.3f} km side of a regular hexagon at the finest '
            f'ocean background, below the {min_abs_ratio} minimum.  This '
            f'sets the sea-ice time step (see {out_filename}).  Worst edge '
            f'at lon={lon:.3f}, lat={lat:.3f}.'
        )
        logger.error(message)
        raise ValueError(message)

    logger.info('dvEdge diagnostic passed.')


def _sample_nearest(field, lat, lon, lat_points, lon_points):
    """
    Sample a lat/lon field at scattered points via nearest neighbor.
    """
    dlat = lat[1] - lat[0]
    dlon = lon[1] - lon[0]
    lon_points = np.mod(lon_points - lon[0], 360.0) + lon[0]
    lat_index = np.clip(
        np.round((lat_points - lat[0]) / dlat).astype(int),
        0,
        lat.size - 1,
    )
    lon_index = np.clip(
        np.round((lon_points - lon[0]) / dlon).astype(int),
        0,
        lon.size - 1,
    )
    return field[lat_index, lon_index]


def _cluster_violations(lat, lon, ratio, radius_deg=2.0):
    """
    Greedily cluster violating edges by proximity for reporting.

    Returns a list of ``(lon, lat, count, worst_ratio)`` tuples sorted
    by how far the worst member deviates from 1.
    """
    lon = np.mod(lon + 180.0, 360.0) - 180.0
    deviation = np.abs(np.log(np.maximum(ratio, 1e-10)))
    order = np.argsort(-deviation)
    assigned = np.zeros(lat.size, dtype=bool)
    clusters = []
    for index in order:
        if assigned[index]:
            continue
        dlon = np.abs(lon - lon[index])
        dlon = np.minimum(dlon, 360.0 - dlon)
        dlat = np.abs(lat - lat[index])
        members = (dlon < radius_deg) & (dlat < radius_deg) & ~assigned
        assigned[members] = True
        clusters.append(
            (
                float(lon[index]),
                float(lat[index]),
                int(members.sum()),
                float(ratio[index]),
            )
        )
    return clusters
