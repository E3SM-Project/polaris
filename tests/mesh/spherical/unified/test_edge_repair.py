"""
Tests for repairing short ocean and sea-ice edges in a unified JIGSAW
triangulation.
"""

import logging
import shutil

import numpy as np
import pytest
import xarray as xr
from mpas_tools.logging import check_call
from scipy.spatial import ConvexHull, SphericalVoronoi, cKDTree

from polaris.component import Component
from polaris.mesh.spherical.jigsaw import JigsawOptions, write_jigsaw_config
from polaris.mesh.spherical.unified import UnifiedBaseMeshStep
from polaris.mesh.spherical.unified.edge_repair import (
    EdgeRepairSettings,
    OceanSizing,
    _unique_edges,
    collapse_edges,
    flip_non_delaunay_constraints,
    measure_edges,
    non_delaunay_constraints,
    pinned_id_tags,
    repair_short_edges,
)

RADIUS = 6371.0
SPACING = 600.0


def test_a_collapse_leaves_a_closed_triangulation():
    points, tria = _sphere_triangulation()
    edges = _unique_edges(tria, points.shape[0])
    i, j = edges[0]

    collapsed = collapse_edges(
        points=points,
        tria=tria,
        edge2=np.zeros((0, 2), dtype=np.int64),
        edges=edges[:1],
    )

    assert collapsed.n_collapsed == 1
    assert collapsed.points.shape[0] == points.shape[0] - 1
    assert collapsed.tria.shape[0] == tria.shape[0] - 2
    _assert_closed(collapsed.points, collapsed.tria)
    # the surviving node is at the midpoint, back on the sphere
    center = collapsed.points[collapsed.centers[0]]
    np.testing.assert_allclose(np.linalg.norm(center), RADIUS)
    mid = points[i] + points[j]
    np.testing.assert_allclose(center, mid * RADIUS / np.linalg.norm(mid))


def test_an_edge_collapses_onto_its_constraint_node():
    """A river node must stay on the river."""
    points, tria = _sphere_triangulation()
    edges = _unique_edges(tria, points.shape[0])
    i, j = edges[0]
    # the constraint edge touches j, the second node of the short edge
    other = [n for n in _neighbors(tria, j) if n != i][0]

    collapsed = collapse_edges(
        points=points,
        tria=tria,
        edge2=np.array([[j, other]]),
        edges=edges[:1],
    )

    center = collapsed.points[collapsed.centers[0]]
    np.testing.assert_array_equal(center, points[j])
    _assert_closed(collapsed.points, collapsed.tria)


def test_an_edge_on_two_constraint_nodes_is_not_collapsed():
    points, tria = _sphere_triangulation()
    edges = _unique_edges(tria, points.shape[0])

    collapsed = collapse_edges(
        points=points, tria=tria, edge2=edges[:1], edges=edges[:1]
    )

    assert collapsed.n_collapsed == 0
    assert collapsed.n_skipped == 1
    np.testing.assert_array_equal(collapsed.points, points)


def test_collapses_do_not_touch_each_other_in_one_round():
    points, tria = _sphere_triangulation()
    edges = _unique_edges(tria, points.shape[0])
    i, j = edges[0]
    # another edge from one of the first edge's neighbors
    k = [n for n in _neighbors(tria, i) if n != j][0]
    neighbor_edge = [k, [n for n in _neighbors(tria, k) if n != i][0]]

    collapsed = collapse_edges(
        points=points,
        tria=tria,
        edge2=np.zeros((0, 2), dtype=np.int64),
        edges=np.array([edges[0], neighbor_edge]),
    )

    assert collapsed.n_collapsed == 1
    assert collapsed.n_skipped == 1


def test_a_non_delaunay_constraint_is_flipped():
    points, tria = _sphere_triangulation()
    edges = measure_edges(points, tria, _all_ocean_sizing())
    # an edge near the equator, where the triangles are well shaped
    index = int(np.argmin(np.abs(edges.lat)))
    a, b = edges.nodes[index]
    c, d = edges.apexes[index]
    # move c just inside the circumcircle of (a, b, d)
    points[c] = _point_off_circumcircle(points, a, b, d, 0.98)
    other = int(np.argmax(np.abs(edges.lat)))
    edge2 = np.array([[a, b], edges.nodes[other]])

    bad, _, _ = non_delaunay_constraints(points, tria, edge2)
    flipped = flip_non_delaunay_constraints(points, tria, edge2)

    np.testing.assert_array_equal(bad, [True, False])
    assert flipped.n_flipped == 1
    np.testing.assert_array_equal(flipped.keep_edge2, [False, True])
    _assert_closed(points, flipped.tria)
    # the other diagonal is now an edge, and it is Delaunay
    new_edge = np.array([[c, d]])
    bad, _, _ = non_delaunay_constraints(points, flipped.tria, new_edge)
    np.testing.assert_array_equal(bad, [False])


def test_only_nodes_near_a_repair_and_off_constraints_are_free():
    points, tria = _sphere_triangulation()
    center = 0
    ring1 = _neighbors(tria, center)
    feature = ring1[:1]

    tags_0 = pinned_id_tags(
        tria, points.shape[0], [center], rings=0, feature_nodes=feature
    )
    tags_1 = pinned_id_tags(
        tria, points.shape[0], [center], rings=1, feature_nodes=feature
    )

    assert np.flatnonzero(tags_0 == 0).tolist() == [center]
    free = set(np.flatnonzero(tags_1 == 0))
    assert free == ({center} | set(ring1)) - set(feature)
    assert set(np.unique(tags_1)) == {-1, 0}


def test_edges_are_measured_against_the_finest_ocean_background():
    """
    The ocean edges have both nodes in the ocean and the sea-ice edges at
    least one, as a coastline cell side does.  Ratios use the finest ocean
    background anywhere in each domain, not the local one: a time step is
    set globally.
    """
    points, tria = _sphere_triangulation()
    lat = np.arange(-89.5, 90.0, 1.0)
    lon = np.arange(-179.5, 180.0, 1.0)
    lon2d = np.broadcast_to(lon, (lat.size, lon.size))
    lat2d = np.broadcast_to(lat[:, np.newaxis], (lat.size, lon.size))
    # ocean east of the prime meridian, finer near the equator
    ocean_mask = lon2d > 0.0
    background = np.where(np.abs(lat2d) < 30.0, 400.0, 800.0)
    # land is finer still, and must not set the finest background
    background = np.where(ocean_mask, background, 100.0)
    sizing = OceanSizing(ocean_mask, background, lat, lon)

    edges = measure_edges(points, tria, sizing)

    ocean_node = sizing.ocean(*_node_lat_lon(points))
    both = ocean_node[edges.nodes[:, 0]] & ocean_node[edges.nodes[:, 1]]
    either = ocean_node[edges.nodes[:, 0]] | ocean_node[edges.nodes[:, 1]]
    np.testing.assert_array_equal(edges.ocean, both)
    np.testing.assert_array_equal(edges.sea_ice, either)
    assert edges.dc_finest == 400.0
    np.testing.assert_allclose(edges.dc_ratio, edges.dc_length / 400.0)
    # a coastline cell side's midpoint can be on land, where the background
    # is sampled just as the cull samples it
    sea_ice_background = sizing.background(
        edges.lat[edges.sea_ice], edges.lon[edges.sea_ice]
    )
    assert edges.dv_finest == sea_ice_background.min()
    np.testing.assert_allclose(
        edges.dv_ratio, edges.dv_length / (edges.dv_finest / np.sqrt(3.0))
    )


def test_nodes_next_to_the_ocean_count_as_ocean():
    """
    The cull keeps some coastline cells whose centers the sizing field puts
    on land, so the nodes within ocean_rings rings of the sizing field's
    ocean count as ocean too.
    """
    points, tria = _sphere_triangulation()
    lat = np.arange(-89.5, 90.0, 1.0)
    lon = np.arange(-179.5, 180.0, 1.0)
    lon2d = np.broadcast_to(lon, (lat.size, lon.size))
    ocean_mask = lon2d > 0.0
    background = np.full((lat.size, lon.size), SPACING)
    sizing = OceanSizing(ocean_mask, background, lat, lon)

    edges = measure_edges(points, tria, sizing, ocean_rings=1)

    ocean_node = sizing.ocean(*_node_lat_lon(points))
    neighbors = set()
    for node in np.flatnonzero(ocean_node):
        neighbors.update(_neighbors(tria, node))
    grown = ocean_node.copy()
    grown[list(neighbors)] = True
    assert grown.sum() > ocean_node.sum()
    both = grown[edges.nodes[:, 0]] & grown[edges.nodes[:, 1]]
    either = grown[edges.nodes[:, 0]] | grown[edges.nodes[:, 1]]
    np.testing.assert_array_equal(edges.ocean, both)
    np.testing.assert_array_equal(edges.sea_ice, either)


def test_cell_sides_match_the_spherical_voronoi_diagram():
    """dvEdge is the Voronoi cell side shared by the edge's two nodes."""
    points, tria = _sphere_triangulation()
    edges = measure_edges(points, tria, _all_ocean_sizing())

    voronoi = SphericalVoronoi(points, radius=RADIUS)
    voronoi.sort_vertices_of_regions()
    sides: dict[tuple[int, int], list[int]] = {}
    for cell, region in enumerate(voronoi.regions):
        for k, start in enumerate(region):
            end = region[(k + 1) % len(region)]
            key = (min(start, end), max(start, end))
            sides.setdefault(key, []).append(cell)
    length: dict[tuple[int, ...], float] = {}
    for (start, end), cells in sides.items():
        a = voronoi.vertices[start] / RADIUS
        b = voronoi.vertices[end] / RADIUS
        angle = np.arctan2(np.linalg.norm(np.cross(a, b)), np.dot(a, b))
        length[tuple(sorted(cells))] = angle * RADIUS

    expected = [length[tuple(pair)] for pair in edges.nodes]
    np.testing.assert_allclose(edges.dv_length, expected, rtol=1e-8)


@pytest.mark.parametrize('rounds', [1, 3])
def test_a_short_ocean_edge_is_repaired_locally(tmp_path, rounds):
    opts, sizing_filename, moved, natural = _jigsaw_mesh(tmp_path, 'dc')
    jigsawpy = pytest.importorskip('jigsawpy')
    before = _load_points(jigsawpy, opts.mesh_file)
    # below anything the unperturbed mesh has, so only the defect is repaired
    floor = 0.8 * natural.dc_ratio.min()
    settings = _settings(
        max_rounds=rounds,
        dc=(floor, 0.9 * natural.dc_ratio.min()),
        dv=(0.2, 0.25),
    )

    repair_short_edges(
        opts=opts,
        sizing_filename=sizing_filename,
        settings=settings,
        logger=logging.getLogger(__name__),
    )

    after, tria = _load_points(jigsawpy, opts.mesh_file, tria=True)
    _assert_closed(after, tria)
    edges = measure_edges(after, tria, _all_ocean_sizing())
    assert edges.dc_ratio.min() >= floor
    assert (tmp_path / 'mesh_unrepaired.nc').exists()
    _assert_far_nodes_unchanged(before, after, moved)


def test_a_short_sea_ice_cell_side_is_repaired_locally(tmp_path):
    opts, sizing_filename, moved, natural = _jigsaw_mesh(tmp_path, 'dv')
    jigsawpy = pytest.importorskip('jigsawpy')
    before, tria = _load_points(jigsawpy, opts.mesh_file, tria=True)
    perturbed = measure_edges(before, tria, _all_ocean_sizing())
    assert perturbed.dv_ratio.min() < 0.2
    # below anything the unperturbed mesh has, so only the defect is
    # repaired, and with dcEdge left alone so only the dvEdge pass runs
    floor = 0.8 * natural.dv_ratio.min()
    settings = _settings(
        max_rounds=3,
        dc=(0.1, 0.15),
        dv=(floor, 0.9 * natural.dv_ratio.min()),
    )

    repair_short_edges(
        opts=opts,
        sizing_filename=sizing_filename,
        settings=settings,
        logger=logging.getLogger(__name__),
    )

    after, tria = _load_points(jigsawpy, opts.mesh_file, tria=True)
    _assert_closed(after, tria)
    edges = measure_edges(after, tria, _all_ocean_sizing())
    assert edges.dv_ratio.min() >= floor
    _assert_far_nodes_unchanged(before, after, moved)


def test_a_non_delaunay_constraint_is_repaired_locally(tmp_path):
    opts, sizing_filename, moved, _ = _jigsaw_mesh(tmp_path, 'constraint')
    jigsawpy = pytest.importorskip('jigsawpy')
    before = _load_points(jigsawpy, opts.mesh_file)
    # floors far below the mesh, so only the constraint pass runs
    settings = _settings(max_rounds=3, dc=(0.01, 0.02), dv=(0.01, 0.02))

    repair_short_edges(
        opts=opts,
        sizing_filename=sizing_filename,
        settings=settings,
        logger=logging.getLogger(__name__),
    )

    mesh = jigsawpy.jigsaw_msh_t()
    jigsawpy.loadmsh(opts.mesh_file, mesh)
    after = np.array(mesh.vert3['coord'])
    tria = np.array(mesh.tria3['index'])
    _assert_closed(after, tria)
    assert mesh.edge2 is None or mesh.edge2.size == 0
    assert (tmp_path / 'mesh_unrepaired.nc').exists()
    _assert_far_nodes_unchanged(before, after, moved)


def test_a_mesh_without_short_edges_is_left_as_jigsaw_wrote_it(tmp_path):
    opts, sizing_filename, _, natural = _jigsaw_mesh(tmp_path, None)
    original = (tmp_path / 'mesh.nc').read_bytes()
    settings = _settings(
        max_rounds=3,
        dc=(0.8 * natural.dc_ratio.min(), 0.9 * natural.dc_ratio.min()),
        dv=(0.8 * natural.dv_ratio.min(), 0.9 * natural.dv_ratio.min()),
    )

    repair_short_edges(
        opts=opts,
        sizing_filename=sizing_filename,
        settings=settings,
        logger=logging.getLogger(__name__),
    )

    assert (tmp_path / 'mesh.nc').read_bytes() == original
    assert not (tmp_path / 'mesh_unrepaired.nc').exists()


@pytest.mark.parametrize(
    'defect, floor',
    [
        ('dc', 'min_dc_edge_abs_ratio'),
        ('dv', 'min_dv'),
        ('constraint', 'not Delaunay'),
    ],
)
def test_a_mesh_still_below_a_floor_raises(tmp_path, defect, floor):
    opts, sizing_filename, _, natural = _jigsaw_mesh(tmp_path, defect)
    if defect == 'constraint':
        dc, dv = (0.01, 0.02), (0.01, 0.02)
    else:
        dc = (0.8 * natural.dc_ratio.min(), 0.9 * natural.dc_ratio.min())
        dv = (0.8 * natural.dv_ratio.min(), 0.9 * natural.dv_ratio.min())
    settings = _settings(max_rounds=0, dc=dc, dv=dv)

    with pytest.raises(ValueError, match=floor):
        repair_short_edges(
            opts=opts,
            sizing_filename=sizing_filename,
            settings=settings,
            logger=logging.getLogger(__name__),
        )


def test_settings_are_read_from_the_config():
    step = UnifiedBaseMeshStep(
        component=Component(name='mesh'),
        subdir='spherical/unified/test/base_mesh',
    )
    values = {
        'min_dc_edge_abs_ratio': '0.61',
        'dc_edge_repair_ratio': '0.67',
        'dc_edge_repair_rings': '5',
        'min_dv_edge_abs_ratio': '0.41',
        'dv_edge_repair_ratio': '0.47',
        'dv_edge_repair_rings': '4',
        'dv_edge_repair_optm_cost': 'area-len',
        'dv_edge_repair_optm_qlim': '0.98',
        'edge_repair_max_rounds': '7',
        'edge_repair_ocean_rings': '2',
    }
    for option, value in values.items():
        step.config.set('unified_base_mesh', option, value)

    settings = EdgeRepairSettings.from_config(step.config)

    assert settings.min_dc_edge_abs_ratio == 0.61
    assert settings.dc_edge_repair_ratio == 0.67
    assert settings.dc_edge_repair_rings == 5
    assert settings.min_dv_edge_abs_ratio == 0.41
    assert settings.dv_edge_repair_ratio == 0.47
    assert settings.dv_edge_repair_rings == 4
    assert settings.dv_edge_repair_optm_cost == 'area-len'
    assert settings.dv_edge_repair_optm_qlim == 0.98
    assert settings.max_rounds == 7
    assert settings.ocean_rings == 2


def test_the_base_mesh_step_repairs_its_jigsaw_mesh(monkeypatch):
    step = UnifiedBaseMeshStep(
        component=Component(name='mesh'),
        subdir='spherical/unified/test/base_mesh',
    )
    step.work_dir = '/work'
    step.config.set('unified_base_mesh', 'edge_repair_max_rounds', '7')
    calls = []
    monkeypatch.setattr(
        'polaris.mesh.spherical.unified.base_mesh.repair_short_edges',
        lambda **kwargs: calls.append(kwargs),
    )

    step.postprocess_jigsaw_mesh()

    assert len(calls) == 1
    assert calls[0]['opts'] is step.opts
    assert calls[0]['sizing_filename'] == '/work/sizing_field.nc'
    assert calls[0]['settings'].max_rounds == 7


def _settings(max_rounds, dc, dv):
    """
    Repair settings with (floor, repair ratio) pairs the tests choose
    """
    return EdgeRepairSettings(
        min_dc_edge_abs_ratio=dc[0],
        dc_edge_repair_ratio=dc[1],
        dc_edge_repair_rings=3,
        min_dv_edge_abs_ratio=dv[0],
        dv_edge_repair_ratio=dv[1],
        dv_edge_repair_rings=2,
        dv_edge_repair_optm_cost='skew-cos',
        dv_edge_repair_optm_qlim=0.97,
        max_rounds=max_rounds,
        ocean_rings=0,
    )


def _sphere_triangulation(n=400):
    """
    A Delaunay triangulation of Fibonacci points on the sphere
    """
    index = np.arange(n) + 0.5
    lat = np.arcsin(1.0 - 2.0 * index / n)
    lon = np.pi * (1.0 + 5.0**0.5) * index
    points = RADIUS * np.stack(
        [np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)],
        axis=1,
    )
    tria = ConvexHull(points).simplices.astype(np.int64)
    return points, tria


def _neighbors(tria, node):
    rows = tria[np.any(tria == node, axis=1)]
    return [int(n) for n in np.unique(rows) if n != node]


def _node_lat_lon(points):
    unit = points / np.linalg.norm(points, axis=1)[:, np.newaxis]
    lat = np.degrees(np.arcsin(unit[:, 2]))
    lon = np.degrees(np.arctan2(unit[:, 1], unit[:, 0]))
    return lat, lon


def _assert_closed(points, tria):
    """Every edge in two triangles, and the Euler characteristic of a sphere"""
    ends = np.concatenate([tria[:, [0, 1]], tria[:, [1, 2]], tria[:, [2, 0]]])
    ends = np.sort(ends, axis=1)
    _, counts = np.unique(ends, axis=0, return_counts=True)
    assert np.all(counts == 2)
    n_edges = counts.size
    assert points.shape[0] - n_edges + tria.shape[0] == 2


def _assert_far_nodes_unchanged(before, after, moved):
    """Nodes well away from the defect have not moved at all"""
    far = np.linalg.norm(before - before[moved], axis=1) > 6 * SPACING
    distance, _ = cKDTree(after).query(before[far])
    assert far.sum() > 0
    np.testing.assert_allclose(distance, 0.0, atol=1e-9)


def _all_ocean_sizing():
    lat = np.arange(-89.5, 90.0, 1.0)
    lon = np.arange(-179.5, 180.0, 1.0)
    mask = np.ones((lat.size, lon.size), dtype=bool)
    background = np.full((lat.size, lon.size), SPACING)
    return OceanSizing(mask, background, lat, lon)


def _load_points(jigsawpy, filename, tria=False):
    mesh = jigsawpy.jigsaw_msh_t()
    jigsawpy.loadmsh(filename, mesh)
    points = np.array(mesh.vert3['coord'])
    if tria:
        return points, np.array(mesh.tria3['index'])
    return points


def _jigsaw_mesh(tmp_path, defect):
    """
    A quasi-uniform JIGSAW mesh, an all-ocean sizing field and, optionally,
    one defect: a short edge ('dc'), a short cell side ('dv') or a river
    constraint edge that is not Delaunay ('constraint').  Returns
    the JIGSAW options, the sizing-field file, the moved node and the
    measured edges of the mesh before the defect.
    """
    jigsawpy = pytest.importorskip('jigsawpy')
    if shutil.which('jigsaw') is None:
        pytest.skip('the jigsaw executable is not available')

    opts = JigsawOptions()
    opts.mesh_file = str(tmp_path / 'mesh.nc')
    opts.geom_file = str(tmp_path / 'geom.nc')
    opts.hfun_file = str(tmp_path / 'spac.nc')
    opts.jcfg_file = str(tmp_path / 'opts.jig')
    opts.hfun_scal = 'absolute'
    opts.hfun_hmax = float('inf')
    opts.hfun_hmin = 0.0
    opts.mesh_dims = 2
    opts.optm_iter = 16
    opts.numthread = 1
    opts.verbosity = 0

    lat = np.arange(-89.5, 90.0, 1.0)
    lon = np.arange(-179.5, 180.0, 1.0)
    hfun = jigsawpy.jigsaw_msh_t()
    hfun.mshID = 'ELLIPSOID-GRID'
    hfun.xgrid = np.radians(lon)
    hfun.ygrid = np.radians(lat)
    hfun.value = np.full((lat.size, lon.size), SPACING)
    jigsawpy.savemsh(opts.hfun_file, hfun)
    geom = jigsawpy.jigsaw_msh_t()
    geom.mshID = 'ELLIPSOID-MESH'
    geom.radii = RADIUS * np.ones(3)
    jigsawpy.savemsh(opts.geom_file, geom)
    write_jigsaw_config(opts)
    check_call(['jigsaw', opts.jcfg_file], logger=logging.getLogger(__name__))

    sizing_filename = str(tmp_path / 'sizing_field.nc')
    xr.Dataset(
        {
            'effective_ocean_mask': (
                ('lat', 'lon'),
                np.ones((lat.size, lon.size), dtype=np.int8),
            ),
            'ocean_background_cell_width': (
                ('lat', 'lon'),
                np.full((lat.size, lon.size), SPACING, dtype=np.float32),
            ),
        },
        coords={'lat': lat, 'lon': lon},
    ).to_netcdf(sizing_filename)

    mesh = jigsawpy.jigsaw_msh_t()
    jigsawpy.loadmsh(opts.mesh_file, mesh)
    points = np.array(mesh.vert3['coord'])
    tria = np.array(mesh.tria3['index'])
    edges = measure_edges(points, tria, _all_ocean_sizing())
    a, b = edges.nodes[0]
    c, d = edges.apexes[0]
    if defect == 'dc':
        # move b most of the way to a
        new = points[a] + 0.45 * (points[b] - points[a])
        moved = b
    elif defect == 'dv':
        # move c just outside the circumcircle of (a, b, d), opposite d, so
        # the two triangles' circumcenters, the cell side's ends, nearly meet
        new = _point_off_circumcircle(points, a, b, d, 1.02)
        moved = c
    elif defect == 'constraint':
        # move c just inside the circumcircle and make (a, b) a constraint
        new = _point_off_circumcircle(points, a, b, d, 0.98)
        moved = c
        mesh.edge2 = np.zeros(1, dtype=mesh.EDGE2_t)
        mesh.edge2['index'] = [[a, b]]
        mesh.edge2['IDtag'] = 1
    else:
        return opts, sizing_filename, a, edges
    mesh.vert3['coord'][moved] = new
    jigsawpy.savemsh(opts.mesh_file, mesh)
    return opts, sizing_filename, moved, edges


def _point_off_circumcircle(points, a, b, d, fraction):
    """
    A point on the sphere at ``fraction`` of the circumradius of (a, b, d)
    from its circumcenter, on the far side from d
    """
    radius_sphere = np.linalg.norm(points[a])
    unit = points / np.linalg.norm(points, axis=1)[:, np.newaxis]
    center = np.cross(unit[b] - unit[a], unit[d] - unit[a])
    center /= np.linalg.norm(center)
    if np.dot(center, unit[a] + unit[b] + unit[d]) < 0.0:
        center = -center
    radius = np.arccos(np.dot(center, unit[a]))
    away = center - unit[d]
    away -= np.dot(away, center) * center
    away /= np.linalg.norm(away)
    angle = fraction * radius
    return radius_sphere * (np.cos(angle) * center + np.sin(angle) * away)
