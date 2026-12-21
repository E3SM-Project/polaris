import numpy as np
import pytest
import xarray as xr
from scipy.sparse.csgraph import dijkstra

from polaris.tasks.e3sm.init.component_inputs.snow_capping_runoff import (
    OVER_LIMIT_TOLERANCE,
    build_ocean_graph,
    build_snow_capping_map,
    conservation_error,
    glaciated_area,
    lon_lat_to_xyz,
    map_dataset,
    outlets_from_network,
    route_to_outlets,
)

#: The cell spacing of the synthetic worlds, in radians (about 64 km)
SPACING = 0.01


def _world(rows, cut_latitude=None):
    """
    A grid world from rows of characters: ``O`` for ocean, ``L`` for land.

    Cells are squares of side ``SPACING`` centered near the equator, with
    the first row northernmost.  Ocean cells are joined to their four
    neighbours.
    """
    grid = np.array([list(row) for row in rows])
    n_rows, n_cols = grid.shape
    lat = (0.5 * (n_rows - 1) - np.arange(n_rows)) * SPACING
    lon = np.arange(n_cols) * SPACING
    lon2d, lat2d = np.meshgrid(lon, lat)
    area2d = SPACING**2 * np.cos(lat2d)

    is_ocean = grid == 'O'
    ocean_index = np.full(grid.shape, -1)
    ocean_index[is_ocean] = np.arange(is_ocean.sum())

    edges = []
    coastal = np.zeros(is_ocean.sum(), dtype=bool)
    for j, i in zip(*np.nonzero(is_ocean), strict=True):
        cell = ocean_index[j, i]
        for dj, di in ((0, 1), (1, 0), (0, -1), (-1, 0)):
            jj, ii = j + dj, i + di
            inside = 0 <= jj < n_rows and 0 <= ii < n_cols
            if inside and is_ocean[jj, ii]:
                if (dj, di) in ((0, 1), (1, 0)):
                    edges.append((cell, ocean_index[jj, ii]))
            elif inside:
                coastal[cell] = True
    cells_on_edge = np.array(edges, dtype=np.int64).reshape(-1, 2)
    ocean_xyz = lon_lat_to_xyz(lon2d[is_ocean], lat2d[is_ocean])
    dc_edge = np.arccos(
        np.clip(
            (
                ocean_xyz[cells_on_edge[:, 0]] * ocean_xyz[cells_on_edge[:, 1]]
            ).sum(axis=1),
            -1.0,
            1.0,
        )
    )
    ocean = build_ocean_graph(
        xyz=ocean_xyz,
        area=area2d[is_ocean],
        lat=lat2d[is_ocean],
        coastal=coastal,
        cells_on_edge=cells_on_edge,
        dc_edge=dc_edge,
        cut_latitude=cut_latitude,
    )
    is_land = grid == 'L'
    land_index = np.full(grid.shape, -1)
    land_index[is_land] = np.arange(is_land.sum())
    land = {
        'xyz': lon_lat_to_xyz(lon2d[is_land], lat2d[is_land]),
        'area': area2d[is_land],
        'lon': lon2d[is_land],
        'lat': lat2d[is_land],
        'index': land_index,
    }
    return ocean, land, ocean_index


def _build(ocean, land, glaciated, max_concentration=20.0, **kwargs):
    return build_snow_capping_map(
        land_xyz=land['xyz'],
        land_area=land['area'],
        land_reference=glaciated,
        ocean=ocean,
        limit=max_concentration,
        **kwargs,
    )


def _open_sea(n_land_rows, n_ocean_rows=25, n_cols=41):
    return ['L' * n_cols] * n_land_rows + ['O' * n_cols] * n_ocean_rows


def test_one_cell_catchment_stays_in_entry_cell():
    ocean, land, ocean_index = _world(_open_sea(n_land_rows=3))
    glaciated = np.zeros(land['area'].size)
    source = land['index'][2, 20]
    glaciated[source] = land['area'][source]

    result = _build(ocean, land, glaciated)

    column = result.matrix[:, source].toarray().ravel()
    assert np.count_nonzero(column) == 1
    assert column[ocean_index[3, 20]] > 0.0


def test_small_catchment_spreads_over_its_minimum_footprint_only():
    ocean, land, ocean_index = _world(_open_sea(n_land_rows=3))
    glaciated = np.zeros(land['area'].size)
    source = land['index'][2, 20]
    glaciated[source] = land['area'][source]
    min_radius = 2.5 * SPACING
    entry = ocean_index[3, 20]

    result = _build(ocean, land, glaciated, min_radius=min_radius)

    column = result.matrix[:, source].toarray().ravel()
    distance = dijkstra(ocean.graph, indices=entry)
    within = distance <= min_radius
    assert within.sum() > 1
    np.testing.assert_array_equal(column > 0.0, within)
    # even by area: the same flux density in every cell of the footprint
    np.testing.assert_allclose(column[within], column[entry])
    assert conservation_error(result.matrix, land['area'], ocean.area) < 1e-12


def test_large_catchment_spreads_past_its_minimum_footprint():
    ocean, land, ocean_index = _world(_open_sea(n_land_rows=3))
    glaciated = np.zeros(land['area'].size)
    source = land['index'][2, 20]
    glaciated[source] = 200.0 * land['area'][source]
    min_radius = 2.5 * SPACING
    max_concentration = 20.0

    result = _build(
        ocean, land, glaciated, max_concentration, min_radius=min_radius
    )

    column = result.matrix[:, source].toarray().ravel()
    distance = dijkstra(ocean.graph, indices=ocean_index[3, 20])
    assert np.any((column > 0.0) & (distance > min_radius))
    assert result.concentration.max() <= max_concentration * (
        1.0 + OVER_LIMIT_TOLERANCE
    )


def test_large_catchment_stays_under_limit_and_conserves():
    ocean, land, _ = _world(_open_sea(n_land_rows=3))
    glaciated = np.zeros(land['area'].size)
    source = land['index'][2, 20]
    # far more glaciated area than the cell holds stands in for the wedge of
    # interior that drains to one coastal cell
    glaciated[source] = 200.0 * land['area'][source]
    max_concentration = 20.0

    result = _build(ocean, land, glaciated, max_concentration)

    assert result.concentration.max() <= max_concentration * (
        1.0 + OVER_LIMIT_TOLERANCE
    )
    # the footprint is sized to the limit rather than over-spread
    assert result.concentration.max() > 0.9 * max_concentration
    assert np.count_nonzero(result.matrix[:, source].toarray()) > 1
    assert conservation_error(result.matrix, land['area'], ocean.area) < 1e-12


def test_overlapping_footprints_end_under_limit():
    ocean, land, _ = _world(_open_sea(n_land_rows=3))
    glaciated = np.zeros(land['area'].size)
    for i in range(15, 26):
        source = land['index'][2, i]
        glaciated[source] = 60.0 * land['area'][source]
    max_concentration = 20.0

    result = _build(ocean, land, glaciated, max_concentration)

    assert result.concentration.max() <= max_concentration * (
        1.0 + OVER_LIMIT_TOLERANCE
    )
    assert conservation_error(result.matrix, land['area'], ocean.area) < 1e-12


def test_runoff_does_not_cross_land_barrier():
    # two seas side by side, separated by a one-cell land wall that does not
    # reach the far edge of the world, so they connect only far to the south
    rows = ['L' * 41] * 3
    rows += ['O' * 20 + 'L' + 'O' * 20] * 30
    rows += ['O' * 41] * 2
    ocean, land, ocean_index = _world(rows)
    glaciated = np.zeros(land['area'].size)
    source = land['index'][2, 18]
    glaciated[source] = 100.0 * land['area'][source]

    result = _build(ocean, land, glaciated)

    column = result.matrix[:, source].toarray().ravel()
    east = ocean_index[3:13, 21:]
    west = ocean_index[3:13, :20]
    assert column[west.ravel()].sum() > 0.0
    # cells just across the wall are closer in a straight line than much of
    # the western footprint, but reachable only by going around it
    assert column[east.ravel()].sum() == 0.0


def test_cut_latitude_keeps_footprints_on_one_side():
    rows = _open_sea(n_land_rows=3, n_ocean_rows=30)
    # the cut runs through the open sea, a few rows south of the coast
    cut_latitude = np.rad2deg((0.5 * (len(rows) - 1) - 7.5) * SPACING)
    ocean, land, _ = _world(rows, cut_latitude=cut_latitude)
    glaciated = np.zeros(land['area'].size)
    source = land['index'][2, 20]
    glaciated[source] = 200.0 * land['area'][source]

    result = _build(ocean, land, glaciated)

    column = result.matrix[:, source].toarray().ravel()
    south = ocean.lat < np.deg2rad(cut_latitude)
    assert column[south].sum() == 0.0
    assert result.concentration.max() <= 20.0 * (1.0 + OVER_LIMIT_TOLERANCE)


def test_glaciated_area_is_conserved():
    rng = np.random.default_rng(seed=0)
    land_lon = rng.uniform(0.0, 0.2, size=50)
    land_lat = rng.uniform(-0.1, 0.1, size=50)
    glacier_lon = np.arange(-1.0, 13.0, 0.05) + 0.025
    glacier_lat = np.arange(-7.0, 7.0, 0.05) + 0.025
    pct = rng.uniform(0.0, 100.0, size=(glacier_lat.size, glacier_lon.size))
    pct[pct < 50.0] = 0.0
    landmask = np.ones_like(pct, dtype=np.int16)
    landmask[:, :10] = 0

    area = glaciated_area(
        land_lon, land_lat, glacier_lon, glacier_lat, pct, landmask
    )

    dlat = np.deg2rad(0.05)
    lat = np.deg2rad(glacier_lat)
    row_area = np.deg2rad(0.05) * (
        np.sin(lat + 0.5 * dlat) - np.sin(lat - 0.5 * dlat)
    )
    expected = (row_area[:, np.newaxis] * pct / 100.0 * landmask).sum()
    assert area.sum() == pytest.approx(expected, rel=1e-12)


def test_map_dataset_is_one_based_with_both_grids():
    ocean, land, _ = _world(_open_sea(n_land_rows=3, n_ocean_rows=10))
    glaciated = 50.0 * land['area']
    result = _build(ocean, land, glaciated)

    ds_land = _scrip(land['lon'], land['lat'], land['area'])
    ocean_lon = np.arctan2(ocean.xyz[:, 1], ocean.xyz[:, 0])
    ds_ocean = _scrip(ocean_lon, ocean.lat, ocean.area)
    ds = map_dataset(result.matrix, ds_land, ds_ocean)

    assert ds.sizes['n_a'] == land['area'].size
    assert ds.sizes['n_b'] == ocean.n_cells
    assert ds.sizes['n_s'] == result.matrix.nnz
    assert ds.row.min() >= 1 and ds.row.max() <= ocean.n_cells
    assert ds.col.min() >= 1 and ds.col.max() <= land['area'].size
    delivered = np.bincount(
        ds.col.values - 1,
        weights=ds.S.values * ds.area_b.values[ds.row.values - 1],
    )
    np.testing.assert_allclose(delivered, ds.area_a.values, rtol=1e-12)


def _scrip(lon, lat, area):
    n = lon.size
    ds = xr.Dataset()
    ds['grid_center_lon'] = ('grid_size', lon)
    ds['grid_center_lat'] = ('grid_size', lat)
    ds['grid_corner_lon'] = (
        ('grid_size', 'grid_corners'),
        np.repeat(lon[:, np.newaxis], 4, axis=1),
    )
    ds['grid_corner_lat'] = (
        ('grid_size', 'grid_corners'),
        np.repeat(lat[:, np.newaxis], 4, axis=1),
    )
    ds['grid_area'] = ('grid_size', area)
    ds['grid_imask'] = ('grid_size', np.ones(n, dtype=np.int32))
    for name in ('grid_center_lon', 'grid_center_lat'):
        ds[name].attrs['units'] = 'radians'
    return ds


def test_smoothing_keeps_limit_barrier_and_conservation():
    rows = ['L' * 41] * 3
    rows += ['O' * 20 + 'L' + 'O' * 20] * 30
    rows += ['O' * 41] * 2
    ocean, land, ocean_index = _world(rows)
    glaciated = np.zeros(land['area'].size)
    for i in range(12, 19):
        source = land['index'][2, i]
        glaciated[source] = 60.0 * land['area'][source]
    max_concentration = 20.0

    filled = _build(ocean, land, glaciated)
    smoothed = _build(ocean, land, glaciated, smoothing_steps=3)

    assert smoothed.concentration.max() <= max_concentration * (
        1.0 + OVER_LIMIT_TOLERANCE
    )
    # smoothing softens the edge, so the peak can only come down
    assert smoothed.concentration.max() <= filled.concentration.max() * (
        1.0 + OVER_LIMIT_TOLERANCE
    )
    assert smoothed.matrix.nnz > filled.matrix.nnz
    assert (
        conservation_error(smoothed.matrix, land['area'], ocean.area) < 1e-12
    )
    east = ocean_index[3:13, 21:].ravel()
    assert smoothed.concentration[east].sum() == 0.0


def _land_grid(n_rows, n_cols):
    """
    Four-neighbour adjacency of a land grid whose outer ring borders ocean.
    """
    index = np.arange(n_rows * n_cols).reshape(n_rows, n_cols)
    cells_on_cell = np.full((index.size, 4), -1, dtype=np.int64)
    for j in range(n_rows):
        for i in range(n_cols):
            steps = ((0, 1), (1, 0), (0, -1), (-1, 0))
            for slot, (dj, di) in enumerate(steps):
                jj, ii = j + dj, i + di
                if 0 <= jj < n_rows and 0 <= ii < n_cols:
                    cells_on_cell[index[j, i], slot] = index[jj, ii]
    return index, cells_on_cell, np.full(index.size, 4)


def test_routing_follows_elevation_and_fills_pits():
    index, cells_on_cell, n_edges = _land_grid(5, 9)
    # a valley sloping to the west coast, with a pit in the middle and a
    # ridge along the north and south edges
    elevation = np.add.outer(np.zeros(5), np.arange(9) * 10.0) + 1.0
    elevation[0, :] += 1000.0
    elevation[-1, :] += 1000.0
    elevation[:, -1] += 1000.0
    elevation[2, 4] = -50.0
    unrouted = np.zeros(index.size, dtype=bool)

    outlet = route_to_outlets(
        cells_on_cell, n_edges, elevation.ravel(), unrouted
    )

    valley = index[1:4, 1:8].ravel()
    # every valley cell, the pit included, drains out the low west end
    assert np.all(np.isin(outlet[valley], index[1:4, 0]))
    # coastal cells are their own outlets
    coast = np.concatenate([index[0], index[-1], index[:, 0], index[:, -1]])
    assert np.all(outlet[coast] == coast)


def test_unrouted_cells_are_their_own_outlets():
    index, cells_on_cell, n_edges = _land_grid(5, 5)
    elevation = np.full(index.size, 100.0)
    elevation[index[2, 0]] = 0.0
    unrouted = np.zeros(index.size, dtype=bool)
    unrouted[index[2, 2]] = True

    outlet = route_to_outlets(cells_on_cell, n_edges, elevation, unrouted)

    assert outlet[index[2, 2]] == index[2, 2]
    assert np.all(outlet[outlet != np.arange(index.size)] != index[2, 2])


def test_routed_catchment_spreads_from_outlet():
    ocean, land, _ = _world(_open_sea(n_land_rows=3))
    glaciated = np.zeros(land['area'].size)
    upstream = land['index'][0, 5:15]
    glaciated[upstream] = 10.0 * land['area'][upstream]
    outlet = np.arange(land['area'].size)
    outlet[upstream] = land['index'][2, 20]

    result = _build(ocean, land, glaciated, land_outlet=outlet)

    assert result.concentration.max() <= 20.0 * (1.0 + OVER_LIMIT_TOLERANCE)
    # all the routed runoff enters next to the outlet, so its footprint
    # spreads even though no single cell's own runoff would
    footprint = result.footprints[result.entry[land['index'][2, 20]]]
    assert footprint.cells.size > 1


def _network_cells(n_cells):
    """
    Unit-sphere centers for a row of land cells.
    """
    lon = np.arange(n_cells) * SPACING
    return lon_lat_to_xyz(lon, np.zeros(n_cells))


def test_network_routing_follows_downstream_ids_in_any_order():
    # cells 0 -> 1 -> 2 (outlet) and 3 -> 4 (outlet); the network lists
    # the cells in reverse order, with IDs that are not their positions
    land_xyz = _network_cells(5)
    order = np.arange(5)[::-1]
    ids = 10 * (order + 1)
    downstream_of = {0: 1, 1: 2, 3: 4}
    dn_ids = np.array(
        [
            10 * (downstream_of[c] + 1) if c in downstream_of else -9999
            for c in order
        ]
    )
    outlet = outlets_from_network(land_xyz, land_xyz[order], ids, dn_ids)
    np.testing.assert_array_equal(outlet, [2, 2, 2, 4, 4])


def test_network_routing_rejects_cells_that_do_not_match():
    land_xyz = _network_cells(3)
    shifted = _network_cells(4)[1:]
    with pytest.raises(ValueError, match='tolerance'):
        outlets_from_network(
            land_xyz, shifted, np.arange(3), np.full(3, -9999)
        )


def test_network_routing_rejects_a_cycle():
    land_xyz = _network_cells(3)
    with pytest.raises(ValueError, match='cycle'):
        outlets_from_network(
            land_xyz, land_xyz, np.array([1, 2, 3]), np.array([2, 3, 1])
        )
