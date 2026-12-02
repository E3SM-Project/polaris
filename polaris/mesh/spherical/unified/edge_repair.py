"""
Repair short ocean and sea-ice edges in a unified JIGSAW triangulation.

The shortest edge between two ocean cells (``dcEdge``) sets the ocean time
step, and the shortest cell side in the sea-ice domain (``dvEdge``) sets
the sea-ice time step.  JIGSAW occasionally leaves both too short, and its
optimizer never revisits them: a node is only activated when it moved
recently or an adjacent triangle is badly shaped by its cost function, and
the triangles around these edges are not.

A short ``dcEdge`` sits in a small compressed patch, usually two adjacent
pentagons.  It is repaired by collapsing it to its midpoint, as JIGSAW's
own edge collapse ("zip") would have done had it visited the patch.  A
short ``dvEdge`` comes from two triangles whose opposite angles are close
to 180 degrees.  It is repaired by re-optimizing the triangles around it
with JIGSAW's ``skew-cos`` cost, which penalizes those angles, and a
``qlim`` high enough to activate them.

A river constraint edge can also be left non-Delaunay, because JIGSAW
cannot flip it, and the MPAS cells on either side of it then fold.  It is
repaired by flipping it to the other diagonal of its two triangles, which
is no longer a constraint, and re-optimizing around it.

Every time, every node more than a few rings from a repair, and every node
on a remaining river constraint, is pinned, and JIGSAW is run again with
mesh generation off.  The rest of the mesh is unchanged.
"""

import copy
import os
import shutil
import time

import numpy as np
import xarray as xr
from mpas_tools.logging import check_call

from polaris.mesh.spherical.jigsaw import import_jigsawpy, write_jigsaw_config


class EdgeRepairSettings:
    """
    Floors and repair settings for short ocean and sea-ice edges

    Attributes
    ----------
    min_dc_edge_abs_ratio : float
        The floor on the shortest ocean ``dcEdge`` over the finest ocean
        background

    dc_edge_repair_ratio : float
        Ocean edges with a ``dcEdge`` ratio below this are collapsed

    dc_edge_repair_rings : int
        Nodes more than this many rings from a collapse are pinned

    min_dv_edge_abs_ratio : float
        The floor on the shortest sea-ice ``dvEdge`` over the side of a
        regular hexagon at the finest ocean background

    dv_edge_repair_ratio : float
        Sea-ice edges with a ``dvEdge`` ratio below this are re-optimized

    dv_edge_repair_rings : int
        Nodes more than this many rings from a short ``dvEdge`` are pinned

    dv_edge_repair_optm_cost : str
        The JIGSAW cost function for re-optimizing short ``dvEdge``

    dv_edge_repair_optm_qlim : float
        The JIGSAW ``optm_qlim`` for re-optimizing short ``dvEdge``

    max_rounds : int
        The maximum number of repair rounds

    ocean_rings : int
        The number of rings of nodes around the sizing field's ocean that
        also count as ocean, so the checked edges include every edge the
        cull keeps
    """

    def __init__(
        self,
        min_dc_edge_abs_ratio,
        dc_edge_repair_ratio,
        dc_edge_repair_rings,
        min_dv_edge_abs_ratio,
        dv_edge_repair_ratio,
        dv_edge_repair_rings,
        dv_edge_repair_optm_cost,
        dv_edge_repair_optm_qlim,
        max_rounds,
        ocean_rings,
    ):
        self.min_dc_edge_abs_ratio = min_dc_edge_abs_ratio
        self.dc_edge_repair_ratio = dc_edge_repair_ratio
        self.dc_edge_repair_rings = dc_edge_repair_rings
        self.min_dv_edge_abs_ratio = min_dv_edge_abs_ratio
        self.dv_edge_repair_ratio = dv_edge_repair_ratio
        self.dv_edge_repair_rings = dv_edge_repair_rings
        self.dv_edge_repair_optm_cost = dv_edge_repair_optm_cost
        self.dv_edge_repair_optm_qlim = dv_edge_repair_optm_qlim
        self.max_rounds = max_rounds
        self.ocean_rings = ocean_rings

    @classmethod
    def from_config(cls, config):
        """
        Read the settings from the ``[unified_base_mesh]`` config section

        Parameters
        ----------
        config : polaris.config.PolarisConfigParser
            The config for one unified mesh

        Returns
        -------
        settings : EdgeRepairSettings
            The settings
        """
        section = config['unified_base_mesh']
        return cls(
            min_dc_edge_abs_ratio=section.getfloat('min_dc_edge_abs_ratio'),
            dc_edge_repair_ratio=section.getfloat('dc_edge_repair_ratio'),
            dc_edge_repair_rings=section.getint('dc_edge_repair_rings'),
            min_dv_edge_abs_ratio=section.getfloat('min_dv_edge_abs_ratio'),
            dv_edge_repair_ratio=section.getfloat('dv_edge_repair_ratio'),
            dv_edge_repair_rings=section.getint('dv_edge_repair_rings'),
            dv_edge_repair_optm_cost=section.get('dv_edge_repair_optm_cost'),
            dv_edge_repair_optm_qlim=section.getfloat(
                'dv_edge_repair_optm_qlim'
            ),
            max_rounds=section.getint('edge_repair_max_rounds'),
            ocean_rings=section.getint('edge_repair_ocean_rings'),
        )


def repair_short_edges(opts, sizing_filename, settings, logger):
    """
    Check the shortest ocean and sea-ice edges of a JIGSAW mesh and repair
    short ones.

    An ocean node is in the sizing field's ``effective_ocean_mask`` or
    within ``settings.ocean_rings`` rings of a node that is.  An ocean edge
    has both nodes in the ocean, and its ``dcEdge`` ratio is its length
    over the finest ``ocean_background_cell_width`` at the midpoints of all
    ocean edges.  A sea-ice edge has at least one ocean node, as a
    coastline cell side does.  Its ``dvEdge`` ratio is the length of the
    cell side, between the circumcenters of its two triangles, over the
    side of a regular hexagon at the finest ocean background of sea-ice
    edges.  These are the quantities the cull's ``min_dc_edge_abs_ratio``
    and ``min_dv_edge_abs_ratio`` checks measure.

    Each round collapses ocean edges with a ``dcEdge`` ratio below
    ``settings.dc_edge_repair_ratio``, then re-optimizes the triangles
    around sea-ice edges with a ``dvEdge`` ratio below
    ``settings.dv_edge_repair_ratio``.  Rounds stop when no edge needs
    repair, or after ``settings.max_rounds``.  If no edge needs repair, the
    mesh file is left as JIGSAW wrote it.  Otherwise the original is kept as
    ``<mesh>_unrepaired`` beside it, and the repaired mesh takes its name.

    Parameters
    ----------
    opts : polaris.mesh.spherical.jigsaw.JigsawOptions
        The JIGSAW options that generated the mesh.  ``opts.mesh_file``
        is read, and replaced by the repaired mesh if a repair is needed.
        Each pass reuses the geometry, sizing function, optimization
        settings and thread count, except as described above.

    sizing_filename : str
        The unified sizing field, with ``effective_ocean_mask`` and
        ``ocean_background_cell_width`` (km) on ``lat``/``lon`` (degrees)

    settings : EdgeRepairSettings
        The floors and repair settings

    logger : logging.Logger
        The logger for output

    Raises
    ------
    ValueError
        If the shortest ocean ``dcEdge`` or sea-ice ``dvEdge`` is below its
        floor after the last round
    """
    jigsawpy = import_jigsawpy()
    with xr.open_dataset(sizing_filename) as ds:
        sizing = OceanSizing(
            ocean_mask=ds.effective_ocean_mask.values.astype(bool),
            ocean_background=ds.ocean_background_cell_width.values.astype(
                np.float64
            ),
            lat=ds.lat.values,
            lon=ds.lon.values,
        )

    mesh_file = opts.mesh_file
    current_file = mesh_file
    for round_index in range(settings.max_rounds + 1):
        mesh = _load_mesh(jigsawpy, current_file)
        n_non_delaunay = _count_non_delaunay(mesh)
        edges = measure_edges(
            mesh['points'], mesh['tria'], sizing, settings.ocean_rings
        )
        short_dc, short_dv = _short_edges(edges, settings)
        _log_edges(edges, settings, short_dc, short_dv, logger)
        logger.info(f'Non-Delaunay river constraint edges: {n_non_delaunay}.')
        if round_index == settings.max_rounds:
            break
        if (
            not np.any(short_dc)
            and not np.any(short_dv)
            and n_non_delaunay == 0
        ):
            break

        repaired = False
        if n_non_delaunay > 0:
            new_file = _repair_non_delaunay(
                jigsawpy, opts, mesh, settings, round_index, logger
            )
            if new_file is not None:
                repaired = True
                current_file = new_file
                mesh = _load_mesh(jigsawpy, current_file)
                edges = measure_edges(
                    mesh['points'], mesh['tria'], sizing, settings.ocean_rings
                )
                short_dc, short_dv = _short_edges(edges, settings)
        if np.any(short_dc):
            new_file = _repair_dc_edges(
                jigsawpy, opts, mesh, edges, short_dc, settings,
                round_index, logger,
            )  # fmt: skip
            if new_file is not None:
                repaired = True
                current_file = new_file
                mesh = _load_mesh(jigsawpy, current_file)
                edges = measure_edges(
                    mesh['points'], mesh['tria'], sizing, settings.ocean_rings
                )
                _, short_dv = _short_edges(edges, settings)
        if np.any(short_dv):
            current_file = _repair_dv_edges(
                jigsawpy, opts, mesh, edges, short_dv, settings,
                round_index, logger,
            )  # fmt: skip
            repaired = True
        if not repaired:
            logger.info('  None of the short edges can be repaired.')
            break

    if current_file != mesh_file:
        base, ext = os.path.splitext(mesh_file)
        shutil.move(mesh_file, f'{base}_unrepaired{ext}')
        shutil.copyfile(current_file, mesh_file)
    else:
        logger.info('  No repair needed; the mesh is as JIGSAW wrote it.')

    _check_floors(edges, settings, n_non_delaunay)


class OceanSizing:
    """
    Nearest-neighbor lookups of the ocean mask and background on a regular,
    periodic lat/lon grid

    Parameters
    ----------
    ocean_mask : numpy.ndarray
        Whether each grid cell is ocean, with dimensions ``(lat, lon)``

    ocean_background : numpy.ndarray
        The ocean background cell width (km), with dimensions
        ``(lat, lon)``

    lat, lon : numpy.ndarray
        Grid-cell centers in degrees, evenly spaced
    """

    def __init__(self, ocean_mask, ocean_background, lat, lon):
        self.ocean_mask = ocean_mask
        self.ocean_background = ocean_background
        self.lat0 = float(lat[0])
        self.dlat = float(lat[1] - lat[0])
        self.nlat = lat.size
        self.lon0 = float(lon[0])
        self.dlon = float(lon[1] - lon[0])
        self.nlon = lon.size

    def ocean(self, lat, lon):
        """Whether points (degrees) are ocean"""
        lat_index, lon_index = self._index(lat, lon)
        return self.ocean_mask[lat_index, lon_index]

    def background(self, lat, lon):
        """The ocean background cell width (km) at points (degrees)"""
        lat_index, lon_index = self._index(lat, lon)
        return self.ocean_background[lat_index, lon_index]

    def _index(self, lat, lon):
        lat_index = np.clip(
            np.round((lat - self.lat0) / self.dlat).astype(np.int64),
            0,
            self.nlat - 1,
        )
        lon_index = np.mod(
            np.round((lon - self.lon0) / self.dlon).astype(np.int64),
            self.nlon,
        )
        return lat_index, lon_index


class MeshEdges:
    """
    The edges of a spherical triangulation, measured for the repair

    Attributes
    ----------
    nodes : numpy.ndarray
        The two nodes (cell centers) of each edge, shape (n_edges, 2)

    apexes : numpy.ndarray
        The node opposite each edge in each of its two triangles, shape
        (n_edges, 2)

    ocean : numpy.ndarray
        Whether both nodes of each edge are ocean

    sea_ice : numpy.ndarray
        Whether at least one node of each edge is ocean

    dc_length, dv_length : numpy.ndarray
        Arc lengths of each edge (``dcEdge``) and of its dual cell side
        (``dvEdge``), in the units of the mesh

    dc_ratio : numpy.ndarray
        ``dc_length`` over ``dc_finest``

    dv_ratio : numpy.ndarray
        ``dv_length`` over the side of a regular hexagon at ``dv_finest``

    lat, lon : numpy.ndarray
        Edge midpoints in degrees

    dc_finest, dv_finest : float
        The finest ocean background at the midpoints of the ocean and the
        sea-ice edges
    """

    def __init__(
        self,
        nodes,
        apexes,
        ocean,
        sea_ice,
        dc_length,
        dv_length,
        lat,
        lon,
        dc_finest,
        dv_finest,
    ):
        self.nodes = nodes
        self.apexes = apexes
        self.ocean = ocean
        self.sea_ice = sea_ice
        self.dc_length = dc_length
        self.dv_length = dv_length
        self.lat = lat
        self.lon = lon
        self.dc_finest = dc_finest
        self.dv_finest = dv_finest
        self.dc_ratio = dc_length / dc_finest
        self.dv_ratio = dv_length / (dv_finest / np.sqrt(3.0))


class CollapsedMesh:
    """
    A triangulation after collapsing short edges

    Attributes
    ----------
    points : numpy.ndarray
        Node coordinates, shape (n_nodes, 3)

    tria : numpy.ndarray
        Triangle node indices, shape (n_tria, 3)

    edge2 : numpy.ndarray
        Constraint edge node indices, shape (n_edge2, 2)

    centers : numpy.ndarray
        The surviving node of each collapse

    n_collapsed : int
        The number of edges collapsed

    n_skipped : int
        The number of edges not collapsed
    """

    def __init__(self, points, tria, edge2, centers, n_collapsed, n_skipped):
        self.points = points
        self.tria = tria
        self.edge2 = edge2
        self.centers = centers
        self.n_collapsed = n_collapsed
        self.n_skipped = n_skipped


def measure_edges(points, tria, sizing, ocean_rings=0):
    """
    Measure the edges of a closed spherical triangulation and their duals.

    A node is ocean if it is in the sizing field's ocean mask, or within
    ``ocean_rings`` rings of a node that is.  The cull decides which cells
    are ocean from the topography on the mesh, and keeps some coastline
    cells whose centers the sizing field puts on land.

    Parameters
    ----------
    points : numpy.ndarray
        Node coordinates on a sphere centered at the origin, shape (n, 3)

    tria : numpy.ndarray
        Triangle node indices, shape (n_tria, 3)

    sizing : OceanSizing
        The ocean mask and background on the sizing grid

    ocean_rings : int, optional
        The number of rings of nodes around the sizing field's ocean that
        also count as ocean

    Returns
    -------
    edges : MeshEdges
        Every edge, with its lengths, ratios and domain masks
    """
    radius = np.linalg.norm(points, axis=1)
    unit = points / radius[:, np.newaxis]
    node_lat, node_lon = _lat_lon(unit)
    ocean_node = sizing.ocean(node_lat, node_lon)

    nodes, tria_a, tria_b = _edge_triangles(tria, points.shape[0])
    for _ in range(ocean_rings):
        ocean_node = _grow_mask(ocean_node, nodes)
    apexes = np.stack(
        [
            tria[tria_a].sum(axis=1) - nodes.sum(axis=1),
            tria[tria_b].sum(axis=1) - nodes.sum(axis=1),
        ],
        axis=1,
    )
    edge_radius = 0.5 * (radius[nodes[:, 0]] + radius[nodes[:, 1]])
    dc_length = _arc(unit[nodes[:, 0]], unit[nodes[:, 1]]) * edge_radius
    centers = _circumcenters(unit, tria)
    dv_length = _arc(centers[tria_a], centers[tria_b]) * edge_radius

    mid = unit[nodes[:, 0]] + unit[nodes[:, 1]]
    mid /= np.linalg.norm(mid, axis=1)[:, np.newaxis]
    lat, lon = _lat_lon(mid)
    background = sizing.background(lat, lon)
    ocean = ocean_node[nodes[:, 0]] & ocean_node[nodes[:, 1]]
    sea_ice = ocean_node[nodes[:, 0]] | ocean_node[nodes[:, 1]]
    if not np.any(ocean):
        raise ValueError('The mesh has no ocean edges.')
    return MeshEdges(
        nodes=nodes,
        apexes=apexes,
        ocean=ocean,
        sea_ice=sea_ice,
        dc_length=dc_length,
        dv_length=dv_length,
        lat=lat,
        lon=lon,
        dc_finest=float(background[ocean].min()),
        dv_finest=float(background[sea_ice].min()),
    )


def collapse_edges(points, tria, edge2, edges):
    """
    Collapse edges of a triangulation, each to its midpoint.

    Edges are taken in order.  An edge is skipped if it touches the one-ring
    of an earlier collapse, if both of its nodes are on constraint edges,
    or if its nodes share more than two neighbors (the collapse would fold
    the triangulation).  If one node is on a constraint edge, the edge
    collapses onto that node, which does not move.

    Parameters
    ----------
    points : numpy.ndarray
        Node coordinates on a sphere centered at the origin, shape (n, 3)

    tria : numpy.ndarray
        Triangle node indices, shape (n_tria, 3)

    edge2 : numpy.ndarray
        Constraint edge node indices, shape (n_edge2, 2)

    edges : numpy.ndarray
        Node indices of the edges to collapse, shape (n_edges, 2)

    Returns
    -------
    collapsed : CollapsedMesh
        The triangulation after the collapses, with nodes renumbered
    """
    n_nodes = points.shape[0]
    points = points.copy()
    offsets, neighbors = _node_neighbors(tria, n_nodes)
    feature = np.zeros(n_nodes, dtype=bool)
    feature[edge2.ravel()] = True
    touched = np.zeros(n_nodes, dtype=bool)
    target = np.arange(n_nodes)
    centers = []
    n_skipped = 0
    for i, j in edges:
        if touched[i] or touched[j] or (feature[i] and feature[j]):
            n_skipped += 1
            continue
        nbr_i = neighbors[offsets[i] : offsets[i + 1]]
        nbr_j = neighbors[offsets[j] : offsets[j + 1]]
        if np.intersect1d(nbr_i, nbr_j).size != 2:
            n_skipped += 1
            continue
        if feature[j]:
            i, j = j, i
        if not feature[i]:
            mid = points[i] + points[j]
            radius = 0.5 * (
                np.linalg.norm(points[i]) + np.linalg.norm(points[j])
            )
            points[i] = mid * radius / np.linalg.norm(mid)
        target[j] = i
        touched[nbr_i] = True
        touched[nbr_j] = True
        touched[[i, j]] = True
        centers.append(i)

    tria = target[tria]
    degenerate = (
        (tria[:, 0] == tria[:, 1])
        | (tria[:, 1] == tria[:, 2])
        | (tria[:, 2] == tria[:, 0])
    )
    tria = tria[~degenerate]
    keep = target == np.arange(n_nodes)
    new_index = np.cumsum(keep) - 1
    return CollapsedMesh(
        points=points[keep],
        tria=new_index[tria],
        edge2=new_index[target[edge2]],
        centers=new_index[np.array(centers, dtype=np.int64)],
        n_collapsed=len(centers),
        n_skipped=n_skipped,
    )


class FlippedMesh:
    """
    A triangulation after flipping non-Delaunay constraint edges

    Attributes
    ----------
    tria : numpy.ndarray
        Triangle node indices, shape (n_tria, 3)

    keep_edge2 : numpy.ndarray
        Which of the original constraint edges remain constraints

    centers : numpy.ndarray
        The nodes of each flipped edge's two triangles, around which the
        mesh is re-optimized

    n_flipped : int
        The number of edges flipped

    n_skipped : int
        The number of non-Delaunay constraint edges not flipped, because
        their two triangles do not form a convex quadrilateral or touch an
        earlier flip
    """

    def __init__(self, tria, keep_edge2, centers, n_flipped, n_skipped):
        self.tria = tria
        self.keep_edge2 = keep_edge2
        self.centers = centers
        self.n_flipped = n_flipped
        self.n_skipped = n_skipped


def non_delaunay_constraints(points, tria, edge2):
    """
    Find constraint edges that are not Delaunay.

    A constraint edge is not Delaunay if the node opposite it in one
    triangle is inside the circumcircle of the other triangle, so the
    opposite angles sum to more than 180 degrees.  The circumcenters of the
    two triangles are then on the wrong sides of each other, and the MPAS
    cell polygons on either side of the edge fold over.  JIGSAW cannot flip
    a constraint edge, so it leaves these as they are.

    Parameters
    ----------
    points : numpy.ndarray
        Node coordinates on a sphere centered at the origin, shape (n, 3)

    tria : numpy.ndarray
        Triangle node indices, shape (n_tria, 3)

    edge2 : numpy.ndarray
        Constraint edge node indices, shape (n_edge2, 2)

    Returns
    -------
    bad : numpy.ndarray
        Which constraint edges are not Delaunay, shape (n_edge2,)

    tria_a : numpy.ndarray
        The first triangle on each constraint edge

    tria_b : numpy.ndarray
        The second triangle on each constraint edge
    """
    n_nodes = points.shape[0]
    unit = points / np.linalg.norm(points, axis=1)[:, np.newaxis]
    nodes, all_tria_a, all_tria_b = _edge_triangles(tria, n_nodes)
    if edge2.shape[0] == 0:
        empty = np.zeros(0, dtype=np.int64)
        return np.zeros(0, dtype=bool), empty, empty

    edge_key = nodes[:, 0] * n_nodes + nodes[:, 1]
    low = edge2.min(axis=1).astype(np.int64)
    high = edge2.max(axis=1).astype(np.int64)
    order = np.argsort(edge_key)
    key = low * n_nodes + high
    position = np.clip(
        np.searchsorted(edge_key[order], key), 0, edge_key.size - 1
    )
    index = order[position]
    if not np.all(edge_key[index] == key):
        raise ValueError(
            'Some constraint edges are not edges of the triangulation.'
        )
    tria_a = all_tria_a[index]
    tria_b = all_tria_b[index]

    apex_b = tria[tria_b].sum(axis=1) - low - high
    centers = _circumcenters(unit, tria[tria_a])
    inside = np.einsum('ij,ij->i', centers, unit[apex_b]) - np.einsum(
        'ij,ij->i', centers, unit[low]
    )
    return inside > 0.0, tria_a, tria_b


def flip_non_delaunay_constraints(points, tria, edge2):
    """
    Flip constraint edges that are not Delaunay to the other diagonal of
    their two triangles, which is no longer a constraint.

    Edges are skipped if their two triangles do not form a convex
    quadrilateral, so the flip would fold the triangulation, or if they
    touch a triangle an earlier flip changed.

    Parameters
    ----------
    points : numpy.ndarray
        Node coordinates on a sphere centered at the origin, shape (n, 3)

    tria : numpy.ndarray
        Triangle node indices, shape (n_tria, 3)

    edge2 : numpy.ndarray
        Constraint edge node indices, shape (n_edge2, 2)

    Returns
    -------
    flipped : FlippedMesh
        The triangulation after the flips
    """
    bad, tria_a, tria_b = non_delaunay_constraints(points, tria, edge2)
    tria = tria.copy()
    keep_edge2 = np.ones(edge2.shape[0], dtype=bool)
    touched = np.zeros(tria.shape[0], dtype=bool)
    centers = []
    n_skipped = 0
    for edge_index in np.flatnonzero(bad):
        a, b = tria_a[edge_index], tria_b[edge_index]
        if touched[a] or touched[b]:
            n_skipped += 1
            continue
        i, j = edge2[edge_index]
        # rotate triangle a to (x, y, p), with (x, y) the edge in a's
        # orientation; triangle b is then (y, x, q)
        tri_a = tria[a]
        shift = int(np.flatnonzero(tri_a == i)[0])
        tri_a = np.roll(tri_a, -shift)
        if tri_a[1] != j:
            shift = int(np.flatnonzero(tria[a] == j)[0])
            tri_a = np.roll(tria[a], -shift)
        x, y, p = tri_a
        q = int(tria[b].sum() - x - y)
        new_a = np.array([x, q, p])
        new_b = np.array([q, y, p])
        sign = _orientation(points, tri_a)
        if (
            _orientation(points, new_a) * sign <= 0.0
            or _orientation(points, new_b) * sign <= 0.0
        ):
            n_skipped += 1
            continue
        tria[a] = new_a
        tria[b] = new_b
        touched[[a, b]] = True
        keep_edge2[edge_index] = False
        centers.extend([x, y, p, q])

    return FlippedMesh(
        tria=tria,
        keep_edge2=keep_edge2,
        centers=np.array(centers, dtype=np.int64),
        n_flipped=int(np.sum(~keep_edge2)),
        n_skipped=n_skipped,
    )


def pinned_id_tags(tria, n_nodes, centers, rings, feature_nodes):
    """
    JIGSAW node ``IDtag`` values that leave only nodes near repairs free.

    JIGSAW pins a node of an initial mesh whose ``IDtag`` is negative.

    Parameters
    ----------
    tria : numpy.ndarray
        Triangle node indices, shape (n_tria, 3)

    n_nodes : int
        The number of nodes

    centers : numpy.ndarray
        The nodes around which nodes are free

    rings : int
        Nodes within this many rings of a center are free

    feature_nodes : numpy.ndarray
        Nodes on constraint edges, which are always pinned

    Returns
    -------
    id_tag : numpy.ndarray
        0 for free nodes and -1 for pinned ones
    """
    offsets, neighbors = _node_neighbors(tria, n_nodes)
    free = np.zeros(n_nodes, dtype=bool)
    front = np.unique(np.asarray(centers, dtype=np.int64))
    free[front] = True
    for _ in range(rings):
        if front.size == 0:
            break
        rings_out = [neighbors[offsets[n] : offsets[n + 1]] for n in front]
        front = np.unique(np.concatenate(rings_out))
        front = front[~free[front]]
        free[front] = True
    free[np.asarray(feature_nodes, dtype=np.int64)] = False
    return np.where(free, 0, -1).astype(np.int32)


def _short_edges(edges, settings):
    """
    Masks of the ocean edges with short ``dcEdge`` and the sea-ice edges
    with short ``dvEdge``
    """
    short_dc = edges.ocean & (edges.dc_ratio < settings.dc_edge_repair_ratio)
    short_dv = edges.sea_ice & (edges.dv_ratio < settings.dv_edge_repair_ratio)
    return short_dc, short_dv


def _repair_dc_edges(
    jigsawpy, opts, mesh, edges, short, settings, round_index, logger
):
    """
    Collapse short ocean edges and re-optimize around them.  Returns the
    repaired mesh file, or None if no edge could be collapsed.
    """
    order = np.argsort(edges.dc_ratio[short])
    collapsed = collapse_edges(
        points=mesh['points'],
        tria=mesh['tria'],
        edge2=mesh['edge2']['index'],
        edges=edges.nodes[short][order],
    )
    if collapsed.n_collapsed == 0:
        return None
    id_tag = pinned_id_tags(
        tria=collapsed.tria,
        n_nodes=collapsed.points.shape[0],
        centers=collapsed.centers,
        rings=settings.dc_edge_repair_rings,
        feature_nodes=collapsed.edge2.ravel(),
    )
    logger.info(
        f'  Round {round_index + 1}, dcEdge: collapsed '
        f'{collapsed.n_collapsed} edges ({collapsed.n_skipped} skipped next '
        f'to another collapse, on river constraints or failing the link '
        f'condition); {int(np.sum(id_tag == 0))} nodes free to move.'
    )
    return _optimize_only(
        jigsawpy=jigsawpy,
        opts=opts,
        points=collapsed.points,
        tria=collapsed.tria,
        edge2=collapsed.edge2,
        edge2_tag=mesh['edge2']['IDtag'],
        id_tag=id_tag,
        suffix=f'repair_{round_index}_dc',
        overrides={},
        logger=logger,
    )


def _repair_non_delaunay(jigsawpy, opts, mesh, settings, round_index, logger):
    """
    Flip non-Delaunay constraint edges and re-optimize around them.  Returns
    the repaired mesh file, or None if no edge could be flipped.
    """
    edge2 = mesh['edge2']
    flipped = flip_non_delaunay_constraints(
        points=mesh['points'], tria=mesh['tria'], edge2=edge2['index']
    )
    if flipped.n_flipped == 0:
        return None
    kept = edge2[flipped.keep_edge2]
    id_tag = pinned_id_tags(
        tria=flipped.tria,
        n_nodes=mesh['points'].shape[0],
        centers=flipped.centers,
        rings=settings.dv_edge_repair_rings,
        feature_nodes=kept['index'].ravel(),
    )
    logger.info(
        f'  Round {round_index + 1}, constraints: flipped '
        f'{flipped.n_flipped} non-Delaunay river constraint edges '
        f'({flipped.n_skipped} skipped); {int(np.sum(id_tag == 0))} nodes '
        f'free to move.'
    )
    return _optimize_only(
        jigsawpy=jigsawpy,
        opts=opts,
        points=mesh['points'],
        tria=flipped.tria,
        edge2=kept['index'],
        edge2_tag=kept['IDtag'],
        id_tag=id_tag,
        suffix=f'repair_{round_index}_flip',
        overrides={},
        logger=logger,
    )


def _count_non_delaunay(mesh):
    """
    The number of non-Delaunay constraint edges in a mesh
    """
    bad, _, _ = non_delaunay_constraints(
        mesh['points'], mesh['tria'], mesh['edge2']['index']
    )
    return int(np.sum(bad))


def _repair_dv_edges(
    jigsawpy, opts, mesh, edges, short, settings, round_index, logger
):
    """
    Re-optimize around short sea-ice ``dvEdge`` with the ``dvEdge`` cost and
    ``qlim``.  Returns the repaired mesh file.
    """
    centers = np.concatenate(
        [edges.nodes[short].ravel(), edges.apexes[short].ravel()]
    )
    id_tag = pinned_id_tags(
        tria=mesh['tria'],
        n_nodes=mesh['points'].shape[0],
        centers=centers,
        rings=settings.dv_edge_repair_rings,
        feature_nodes=mesh['edge2']['index'].ravel(),
    )
    logger.info(
        f'  Round {round_index + 1}, dvEdge: re-optimizing around '
        f'{int(np.sum(short))} short cell sides with '
        f'{settings.dv_edge_repair_optm_cost} and qlim '
        f'{settings.dv_edge_repair_optm_qlim}; '
        f'{int(np.sum(id_tag == 0))} nodes free to move.'
    )
    return _optimize_only(
        jigsawpy=jigsawpy,
        opts=opts,
        points=mesh['points'],
        tria=mesh['tria'],
        edge2=mesh['edge2']['index'],
        edge2_tag=mesh['edge2']['IDtag'],
        id_tag=id_tag,
        suffix=f'repair_{round_index}_dv',
        overrides={
            'optm_cost': settings.dv_edge_repair_optm_cost,
            'optm_qlim': settings.dv_edge_repair_optm_qlim,
        },
        logger=logger,
    )


def _optimize_only(
    jigsawpy,
    opts,
    points,
    tria,
    edge2,
    edge2_tag,
    id_tag,
    suffix,
    overrides,
    logger,
):
    """
    Run JIGSAW's optimizer alone from a given triangulation, with nodes
    whose ``IDtag`` is negative pinned.  Returns the output mesh file.
    """
    init = jigsawpy.jigsaw_msh_t()
    init.mshID = 'EUCLIDEAN-MESH'
    init.ndims = 3
    init.vert3 = np.zeros(points.shape[0], dtype=init.VERT3_t)
    init.vert3['coord'] = points
    init.vert3['IDtag'] = id_tag
    init.tria3 = np.zeros(tria.shape[0], dtype=init.TRIA3_t)
    init.tria3['index'] = tria
    init.edge2 = np.zeros(edge2.shape[0], dtype=init.EDGE2_t)
    init.edge2['index'] = edge2
    init.edge2['IDtag'] = edge2_tag

    base, ext = os.path.splitext(opts.mesh_file)
    jcfg_base, jcfg_ext = os.path.splitext(opts.jcfg_file)
    pass_opts = copy.deepcopy(opts)
    pass_opts.init_file = f'{base}_{suffix}_init{ext}'
    pass_opts.mesh_file = f'{base}_{suffix}{ext}'
    pass_opts.jcfg_file = f'{jcfg_base}_{suffix}{jcfg_ext}'
    pass_opts.mesh_iter = 0
    for name, value in overrides.items():
        setattr(pass_opts, name, value)
    jigsawpy.savemsh(pass_opts.init_file, init)
    write_jigsaw_config(pass_opts)

    start = time.time()
    check_call(['jigsaw', pass_opts.jcfg_file], logger=logger)
    logger.info(f'  JIGSAW optimize-only pass: {time.time() - start:.1f} s.')
    return pass_opts.mesh_file


def _load_mesh(jigsawpy, filename):
    """
    The points, triangles and constraint edges of a JIGSAW mesh file
    """
    mesh = jigsawpy.jigsaw_msh_t()
    jigsawpy.loadmsh(filename, mesh)
    if mesh.edge2 is not None and mesh.edge2.size > 0:
        edge2 = mesh.edge2
    else:
        edge2 = np.zeros(0, dtype=mesh.EDGE2_t)
    return {
        'points': np.array(mesh.vert3['coord'], dtype=np.float64),
        'tria': np.array(mesh.tria3['index'], dtype=np.int64),
        'edge2': edge2,
    }


def _check_floors(edges, settings, n_non_delaunay):
    """
    Raise an error if the shortest ocean ``dcEdge`` or sea-ice ``dvEdge``
    is below its floor, or if any constraint edge is not Delaunay
    """
    messages = []
    if n_non_delaunay > 0:
        messages.append(
            f'{n_non_delaunay} river constraint edges are not Delaunay, so '
            f'the MPAS cells beside them would fold.'
        )
    for name, mask, ratio, length, floor, option, reference in [
        (
            'ocean dcEdge',
            edges.ocean,
            edges.dc_ratio,
            edges.dc_length,
            settings.min_dc_edge_abs_ratio,
            'min_dc_edge_abs_ratio',
            f'the finest ocean background ({edges.dc_finest:.3f} km)',
        ),
        (
            'sea-ice dvEdge',
            edges.sea_ice,
            edges.dv_ratio,
            edges.dv_length,
            settings.min_dv_edge_abs_ratio,
            'min_dv_edge_abs_ratio',
            f'the regular-hexagon side at the finest ocean background '
            f'({edges.dv_finest / np.sqrt(3.0):.3f} km)',
        ),
    ]:
        index = np.flatnonzero(mask)[np.argmin(ratio[mask])]
        if ratio[index] < floor:
            messages.append(
                f'The shortest {name}, {length[index]:.3f} km at '
                f'{edges.lat[index]:.2f} N, {edges.lon[index]:.2f} E, is '
                f'{ratio[index]:.3f} of {reference}, below {option} = '
                f'{floor}.'
            )
    if messages:
        raise ValueError(
            ' '.join(messages)
            + f'  That is after {settings.max_rounds} repair rounds; the '
            f'cull would reject this mesh.'
        )


def _log_edges(edges, settings, short_dc, short_dv, logger):
    """
    Log the shortest ocean ``dcEdge`` and sea-ice ``dvEdge`` and how many
    edges need repair
    """
    for name, mask, ratio, length, short, repair_ratio in [
        (
            'ocean dcEdge',
            edges.ocean,
            edges.dc_ratio,
            edges.dc_length,
            short_dc,
            settings.dc_edge_repair_ratio,
        ),
        (
            'sea-ice dvEdge',
            edges.sea_ice,
            edges.dv_ratio,
            edges.dv_length,
            short_dv,
            settings.dv_edge_repair_ratio,
        ),
    ]:
        index = np.flatnonzero(mask)[np.argmin(ratio[mask])]
        logger.info(
            f'Shortest {name}: {length[index]:.3f} km at '
            f'{edges.lat[index]:.2f} N, {edges.lon[index]:.2f} E, ratio '
            f'{ratio[index]:.3f}; {int(np.sum(short))} below the repair '
            f'ratio {repair_ratio}.'
        )


def _edge_triangles(tria, n_nodes):
    """
    The edges of a closed triangulation, as (low, high) node indices, and
    the two triangles that share each one
    """
    n_tria = tria.shape[0]
    ends = np.concatenate([tria[:, [0, 1]], tria[:, [1, 2]], tria[:, [2, 0]]])
    low = ends.min(axis=1).astype(np.int64)
    high = ends.max(axis=1).astype(np.int64)
    key = low * n_nodes + high
    order = np.argsort(key, kind='stable')
    sorted_key = key[order]
    if sorted_key.size % 2 != 0 or not np.all(
        sorted_key[0::2] == sorted_key[1::2]
    ):
        raise ValueError(
            'The triangulation is not closed: every edge must be in '
            'exactly two triangles.'
        )
    first = order[0::2]
    second = order[1::2]
    nodes = np.stack([low[first], high[first]], axis=1)
    return nodes, first % n_tria, second % n_tria


def _unique_edges(tria, n_nodes):
    """
    The unique edges of a triangulation, each as (low, high) node indices
    """
    ends = np.concatenate([tria[:, [0, 1]], tria[:, [1, 2]], tria[:, [2, 0]]])
    low = ends.min(axis=1).astype(np.int64)
    high = ends.max(axis=1).astype(np.int64)
    keys = np.unique(low * n_nodes + high)
    return np.stack([keys // n_nodes, keys % n_nodes], axis=1)


def _grow_mask(node_mask, nodes):
    """
    Add the neighbors of masked nodes to the mask
    """
    grown = node_mask.copy()
    grown[nodes[node_mask[nodes[:, 1]], 0]] = True
    grown[nodes[node_mask[nodes[:, 0]], 1]] = True
    return grown


def _node_neighbors(tria, n_nodes):
    """
    The neighbors of every node in compressed-row form
    """
    edges = _unique_edges(tria, n_nodes)
    pairs = np.concatenate([edges, edges[:, ::-1]])
    pairs = pairs[np.argsort(pairs[:, 0], kind='stable')]
    counts = np.bincount(pairs[:, 0], minlength=n_nodes)
    offsets = np.concatenate([[0], np.cumsum(counts)])
    return offsets, pairs[:, 1]


def _circumcenters(unit, tria):
    """
    Spherical circumcenters (unit vectors) of triangles on the unit sphere
    """
    p0 = unit[tria[:, 0]]
    p1 = unit[tria[:, 1]]
    p2 = unit[tria[:, 2]]
    centers = np.cross(p1 - p0, p2 - p0)
    centers /= np.linalg.norm(centers, axis=1)[:, np.newaxis]
    flip = np.einsum('ij,ij->i', centers, p0 + p1 + p2) < 0.0
    centers[flip] *= -1.0
    return centers


def _orientation(points, tri):
    """
    The sign of a triangle's orientation seen from outside the sphere
    """
    p0, p1, p2 = points[tri[0]], points[tri[1]], points[tri[2]]
    return float(np.dot(p0, np.cross(p1, p2)))


def _arc(a, b):
    """
    Angles in radians between unit vectors
    """
    return np.arctan2(
        np.linalg.norm(np.cross(a, b), axis=1), np.einsum('ij,ij->i', a, b)
    )


def _lat_lon(unit):
    """
    Latitude and longitude in degrees of unit vectors
    """
    lat = np.degrees(np.arcsin(np.clip(unit[:, 2], -1.0, 1.0)))
    lon = np.degrees(np.arctan2(unit[:, 1], unit[:, 0]))
    return lat, lon
