import numpy as np
from scipy.interpolate import RegularGridInterpolator
from scipy.ndimage import distance_transform_edt

_TRACER_CHUNK_CELLS = 10000


def horizontal_interpolate_levels(
    src_depth: np.ndarray,
    src_lat: np.ndarray,
    src_lon: np.ndarray,
    src_data: np.ndarray,
    tgt_lat: np.ndarray,
    tgt_lon: np.ndarray,
) -> np.ndarray:
    """
    Horizontally interpolate 3D ``(depth, lat, lon)`` slabs onto target cells.

    Each slab fills masked land NaNs with the nearest valid ocean point (on a
    longitudinally wrapped domain) and appends a cyclic seam column so target
    cells near 0/360 degrees interpolate smoothly.
    """
    n_levels = src_depth.size
    n_cells = tgt_lat.size

    use_360 = float(np.min(src_lon)) >= 0.0
    src_lon_wrapped = _normalize_lon(src_lon, to_360=use_360)
    tgt_lon_wrapped = _normalize_lon(tgt_lon, to_360=use_360)

    lon_order = np.argsort(src_lon_wrapped)
    src_lon_sorted = src_lon_wrapped[lon_order]
    lat_order = np.argsort(src_lat)
    src_lat_sorted = src_lat[lat_order]

    lon_extended = np.concatenate(
        [src_lon_sorted, [src_lon_sorted[0] + 360.0]]
    )
    lon_origin = src_lon_sorted[0]
    tgt_lon_shifted = lon_origin + np.mod(tgt_lon_wrapped - lon_origin, 360.0)
    tgt_lat_clamped = np.clip(tgt_lat, src_lat_sorted[0], src_lat_sorted[-1])
    pts = np.column_stack([tgt_lat_clamped, tgt_lon_shifted])

    out = np.full((n_levels, n_cells), np.nan, dtype=float)
    for k in range(n_levels):
        slab = src_data[k, :, :][lat_order, :][:, lon_order]
        nan_mask = np.isnan(slab)
        if nan_mask.any() and not nan_mask.all():
            ind = distance_transform_edt(
                nan_mask, return_distances=False, return_indices=True
            )
            slab = slab[tuple(ind)]
        slab_extended = np.concatenate([slab, slab[:, :1]], axis=1)
        interp = RegularGridInterpolator(
            (src_lat_sorted, lon_extended),
            slab_extended,
            method='linear',
            bounds_error=False,
            fill_value=np.nan,
        )
        out[k, :] = interp(pts)
    return out


def vertical_interpolate_and_extrapolate(
    src_depth: np.ndarray,
    field_horiz: np.ndarray,
    tgt_depth: np.ndarray,
    max_level_cell: np.ndarray,
    min_level_cell: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """
    Vertically interpolate ``(nSrcLevels, nCells)`` profiles onto target
    midpoints ``tgt_depth`` with constant shallow and deep extension.

    ``min_level_cell`` and ``max_level_cell`` are 0-based inclusive indices
    (with ``max_level_cell < 0`` marking dry columns).
    """
    src_depth = np.asarray(src_depth, dtype=float)
    order = np.argsort(src_depth)
    z_src = src_depth[order]
    profiles = np.asarray(field_horiz, dtype=float)[order, :]

    n_cells = profiles.shape[1]
    n_vert = int(tgt_depth.shape[-1])
    min_lev = (
        np.zeros(n_cells, dtype=int)
        if min_level_cell is None
        else np.asarray(min_level_cell, dtype=int)
    )
    max_lev = np.minimum(np.asarray(max_level_cell, dtype=int), n_vert - 1)

    wet_cells = max_lev >= min_lev
    if z_src.size >= 2 and (
        not wet_cells.any() or np.all(np.isfinite(profiles[:, wet_cells]))
    ):
        return _vertical_interp_chunked(
            z_src, profiles, tgt_depth, min_lev, max_lev
        )
    return _vertical_interp_columnwise(
        z_src, profiles, tgt_depth, min_lev, max_lev
    )


def apply_bounds(
    field: np.ndarray,
    mask: np.ndarray,
    vmin: float,
    vmax: float,
    label: str,
    clip: bool,
) -> tuple[np.ndarray, dict[str, float | int]]:
    """
    Check or clip active ``field[mask]`` values against ``[vmin, vmax]``.
    """
    vals = field[mask]
    if vals.size == 0:
        raise ValueError(f'No valid values produced for {label}.')

    below = vals < vmin
    above = vals > vmax
    n_bad = int(np.count_nonzero(below) + np.count_nonzero(above))
    stats: dict[str, float | int] = {
        'min': float(np.nanmin(vals)),
        'max': float(np.nanmax(vals)),
        'count': int(vals.size),
        'n_out_of_bounds': n_bad,
    }
    if n_bad > 0 and not clip:
        raise ValueError(
            f'{label} out-of-bounds: {n_bad} values outside '
            f'[{vmin}, {vmax}]. Enable clipping to clamp instead of failing.'
        )
    if clip and n_bad > 0:
        field = np.array(field, copy=True)
        clip_mask = np.logical_and(
            mask, np.logical_or(field < vmin, field > vmax)
        )
        field[clip_mask] = np.clip(field[clip_mask], vmin, vmax)
    return field, stats


def count_deep_extrapolated_points(
    target_depth: np.ndarray,
    max_level_cell: np.ndarray,
    max_source_depth: float,
    write_mask: np.ndarray,
    min_level_cell: np.ndarray | None = None,
) -> int:
    """
    Count written points whose physical depth exceeds ``max_source_depth``.
    """
    n_cells, n_vert = write_mask.shape
    min_lev = (
        np.zeros(n_cells, dtype=int)
        if min_level_cell is None
        else np.asarray(min_level_cell, dtype=int)
    )
    max_lev = np.minimum(np.asarray(max_level_cell, dtype=int), n_vert - 1)
    levels = np.arange(n_vert)[np.newaxis, :]
    active = (
        (max_lev[:, np.newaxis] >= 0)
        & (levels >= min_lev[:, np.newaxis])
        & (levels <= max_lev[:, np.newaxis])
        & write_mask
    )
    depths = (
        np.broadcast_to(target_depth[np.newaxis, :], (n_cells, n_vert))
        if target_depth.ndim == 1
        else target_depth
    )
    return int(np.count_nonzero(active & (depths > max_source_depth)))


def _normalize_lon(lon_deg: np.ndarray, to_360: bool) -> np.ndarray:
    if to_360:
        return np.mod(lon_deg, 360.0)
    lon = np.mod(lon_deg + 180.0, 360.0) - 180.0
    lon[lon == -180.0] = 180.0
    return lon


def _vertical_interp_chunked(
    z_src: np.ndarray,
    profiles: np.ndarray,
    tgt_depth: np.ndarray,
    min_lev: np.ndarray,
    max_lev: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    n_src, n_cells = profiles.shape
    n_vert = int(tgt_depth.shape[-1])
    out = np.full((n_cells, n_vert), np.nan, dtype=float)
    write_mask = np.zeros((n_cells, n_vert), dtype=bool)
    levels = np.arange(n_vert)

    for start in range(0, n_cells, _TRACER_CHUNK_CELLS):
        stop = min(start + _TRACER_CHUNK_CELLS, n_cells)
        cells = slice(start, stop)
        valid = (
            (max_lev[cells, np.newaxis] >= 0)
            & (levels >= min_lev[cells, np.newaxis])
            & (levels <= max_lev[cells, np.newaxis])
        )
        if not valid.any():
            continue
        cell_idx, lev_idx = np.nonzero(valid)
        z = (
            tgt_depth[lev_idx]
            if tgt_depth.ndim == 1
            else tgt_depth[cells, :][valid]
        )
        idx = np.clip(
            np.searchsorted(z_src, z, side='right') - 1, 0, n_src - 2
        )
        dz_src = z_src[idx + 1] - z_src[idx]
        dz = z - z_src[idx]
        shallow = z <= z_src[0]
        deep = z >= z_src[-1]

        chunk_vals = np.ascontiguousarray(profiles[:, cells].T, dtype=float)
        flat = chunk_vals.ravel()
        first = cell_idx * n_src
        lower = flat[first + idx]
        upper = flat[first + idx + 1]
        result = (upper - lower) / dz_src * dz + lower
        result = np.where(shallow, flat[first], result)
        result = np.where(deep, flat[first + n_src - 1], result)

        finite = np.isfinite(result)
        chunk_out = out[cells, :]
        chunk_mask = write_mask[cells, :]
        valid_positions = np.flatnonzero(valid)
        chunk_out.ravel()[valid_positions[finite]] = result[finite]
        chunk_mask.ravel()[valid_positions[finite]] = True

    return out, write_mask


def _vertical_interp_columnwise(
    z_src: np.ndarray,
    profiles: np.ndarray,
    tgt_depth: np.ndarray,
    min_lev: np.ndarray,
    max_lev: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    n_cells = profiles.shape[1]
    n_vert = int(tgt_depth.shape[-1])
    out = np.full((n_cells, n_vert), np.nan, dtype=float)
    write_mask = np.zeros((n_cells, n_vert), dtype=bool)

    for i_cell in range(n_cells):
        kmin = int(min_lev[i_cell])
        kmax = int(max_lev[i_cell])
        if kmax < 0 or kmax < kmin:
            continue
        profile = profiles[:, i_cell]
        finite = np.isfinite(profile)
        if int(np.count_nonzero(finite)) < 2:
            continue
        z_col = z_src[finite]
        p_col = profile[finite]
        ztgt = (
            tgt_depth[kmin : kmax + 1]
            if tgt_depth.ndim == 1
            else tgt_depth[i_cell, kmin : kmax + 1]
        )
        interp_vals = np.interp(ztgt, z_col, p_col)
        interp_vals[ztgt > z_col[-1]] = p_col[-1]
        interp_vals[ztgt < z_col[0]] = p_col[0]
        finite_out = np.isfinite(interp_vals)
        out[i_cell, kmin : kmax + 1][finite_out] = interp_vals[finite_out]
        write_mask[i_cell, kmin : kmax + 1][finite_out] = True

    return out, write_mask
