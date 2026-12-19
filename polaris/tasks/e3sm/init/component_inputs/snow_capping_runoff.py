"""
The map that carries snow-capping (ice) runoff from the runoff grid to the
ocean, spread through the ocean only as far as it must be to keep a
reference runoff under a limit.

The reference is runoff over glaciated land, either at a uniform rate, when
the limit is a concentration factor -- the glaciated area that drains into
an ocean cell per unit of the cell's own area -- or weighted by snowfall,
when the limit is a flux density.  Outside Antarctica, the reference is first
routed over the land mesh to coastal outlets.

Every runoff cell enters the ocean at its nearest coastal ocean cell.  Each
ocean cell can take runoff up to the limit, and the runoff that arrives at
an entry cell fills the nearest ocean capacity by ocean distance -- shortest
paths through ocean cell centers -- with all entry cells filling together.
A few diffusion steps on the ocean graph then soften the edges of the
footprints that spread, without raising any cell above the limit.

Like :py:mod:`~polaris.tasks.e3sm.init.component_inputs.maps`, this module
takes and returns arrays and datasets and opens no file, so the algorithm is
unit testable without a work directory.  All areas are in steradians and all
distances in radians, on the unit sphere.
"""

import heapq
import logging
from dataclasses import dataclass

import numpy as np
import scipy.sparse
import xarray as xr
from scipy.spatial import cKDTree

#: The relative amount by which a concentration may exceed the limit before
#: the cell counts as over it, which absorbs round-off
OVER_LIMIT_TOLERANCE = 1e-6


@dataclass
class OceanGraph:
    """
    The ocean cells and the graph through their centers that runoff is
    spread on.

    Attributes
    ----------
    xyz : numpy.ndarray
        Cell centers on the unit sphere, shape ``(n_cells, 3)``

    area : numpy.ndarray
        Cell areas in steradians

    lat : numpy.ndarray
        Cell-center latitudes in radians

    coastal : numpy.ndarray
        Whether each cell borders land, where runoff can enter the ocean

    graph : scipy.sparse.csr_matrix
        Symmetric adjacency with the distance between neighbouring cell
        centers, in radians, as each edge's weight
    """

    xyz: np.ndarray
    area: np.ndarray
    lat: np.ndarray
    coastal: np.ndarray
    graph: scipy.sparse.csr_matrix

    @property
    def n_cells(self):
        """
        The number of ocean cells
        """
        return self.xyz.shape[0]


@dataclass
class Footprint:
    """
    Where the runoff that enters at one ocean cell is spread.

    Attributes
    ----------
    cells : numpy.ndarray
        The ocean cells that receive runoff

    weights : numpy.ndarray
        The fraction of the runoff each receives, summing to one

    reached_target : bool
        Whether the ocean the entry cell reaches has room for all its runoff
        under the limit
    """

    cells: np.ndarray
    weights: np.ndarray
    reached_target: bool = True


@dataclass
class SnowCappingMap:
    """
    The spreading of snow-capping runoff and the map built from it.

    Attributes
    ----------
    entry : numpy.ndarray
        The ocean cell where each runoff cell enters the ocean

    catchment : numpy.ndarray
        The reference runoff that enters at each ocean cell

    footprints : dict of {int: Footprint}
        The footprint of each entry cell with a nonzero catchment

    matrix : scipy.sparse.csr_matrix
        The map from runoff-cell flux density to ocean-cell flux density,
        shape ``(n_ocean, n_runoff)``

    concentration : numpy.ndarray
        The reference runoff each ocean cell receives per steradian of its
        area, in the units of the limit
    """

    entry: np.ndarray
    catchment: np.ndarray
    footprints: dict
    matrix: scipy.sparse.csr_matrix
    concentration: np.ndarray


def ocean_graph_from_mpas(ds_mesh, cut_latitude=None):
    """
    The ocean graph of a culled MPAS mesh.

    Parameters
    ----------
    ds_mesh : xarray.Dataset
        A culled ocean mesh with ``xCell``, ``yCell``, ``zCell``,
        ``areaCell``, ``latCell``, ``cellsOnCell``, ``nEdgesOnCell``,
        ``cellsOnEdge`` and ``dcEdge``

    cut_latitude : float, optional
        A latitude, in degrees, that no edge of the graph crosses

    Returns
    -------
    OceanGraph
        The ocean graph
    """
    xyz = np.stack(
        [ds_mesh[name].values for name in ('xCell', 'yCell', 'zCell')],
        axis=1,
    ).astype(float)
    radius = np.sqrt((xyz**2).sum(axis=1))
    sphere_radius = float(np.median(radius))
    xyz = xyz / radius[:, np.newaxis]
    n_cells = xyz.shape[0]

    cells_on_edge = ds_mesh.cellsOnEdge.values.astype(np.int64) - 1
    cells_on_edge[(cells_on_edge < 0) | (cells_on_edge >= n_cells)] = -1
    dc_edge = ds_mesh.dcEdge.values / sphere_radius
    lat = ds_mesh.latCell.values.astype(float)

    cells_on_cell = ds_mesh.cellsOnCell.values.astype(np.int64)
    n_edges_on_cell = ds_mesh.nEdgesOnCell.values
    max_edges = cells_on_cell.shape[1]
    valid_slot = np.arange(max_edges)[np.newaxis, :] < n_edges_on_cell[:, None]
    missing = (cells_on_cell < 1) | (cells_on_cell > n_cells)
    coastal = np.any(valid_slot & missing, axis=1)

    return build_ocean_graph(
        xyz=xyz,
        area=ds_mesh.areaCell.values / sphere_radius**2,
        lat=lat,
        coastal=coastal,
        cells_on_edge=cells_on_edge,
        dc_edge=dc_edge,
        cut_latitude=cut_latitude,
    )


def build_ocean_graph(
    xyz, area, lat, coastal, cells_on_edge, dc_edge, cut_latitude=None
):
    """
    An ocean graph from cell and edge arrays.

    Parameters
    ----------
    xyz : numpy.ndarray
        Cell centers on the unit sphere, shape ``(n_cells, 3)``

    area : numpy.ndarray
        Cell areas in steradians

    lat : numpy.ndarray
        Cell-center latitudes in radians

    coastal : numpy.ndarray
        Whether each cell borders land

    cells_on_edge : numpy.ndarray
        The two zero-based cells on each edge, shape ``(n_edges, 2)``, with
        -1 for a missing cell

    dc_edge : numpy.ndarray
        The distance between the two cell centers of each edge, in radians

    cut_latitude : float, optional
        A latitude, in degrees, that no edge of the graph crosses

    Returns
    -------
    OceanGraph
        The ocean graph
    """
    n_cells = xyz.shape[0]
    cell0 = cells_on_edge[:, 0]
    cell1 = cells_on_edge[:, 1]
    keep = (cell0 >= 0) & (cell1 >= 0)
    if cut_latitude is not None:
        south = lat < np.deg2rad(cut_latitude)
        keep &= south[np.maximum(cell0, 0)] == south[np.maximum(cell1, 0)]
    cell0 = cell0[keep]
    cell1 = cell1[keep]
    distance = dc_edge[keep]
    graph = scipy.sparse.csr_matrix(
        (
            np.concatenate([distance, distance]),
            (np.concatenate([cell0, cell1]), np.concatenate([cell1, cell0])),
        ),
        shape=(n_cells, n_cells),
    )
    return OceanGraph(
        xyz=np.asarray(xyz, dtype=float),
        area=np.asarray(area, dtype=float),
        lat=np.asarray(lat, dtype=float),
        coastal=np.asarray(coastal, dtype=bool),
        graph=graph,
    )


def glaciated_area(
    land_lon, land_lat, glacier_lon, glacier_lat, pct_glacier, landmask=None
):
    """
    The glaciated area of each runoff cell, from a regular latitude-longitude
    glacier dataset.

    Each source cell's glaciated area goes to the runoff cell whose center is
    nearest to its own.  On a Voronoi mesh that is the cell holding the
    source cell's center, so with source cells smaller than runoff cells this
    is close to a conservative remap.

    Parameters
    ----------
    land_lon, land_lat : numpy.ndarray
        Runoff-cell centers, in radians

    glacier_lon, glacier_lat : numpy.ndarray
        The 1D, evenly spaced cell-center longitudes and latitudes of the
        glacier dataset, in degrees

    pct_glacier : numpy.ndarray
        The glaciated percentage of each source cell, shape
        ``(n_lat, n_lon)``

    landmask : numpy.ndarray, optional
        Which source cells are land; others hold no glacier

    Returns
    -------
    numpy.ndarray
        The glaciated area of each runoff cell, in steradians
    """
    glacier_lat = np.asarray(glacier_lat, dtype=float)
    glacier_lon = np.asarray(glacier_lon, dtype=float)
    dlat = np.deg2rad(np.abs(glacier_lat[1] - glacier_lat[0]))
    dlon = np.deg2rad(np.abs(glacier_lon[1] - glacier_lon[0]))
    lat_rad = np.deg2rad(glacier_lat)
    row_area = dlon * (
        np.sin(np.minimum(lat_rad + 0.5 * dlat, 0.5 * np.pi))
        - np.sin(np.maximum(lat_rad - 0.5 * dlat, -0.5 * np.pi))
    )

    fraction = np.asarray(pct_glacier, dtype=float) / 100.0
    fraction = np.where(np.isfinite(fraction), fraction, 0.0)
    fraction = np.clip(fraction, 0.0, 1.0)
    if landmask is not None:
        fraction = np.where(np.asarray(landmask) > 0, fraction, 0.0)

    i_lat, i_lon = np.nonzero(fraction > 0.0)
    source_area = row_area[i_lat] * fraction[i_lat, i_lon]
    source_xyz = lon_lat_to_xyz(np.deg2rad(glacier_lon[i_lon]), lat_rad[i_lat])

    tree = cKDTree(lon_lat_to_xyz(land_lon, land_lat))
    _, nearest = tree.query(source_xyz)
    return np.bincount(nearest, weights=source_area, minlength=land_lon.size)


def find_entry_cells(land_xyz, ocean):
    """
    The nearest coastal ocean cell to each runoff cell.

    Parameters
    ----------
    land_xyz : numpy.ndarray
        Runoff-cell centers on the unit sphere, shape ``(n_runoff, 3)``

    ocean : OceanGraph
        The ocean graph

    Returns
    -------
    numpy.ndarray
        The ocean cell each runoff cell enters at
    """
    coastal = np.nonzero(ocean.coastal)[0]
    if coastal.size == 0:
        raise ValueError('The ocean mesh has no coastal cells.')
    tree = cKDTree(ocean.xyz[coastal])
    _, nearest = tree.query(land_xyz)
    return coastal[nearest]


def build_snow_capping_map(
    land_xyz,
    land_area,
    land_reference,
    ocean,
    limit,
    land_outlet=None,
    smoothing_steps=0,
    min_radius=0.0,
    logger=None,
):
    """
    Spread snow-capping runoff through the ocean under a limit on its flux
    density and build the map.

    The reference runoff is given as an amount per runoff cell, and the
    limit as that amount per unit of ocean area.  With the glaciated area
    of each cell as the reference, the limit is a concentration factor;
    with glaciated area times a snowfall rate, it is a flux density.

    Parameters
    ----------
    land_xyz : numpy.ndarray
        Runoff-cell centers on the unit sphere, shape ``(n_runoff, 3)``

    land_area : numpy.ndarray
        Runoff-cell areas in steradians

    land_reference : numpy.ndarray
        The reference runoff of each runoff cell, as an area in steradians
        times any rate

    ocean : OceanGraph
        The ocean graph

    limit : float
        The largest reference runoff any ocean cell may receive per
        steradian of its area

    land_outlet : numpy.ndarray, optional
        The runoff cell each runoff cell's reference runoff is routed to
        before it enters the ocean; by default each cell is its own outlet

    smoothing_steps : int, optional
        The number of diffusion steps that soften the edges of footprints

    min_radius : float, optional
        The ocean distance on the unit sphere within which every catchment
        spreads evenly by area

    logger : logging.Logger, optional
        A logger for progress

    Returns
    -------
    SnowCappingMap
        The spreading and the map
    """
    if logger is None:
        logger = logging.getLogger(__name__)

    if land_outlet is not None:
        land_reference = np.bincount(
            land_outlet, weights=land_reference, minlength=land_area.size
        )

    entry = find_entry_cells(land_xyz, ocean)
    catchment = np.bincount(
        entry, weights=land_reference, minlength=ocean.n_cells
    )

    footprints = fill_footprints(
        catchment=catchment,
        ocean=ocean,
        limit=limit,
        min_radius=min_radius,
        logger=logger,
    )

    smoothing = None
    if smoothing_steps > 0:
        region = smoothing_region(footprints, ocean, smoothing_steps)
        logger.info(
            f'  smoothing {smoothing_steps} steps over {region.sum()} cells'
        )
        smoothing = smoothing_matrix(ocean, region, smoothing_steps)

    matrix = assemble_matrix(
        entry=entry,
        footprints=footprints,
        land_area=land_area,
        ocean_area=ocean.area,
        smoothing=smoothing,
    )
    concentration = matrix @ (land_reference / land_area)
    return SnowCappingMap(
        entry=entry,
        catchment=catchment,
        footprints=footprints,
        matrix=matrix,
        concentration=concentration,
    )


def route_to_outlets(cells_on_cell, n_edges_on_cell, elevation, unrouted):
    """
    The coastal outlet each land cell drains to, by priority-flood over the
    land mesh.

    Flooding starts from the coastal land cells, those with a missing
    neighbour, and works inland in order of elevation.  Each cell reached
    for the first time drains to the cell it was reached from and takes the
    larger of its own elevation and that cell's, which fills pits and gives
    every cell a path to the coast in one pass.

    Parameters
    ----------
    cells_on_cell : numpy.ndarray
        Zero-based neighbours of each land cell, shape
        ``(n_cells, max_edges)``, with -1 where a neighbour is not land

    n_edges_on_cell : numpy.ndarray
        The number of neighbour slots each cell uses

    elevation : numpy.ndarray
        The surface elevation of each land cell

    unrouted : numpy.ndarray
        Cells that are their own outlets and neither drain nor receive
        drainage

    Returns
    -------
    numpy.ndarray
        The land cell each land cell drains to
    """
    n_cells, max_edges = cells_on_cell.shape
    valid_slot = np.arange(max_edges)[np.newaxis, :] < n_edges_on_cell[:, None]
    neighbours = np.where(valid_slot, cells_on_cell, -1)
    coastal = np.any(valid_slot & (cells_on_cell < 0), axis=1) & ~unrouted

    downstream = np.full(n_cells, -1, dtype=np.int64)
    visited = unrouted.copy()
    filled = np.asarray(elevation, dtype=float).copy()
    neighbour_lists = neighbours.tolist()
    filled_list = filled.tolist()
    visited_list = visited.tolist()
    downstream_list = downstream.tolist()

    seeds = np.nonzero(coastal)[0].tolist()
    heap = [(filled_list[cell], cell) for cell in seeds]
    for cell in seeds:
        visited_list[cell] = True
    heapq.heapify(heap)
    order = []
    while heap:
        level, cell = heapq.heappop(heap)
        order.append(cell)
        for neighbour in neighbour_lists[cell]:
            if neighbour < 0 or visited_list[neighbour]:
                continue
            visited_list[neighbour] = True
            downstream_list[neighbour] = cell
            filled_list[neighbour] = max(filled_list[neighbour], level)
            heapq.heappush(heap, (filled_list[neighbour], neighbour))

    outlet = np.arange(n_cells)
    downstream = np.array(downstream_list, dtype=np.int64)
    # cells are popped after the cell they drain to, so one pass in pop
    # order resolves every path
    for cell in order:
        below = downstream[cell]
        if below >= 0:
            outlet[cell] = outlet[below]
    return outlet


def outlets_from_network(
    land_xyz, network_xyz, network_id, downstream_id, tolerance=1e-6
):
    """
    The outlet each land cell drains to along a river network, such as
    MOSART's ``ID`` and ``dnID``.

    Parameters
    ----------
    land_xyz : numpy.ndarray
        Unit-sphere Cartesian centers of the land cells, shape
        ``(n_cells, 3)``

    network_xyz : numpy.ndarray
        Unit-sphere Cartesian centers of the network's cells, which must be
        the land cells in any order

    network_id : numpy.ndarray
        The ID of each network cell

    downstream_id : numpy.ndarray
        The ID of the cell each network cell drains to; any value that is
        not an ID (MOSART uses -9999) marks an outlet

    tolerance : float, optional
        The largest distance on the unit sphere between a network cell's
        center and its land cell's center

    Returns
    -------
    numpy.ndarray
        The land cell each land cell drains to
    """
    n_cells = land_xyz.shape[0]
    if network_xyz.shape[0] != n_cells:
        raise ValueError(
            f'The river network has {network_xyz.shape[0]} cells but the '
            f'land mesh has {n_cells}.'
        )
    distance, land_cell = cKDTree(land_xyz).query(network_xyz)
    if distance.max() > tolerance:
        raise ValueError(
            f'A river-network cell is {distance.max():.3g} from the nearest '
            f'land cell center, more than the tolerance {tolerance:.3g}.'
        )
    if np.unique(land_cell).size != n_cells:
        raise ValueError(
            'River-network cells do not match land cells one to one.'
        )

    network_id = np.asarray(network_id).astype(np.int64)
    downstream_id = np.asarray(downstream_id).astype(np.int64)
    sorter = np.argsort(network_id)
    position = np.searchsorted(network_id, downstream_id, sorter=sorter)
    position = np.minimum(position, n_cells - 1)
    is_cell = network_id[sorter[position]] == downstream_id
    downstream_network = np.where(is_cell, sorter[position], -1)

    downstream = np.arange(n_cells)
    has_downstream = downstream_network >= 0
    downstream[land_cell[has_downstream]] = land_cell[
        downstream_network[has_downstream]
    ]

    # pointer jumping: each pass doubles the path length followed
    outlet = downstream
    for _ in range(64):
        next_outlet = outlet[outlet]
        if np.array_equal(next_outlet, outlet):
            return outlet
        outlet = next_outlet
    raise ValueError('The river network has a cycle.')


def fill_footprints(catchment, ocean, limit, min_radius=0.0, logger=None):
    """
    Give each entry cell a footprint by filling the nearest ocean capacity.

    Each ocean cell can take runoff up to ``limit`` times its own area.
    Every entry cell with a catchment expands through the ocean in order of
    ocean distance, as in Dijkstra's algorithm, and all of them expand
    together: whichever source is closest to a cell with capacity
    left claims it, until the source's catchment is placed.  No cell goes
    over the limit, so no resizing is needed.

    Within ``min_radius`` of its entry cell, a source spreads evenly by
    area: it claims its catchment times the cell's share of the ocean area
    within ``min_radius``, or the cell's remaining capacity if that is less.
    A catchment that fits there under the limit goes no farther.  Beyond
    ``min_radius``, a source claims whole remaining capacity.  With
    ``min_radius`` zero, a source that fits in its own cell stays there.

    Parameters
    ----------
    catchment : numpy.ndarray
        The reference runoff entering at each ocean cell

    ocean : OceanGraph
        The ocean graph

    limit : float
        The largest reference runoff any ocean cell may receive per
        steradian of its area

    min_radius : float, optional
        The ocean distance on the unit sphere within which every source
        spreads evenly by area

    logger : logging.Logger, optional
        A logger for progress

    Returns
    -------
    dict of {int: Footprint}
        The footprint of each entry cell with a nonzero catchment
    """
    if logger is None:
        logger = logging.getLogger(__name__)

    indptr = ocean.graph.indptr.tolist()
    indices = ocean.graph.indices.tolist()
    weights = ocean.graph.data.tolist()
    area = ocean.area.tolist()
    capacity = (limit * ocean.area).tolist()

    sources = np.nonzero(catchment > 0.0)[0].tolist()
    remaining = {source: float(catchment[source]) for source in sources}
    # the claim per steradian within min_radius of each source
    even_rate = {}
    if min_radius > 0.0:
        min_area = _area_within(sources, ocean, min_radius)
        even_rate = {
            source: catchment[source] / min_area[source] for source in sources
        }
    tolerance = {source: 1e-12 * catchment[source] for source in sources}
    claims: dict = {source: ([], []) for source in sources}
    n_cells = ocean.n_cells
    settled = set()
    heap = [(0.0, source, source) for source in sources]
    heapq.heapify(heap)
    pops = 0
    while heap:
        distance, source, cell = heapq.heappop(heap)
        if remaining[source] <= tolerance[source]:
            continue
        key = source * n_cells + cell
        if key in settled:
            continue
        settled.add(key)
        pops += 1
        if capacity[cell] > 0.0:
            take = min(capacity[cell], remaining[source])
            if distance <= min_radius and source in even_rate:
                take = min(take, even_rate[source] * area[cell])
            capacity[cell] -= take
            remaining[source] -= take
            claims[source][0].append(cell)
            claims[source][1].append(take)
            if remaining[source] <= tolerance[source]:
                continue
        for k in range(indptr[cell], indptr[cell + 1]):
            neighbor = indices[k]
            if source * n_cells + neighbor not in settled:
                heapq.heappush(heap, (distance + weights[k], source, neighbor))

    footprints = {}
    unreached = 0
    for source in sources:
        cells, amounts = claims[source]
        amounts = np.array(amounts)
        reached = remaining[source] <= tolerance[source]
        if not reached:
            unreached += 1
        footprints[source] = Footprint(
            cells=np.array(cells, dtype=np.int64),
            weights=amounts / amounts.sum(),
            reached_target=reached,
        )
    spreading = sum(fp.cells.size > 1 for fp in footprints.values())
    logger.info(
        f'  {len(sources)} entry cells receive runoff; {spreading} of them '
        f'spread it; {pops} cells settled'
    )
    if unreached:
        logger.warning(
            f'  {unreached} entry cells reach too little ocean to get under '
            f'the limit.'
        )
    return footprints


def smoothing_matrix(ocean, region, steps, beta=0.5):
    """
    ``steps`` explicit diffusion steps on the ocean graph, restricted to the
    edges with both cells in ``region``.

    Each step is ``A_i c_i' = A_i c_i + sum_j w_ij (c_j - c_i)`` on
    concentration ``c``, with ``w_ij = beta min(A_i, A_j) / max_degree``.
    The weights are symmetric, so runoff is conserved exactly, and they sum
    to at most ``beta A_i`` in each cell, so each new value is a convex
    combination of old ones and no cell can rise above the largest
    concentration it started with.

    Parameters
    ----------
    ocean : OceanGraph
        The ocean graph

    region : numpy.ndarray
        Which cells take part in smoothing

    steps : int
        The number of diffusion steps

    beta : float, optional
        The fraction of each cell's area its weights may sum to, at most 1

    Returns
    -------
    scipy.sparse.csr_matrix
        The ``steps``-fold diffusion operator on concentration
    """
    n_cells = ocean.n_cells
    if steps <= 0:
        return scipy.sparse.identity(n_cells, format='csr')
    graph = ocean.graph.tocoo()
    keep = region[graph.row] & region[graph.col]
    row = graph.row[keep]
    col = graph.col[keep]
    max_degree = np.diff(ocean.graph.indptr).max()
    weight = beta * np.minimum(ocean.area[row], ocean.area[col]) / max_degree
    off_diagonal = weight / ocean.area[row]
    diagonal = 1.0 - np.bincount(row, weights=off_diagonal, minlength=n_cells)
    step = scipy.sparse.csr_matrix(
        (
            np.concatenate([off_diagonal, diagonal]),
            (
                np.concatenate([row, np.arange(n_cells)]),
                np.concatenate([col, np.arange(n_cells)]),
            ),
        ),
        shape=(n_cells, n_cells),
    )
    result = step
    for _ in range(steps - 1):
        result = step @ result
    return scipy.sparse.csr_matrix(result)


def smoothing_region(footprints, ocean, steps):
    """
    The cells that take part in smoothing: those holding runoff from any
    source, dilated by ``steps`` cells.

    Parameters
    ----------
    footprints : dict of {int: Footprint}
        The footprint of each entry cell

    ocean : OceanGraph
        The ocean graph

    steps : int
        The number of cells to dilate by

    Returns
    -------
    numpy.ndarray
        Which cells take part in smoothing
    """
    region = np.zeros(ocean.n_cells, dtype=bool)
    for footprint in footprints.values():
        region[footprint.cells] = True
    adjacency = ocean.graph.astype(bool)
    for _ in range(steps):
        region = region | (adjacency @ region)
    return region


def assemble_matrix(entry, footprints, land_area, ocean_area, smoothing=None):
    """
    The map from runoff-cell flux density to ocean-cell flux density.

    Each runoff cell's runoff is spread over the footprint of the cell where
    it enters the ocean, or put in that cell alone if it has no footprint.
    The weights of each runoff cell sum to one, so with ocean-cell areas
    ``A_b`` and runoff-cell areas ``A_a``, ``sum_b S[b, a] A_b = A_a``.

    Parameters
    ----------
    entry : numpy.ndarray
        The ocean cell each runoff cell enters at

    footprints : dict of {int: Footprint}
        The footprint of each entry cell that has one

    land_area : numpy.ndarray
        Runoff-cell areas in steradians

    ocean_area : numpy.ndarray
        Ocean-cell areas in steradians

    smoothing : scipy.sparse.spmatrix, optional
        An operator on ocean concentration applied after spreading

    Returns
    -------
    scipy.sparse.csr_matrix
        The map, shape ``(n_ocean, n_runoff)``
    """
    n_ocean = ocean_area.size
    n_land = land_area.size

    # spread: one row per entry cell, holding where its runoff goes
    spread_rows = [np.arange(n_ocean)]
    spread_cols = [np.arange(n_ocean)]
    spread_vals = [np.ones(n_ocean)]
    has_footprint = np.zeros(n_ocean, dtype=bool)
    for source, footprint in footprints.items():
        has_footprint[source] = True
        spread_rows.append(np.full(footprint.cells.size, source))
        spread_cols.append(footprint.cells)
        spread_vals.append(footprint.weights)
    spread_vals[0] = np.where(has_footprint, 0.0, 1.0)
    spread = scipy.sparse.csr_matrix(
        (
            np.concatenate(spread_vals),
            (np.concatenate(spread_rows), np.concatenate(spread_cols)),
        ),
        shape=(n_ocean, n_ocean),
    )
    spread.eliminate_zeros()

    # enter: runoff cell to entry cell, carrying the runoff cell's area
    enter = scipy.sparse.csr_matrix(
        (land_area, (entry, np.arange(n_land))), shape=(n_ocean, n_land)
    )
    # from entry-cell runoff to ocean concentration, which is small, before
    # it is expanded to every runoff cell
    spread_concentration = scipy.sparse.diags(1.0 / ocean_area) @ spread.T
    if smoothing is not None:
        spread_concentration = smoothing @ spread_concentration
    matrix = scipy.sparse.csr_matrix(spread_concentration) @ enter
    return scipy.sparse.csr_matrix(matrix)


def conservation_error(matrix, land_area, ocean_area):
    """
    The largest relative error in the runoff each runoff cell delivers.

    Parameters
    ----------
    matrix : scipy.sparse.spmatrix
        The map, shape ``(n_ocean, n_runoff)``

    land_area : numpy.ndarray
        Runoff-cell areas in steradians

    ocean_area : numpy.ndarray
        Ocean-cell areas in steradians

    Returns
    -------
    float
        The largest relative error over runoff cells
    """
    delivered = matrix.T @ ocean_area
    return float(np.abs(delivered / land_area - 1.0).max())


def map_dataset(matrix, ds_land_scrip, ds_ocean_scrip, attrs=None):
    """
    A mapping file in the layout CIME reads.

    Parameters
    ----------
    matrix : scipy.sparse.spmatrix
        The map, shape ``(n_ocean, n_runoff)``

    ds_land_scrip : xarray.Dataset
        The SCRIP description of the runoff grid (the source, ``a``)

    ds_ocean_scrip : xarray.Dataset
        The SCRIP description of the ocean grid (the destination, ``b``)

    attrs : dict, optional
        Global attributes to add

    Returns
    -------
    xarray.Dataset
        The mapping file's contents
    """
    coo = scipy.sparse.coo_matrix(matrix)
    order = np.lexsort((coo.row, coo.col))
    ds = xr.Dataset()
    for suffix, ds_scrip, direction in (
        ('a', ds_land_scrip, 'input'),
        ('b', ds_ocean_scrip, 'output'),
    ):
        _add_grid(ds, ds_scrip, suffix, direction)

    ds['S'] = ('n_s', coo.data[order])
    ds.S.attrs['long_name'] = 'sparse matrix for mapping S:a->b'
    ds['col'] = ('n_s', (coo.col[order] + 1).astype(np.int32))
    ds.col.attrs['long_name'] = 'column corresponding to matrix elements'
    ds['row'] = ('n_s', (coo.row[order] + 1).astype(np.int32))
    ds.row.attrs['long_name'] = 'row corresponding to matrix elements'
    if attrs is not None:
        ds.attrs.update(attrs)
    return ds


def lon_lat_to_xyz(lon, lat):
    """
    Points on the unit sphere from longitudes and latitudes in radians.
    """
    lon = np.asarray(lon, dtype=float)
    lat = np.asarray(lat, dtype=float)
    return np.stack(
        [np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)],
        axis=-1,
    )


def _area_within(sources, ocean, radius):
    """
    The ocean area within ``radius`` of each source, by ocean distance.
    """
    indptr = ocean.graph.indptr.tolist()
    indices = ocean.graph.indices.tolist()
    weights = ocean.graph.data.tolist()
    area = ocean.area.tolist()
    within = {}
    for source in sources:
        total = 0.0
        settled = set()
        heap = [(0.0, source)]
        while heap:
            distance, cell = heapq.heappop(heap)
            if cell in settled:
                continue
            settled.add(cell)
            total += area[cell]
            for k in range(indptr[cell], indptr[cell + 1]):
                neighbor = indices[k]
                next_distance = distance + weights[k]
                if neighbor not in settled and next_distance <= radius:
                    heapq.heappush(heap, (next_distance, neighbor))
        within[source] = total
    return within


def _add_grid(ds, ds_scrip, suffix, direction):
    """
    Add one side's grid description to a mapping file.
    """
    n = ds_scrip.sizes['grid_size']
    n_dim = f'n_{suffix}'
    nv_dim = f'nv_{suffix}'
    to_degrees = _scrip_to_degrees(ds_scrip.grid_center_lat)
    ds[f'xc_{suffix}'] = (n_dim, to_degrees * ds_scrip.grid_center_lon.values)
    ds[f'yc_{suffix}'] = (n_dim, to_degrees * ds_scrip.grid_center_lat.values)
    ds[f'xv_{suffix}'] = (
        (n_dim, nv_dim),
        to_degrees * ds_scrip.grid_corner_lon.values,
    )
    ds[f'yv_{suffix}'] = (
        (n_dim, nv_dim),
        to_degrees * ds_scrip.grid_corner_lat.values,
    )
    if 'grid_imask' in ds_scrip:
        mask = ds_scrip.grid_imask.values.astype(np.int32)
    else:
        mask = np.ones(n, dtype=np.int32)
    ds[f'mask_{suffix}'] = (n_dim, mask)
    ds[f'area_{suffix}'] = (n_dim, ds_scrip.grid_area.values)
    ds[f'frac_{suffix}'] = (n_dim, np.ones(n))
    for name, long_name, units in (
        ('xc', 'longitude of grid cell center', 'degrees east'),
        ('yc', 'latitude of grid cell center', 'degrees north'),
        ('xv', 'longitude of grid cell verticies', 'degrees east'),
        ('yv', 'latitude of grid cell verticies', 'degrees north'),
        ('mask', 'domain mask', None),
        ('area', 'area of cell', None),
        ('frac', 'fraction of domain intersection', None),
    ):
        var = ds[f'{name}_{suffix}']
        var.attrs['long_name'] = f'{long_name} ({direction})'
        if units is not None:
            var.attrs['units'] = units
    rank = 'src_grid_rank' if suffix == 'a' else 'dst_grid_rank'
    dims = 'src_grid_dims' if suffix == 'a' else 'dst_grid_dims'
    ds[dims] = (rank, np.array([n], dtype=np.int32))


def _scrip_to_degrees(grid_center_lat):
    """
    The factor that converts SCRIP coordinates to degrees.
    """
    units = grid_center_lat.attrs.get('units', 'radians')
    if units.startswith('deg'):
        return 1.0
    return 180.0 / np.pi
