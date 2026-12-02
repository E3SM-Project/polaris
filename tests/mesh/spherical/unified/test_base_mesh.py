import json

import numpy as np
import pytest
import xarray as xr

from polaris.component import Component
from polaris.mesh.spherical.unified import (
    UnifiedBaseMeshStep,
)
from polaris.mesh.spherical.unified.base_mesh import (
    _drop_constraints_near_ocean,
    _read_geojson_line_mesh,
)
from polaris.tasks.mesh.spherical.unified.base_mesh.viz import (
    CONUS_EXTENT,
    _estimate_dc_edge_from_area_cell,
    _get_regional_extent,
)


def test_estimate_dc_edge_from_area_cell_matches_regular_hexagon():
    dc_edge_km = np.array([10.0, 30.0])
    area_km2 = 0.5 * np.sqrt(3.0) * dc_edge_km**2

    estimated_dc_edge_km = _estimate_dc_edge_from_area_cell(area_km2)

    np.testing.assert_allclose(estimated_dc_edge_km, dc_edge_km)


def test_unified_base_mesh_step_writes_river_geometry(tmp_path, monkeypatch):
    jigsawpy = pytest.importorskip('jigsawpy')
    step = UnifiedBaseMeshStep(
        component=Component(name='mesh'),
        subdir='spherical/unified/test/base_mesh',
    )
    # the step finds its files through its work directory, not through the
    # process working directory
    step.work_dir = str(tmp_path)
    step.opts.hfun_file = 'hfun.msh'
    step.opts.geom_file = 'geom.msh'
    step.opts.jcfg_file = 'jigsaw.jig'

    feature_collection = {
        'type': 'FeatureCollection',
        'features': [
            {
                'type': 'Feature',
                'properties': {'hyriv_id': 1},
                'geometry': {
                    'type': 'LineString',
                    'coordinates': [[0.0, 0.0], [10.0, 10.0]],
                },
            },
            {
                'type': 'Feature',
                'properties': {'hyriv_id': 2},
                'geometry': {
                    'type': 'MultiLineString',
                    'coordinates': [
                        [[20.0, 5.0], [25.0, 5.0], [30.0, 10.0]],
                    ],
                },
            },
        ],
    }
    river_path = tmp_path / 'clipped_river_network.geojson'
    river_path.write_text(json.dumps(feature_collection), encoding='utf-8')

    saved_meshes = {}

    def fake_savemsh(filename, mesh):
        saved_meshes[filename] = mesh

    monkeypatch.setattr(jigsawpy, 'savemsh', fake_savemsh)
    monkeypatch.setattr(
        'polaris.mesh.spherical.unified.base_mesh.write_jigsaw_config',
        lambda *args, **kwargs: None,
    )
    monkeypatch.setattr(
        'polaris.mesh.spherical.unified.base_mesh.check_call',
        lambda *args, **kwargs: None,
    )

    lon = np.array([-10.0, 0.0, 10.0])
    lat = np.array([-5.0, 5.0])
    cell_width = np.full((lat.size, lon.size), 30.0)
    _write_land_sizing_field(tmp_path, lat, lon)

    step.config.set('river_network', 'base_mesh_simplify_tolerance_km', '2.0')
    step.config.set('river_network', 'base_mesh_river_constraints', 'true')
    step.config.set('river_network', 'base_mesh_clip_distance_km', '20.0')
    step.make_jigsaw_mesh(lon=lon, lat=lat, cell_width=cell_width)

    geom = saved_meshes['geom.msh']
    assert geom.edge2.size == 3
    np.testing.assert_allclose(
        geom.vert2['coord'][0], np.radians(np.array([0.0, 0.0]))
    )
    np.testing.assert_array_equal(
        geom.edge2['index'],
        np.array([[0, 1], [2, 3], [3, 4]], dtype=np.int32),
    )
    np.testing.assert_array_equal(
        geom.edge2['IDtag'], np.array([1, 2, 2], dtype=np.int32)
    )


def test_unified_base_mesh_step_uses_prepared_clipped_river_geometry(
    tmp_path, monkeypatch
):
    jigsawpy = pytest.importorskip('jigsawpy')
    step = UnifiedBaseMeshStep(
        component=Component(name='mesh'),
        subdir='spherical/unified/test/base_mesh',
    )
    # the step finds its files through its work directory, not through the
    # process working directory
    step.work_dir = str(tmp_path)
    step.opts.hfun_file = 'hfun.msh'
    step.opts.geom_file = 'geom.msh'
    step.opts.jcfg_file = 'jigsaw.jig'
    feature_collection = {
        'type': 'FeatureCollection',
        'features': [
            {
                'type': 'Feature',
                'properties': {'hyriv_id': 1},
                'geometry': {
                    'type': 'LineString',
                    'coordinates': [[-10.0, 0.0], [-2.5, 0.0]],
                },
            }
        ],
    }
    river_path = tmp_path / 'clipped_river_network.geojson'
    river_path.write_text(json.dumps(feature_collection), encoding='utf-8')

    saved_meshes = {}

    def fake_savemsh(filename, mesh):
        saved_meshes[filename] = mesh

    monkeypatch.setattr(jigsawpy, 'savemsh', fake_savemsh)
    monkeypatch.setattr(
        'polaris.mesh.spherical.unified.base_mesh.write_jigsaw_config',
        lambda *args, **kwargs: None,
    )
    monkeypatch.setattr(
        'polaris.mesh.spherical.unified.base_mesh.check_call',
        lambda *args, **kwargs: None,
    )

    lon = np.array([0.0, 180.0, 360.0])
    lat = np.array([-10.0, 10.0])
    cell_width = np.full((lat.size, lon.size), 30.0)
    _write_land_sizing_field(tmp_path, lat, lon)

    step.config.set('river_network', 'base_mesh_simplify_tolerance_km', '2.0')
    step.config.set('river_network', 'base_mesh_river_constraints', 'true')
    step.config.set('river_network', 'base_mesh_clip_distance_km', '20.0')
    step.make_jigsaw_mesh(lon=lon, lat=lat, cell_width=cell_width)

    geom = saved_meshes['geom.msh']
    assert geom.edge2.size == 1
    np.testing.assert_allclose(
        np.degrees(geom.vert2['coord'][:, 0]),
        np.array([-10.0, -2.5]),
    )
    np.testing.assert_allclose(
        np.degrees(geom.vert2['coord'][:, 1]), np.array([0.0, 0.0])
    )


def test_unified_base_mesh_step_can_skip_river_constraints(
    tmp_path, monkeypatch
):
    jigsawpy = pytest.importorskip('jigsawpy')
    step = UnifiedBaseMeshStep(
        component=Component(name='mesh'),
        subdir='spherical/unified/test/base_mesh',
    )
    step.work_dir = str(tmp_path)
    step.opts.hfun_file = 'hfun.msh'
    step.opts.geom_file = 'geom.msh'
    step.opts.jcfg_file = 'jigsaw.jig'

    # no river network file is written: with the constraints off, the step
    # must not read one
    saved_meshes = {}

    def fake_savemsh(filename, mesh):
        saved_meshes[filename] = mesh

    monkeypatch.setattr(jigsawpy, 'savemsh', fake_savemsh)
    monkeypatch.setattr(
        'polaris.mesh.spherical.unified.base_mesh.write_jigsaw_config',
        lambda *args, **kwargs: None,
    )
    monkeypatch.setattr(
        'polaris.mesh.spherical.unified.base_mesh.check_call',
        lambda *args, **kwargs: None,
    )

    lon = np.array([0.0, 180.0, 360.0])
    lat = np.array([-10.0, 10.0])
    cell_width = np.full((lat.size, lon.size), 30.0)

    step.config.set('river_network', 'base_mesh_simplify_tolerance_km', '2.0')
    step.config.set('river_network', 'base_mesh_river_constraints', 'false')
    step.make_jigsaw_mesh(lon=lon, lat=lat, cell_width=cell_width)

    geom = saved_meshes['geom.msh']
    assert geom.mshID == 'ELLIPSOID-MESH'
    assert geom.vert2.size == 0
    assert geom.edge2.size == 0


def test_drop_constraints_near_ocean_drops_edges_by_the_ocean():
    pytest.importorskip('jigsawpy')
    from polaris.mesh.spherical.jigsaw import import_jigsawpy

    temp = import_jigsawpy().jigsaw_msh_t()
    # ocean west of the prime meridian, on a 1-degree global grid
    lat = np.arange(-89.5, 90.0, 1.0)
    lon = np.arange(-179.5, 180.0, 1.0)
    ocean_mask = np.broadcast_to(lon < 0.0, (lat.size, lon.size))

    # nodes on the equator: in the ocean, then 105, 283 and 393 km from the
    # nearest ocean cell center, at (+/-0.5, -0.5)
    node_lon = np.radians([-10.0, 0.3, 2.0, 3.0])
    vert2 = np.zeros(4, dtype=temp.VERT2_t)
    vert2['coord'][:, 0] = node_lon
    edge2 = np.zeros(3, dtype=temp.EDGE2_t)
    edge2['index'] = [[0, 1], [1, 2], [2, 3]]
    edge2['IDtag'] = [1, 1, 1]

    vert2, edge2 = _drop_constraints_near_ocean(
        vert2=vert2,
        edge2=edge2,
        ocean_mask=ocean_mask,
        lat=lat,
        lon=lon,
        clip_distance_km=150.0,
        earth_radius_km=6371.0,
    )

    np.testing.assert_allclose(
        np.degrees(vert2['coord'][:, 0]), np.array([2.0, 3.0])
    )
    np.testing.assert_array_equal(edge2['index'], np.array([[0, 1]]))


def test_read_geojson_line_mesh_deduplicates_shared_endpoints(tmp_path):
    pytest.importorskip('jigsawpy')
    # Two LineString features that share the endpoint [10.0, 5.0]. Without
    # deduplication this creates two coincident vert2 entries, which causes
    # JIGSAW to produce degenerate mesh cells.
    feature_collection = {
        'type': 'FeatureCollection',
        'features': [
            {
                'type': 'Feature',
                'geometry': {
                    'type': 'LineString',
                    'coordinates': [[0.0, 0.0], [10.0, 5.0]],
                },
            },
            {
                'type': 'Feature',
                'geometry': {
                    'type': 'LineString',
                    'coordinates': [[10.0, 5.0], [20.0, 0.0]],
                },
            },
        ],
    }
    geojson_path = tmp_path / 'rivers.geojson'
    geojson_path.write_text(json.dumps(feature_collection), encoding='utf-8')

    vert2, edge2 = _read_geojson_line_mesh(
        str(geojson_path), snap_tolerance_km=1.0, earth_radius_km=6371.0
    )

    # Three unique vertices, not four.
    assert vert2 is not None
    assert vert2.size == 3

    # No duplicate rows in vert2.
    coords_deg = np.degrees(vert2['coord'])
    unique_rows = np.unique(coords_deg, axis=0)
    assert unique_rows.shape[0] == 3

    # Two edges total; the shared vertex appears in both.
    assert edge2 is not None
    assert edge2.size == 2

    shared_idx = int(
        np.argmin(
            np.abs(coords_deg[:, 0] - 10.0) + np.abs(coords_deg[:, 1] - 5.0)
        )
    )
    assert shared_idx in edge2['index'][0]
    assert shared_idx in edge2['index'][1]

    # IDtags distinguish the two features.
    np.testing.assert_array_equal(
        edge2['IDtag'], np.array([1, 2], dtype=np.int32)
    )


def test_read_geojson_line_mesh_drops_degenerate_edges_after_dedup(tmp_path):
    pytest.importorskip('jigsawpy')
    # A two-point LineString whose both points duplicate an interior vertex of
    # a longer feature. After deduplication the short feature collapses to a
    # single vertex and its constraint edge must be dropped.
    feature_collection = {
        'type': 'FeatureCollection',
        'features': [
            {
                'type': 'Feature',
                'geometry': {
                    'type': 'LineString',
                    'coordinates': [[0.0, 0.0], [5.0, 5.0], [10.0, 0.0]],
                },
            },
            {
                'type': 'Feature',
                'geometry': {
                    'type': 'LineString',
                    # Both points are duplicates of the same vertex above —
                    # this edge becomes degenerate after deduplication.
                    'coordinates': [[5.0, 5.0], [5.0, 5.0]],
                },
            },
        ],
    }
    geojson_path = tmp_path / 'rivers.geojson'
    geojson_path.write_text(json.dumps(feature_collection), encoding='utf-8')

    vert2, edge2 = _read_geojson_line_mesh(
        str(geojson_path), snap_tolerance_km=1.0, earth_radius_km=6371.0
    )

    # Three unique vertices.
    assert vert2 is not None
    assert vert2.size == 3

    # Only the two non-degenerate edges from Feature 1 survive.
    assert edge2 is not None
    assert edge2.size == 2
    np.testing.assert_array_equal(
        edge2['IDtag'], np.array([1, 1], dtype=np.int32)
    )

    # No edge maps a vertex to itself.
    assert not np.any(edge2['index'][:, 0] == edge2['index'][:, 1])


def test_get_regional_extent_uses_conus_example_for_global_bounds():
    extent = _get_regional_extent(
        bounds=(-170.0, 170.0, -60.0, 70.0), padding=3.0
    )

    assert extent == CONUS_EXTENT


def _write_land_sizing_field(work_dir, lat, lon):
    """
    Write a sizing field with no effective ocean, so no constraint is
    dropped for being near it.
    """
    ds = xr.Dataset(
        dict(
            effective_ocean_mask=(
                ('lat', 'lon'),
                np.zeros((lat.size, lon.size), dtype=np.int8),
            )
        ),
        coords=dict(lat=lat, lon=lon),
    )
    ds.to_netcdf(work_dir / 'sizing_field.nc')
