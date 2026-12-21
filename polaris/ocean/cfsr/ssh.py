from typing import Any

import gsw
import numpy as np
import xarray as xr

from polaris.constants import get_constant
from polaris.ocean.cfsr.interp import (
    apply_bounds,
    horizontal_interpolate_levels,
    vertical_interpolate_and_extrapolate,
)
from polaris.ocean.cfsr.source import (
    convert_source_units,
    guess_name,
    physical_depth,
    prepare_source_3d,
)
from polaris.ocean.eos.teos10 import compute_specvol, convert_tracer_pair

HYBRID_PROFILE_VERSION = '2e7b342061'
GRAVITY = get_constant('standard_acceleration_of_gravity')
RHO_SW = get_constant('seawater_density_reference')


def remove_ssh_mean(
    area: np.ndarray,
    cells: np.ndarray,
    height: np.ndarray,
    protected: np.ndarray | None = None,
    preserved_ssh: np.ndarray | None = None,
) -> tuple[np.ndarray, float]:
    """
    Subtract the area-weighted wet-cell mean from ``height``.
    """
    ssh_cells = cells if protected is None else (cells & ~protected)
    if (
        height.shape != ssh_cells.shape
        or not ssh_cells.any()
        or np.any(~np.isfinite(height[ssh_cells]))
        or np.any(~np.isfinite(area[ssh_cells]))
        or np.any(area[ssh_cells] <= 0.0)
    ):
        raise ValueError(
            'SSH mean removal requires finite wet-cell SSH and positive '
            'finite wet-cell areas.'
        )
    mean = float(
        np.sum(area[ssh_cells] * height[ssh_cells]) / np.sum(area[ssh_cells])
    )
    result = np.array(height, dtype=float, copy=True)
    result[ssh_cells] -= mean
    result[~cells] = 0.0
    if protected is not None and preserved_ssh is not None:
        result[protected] = preserved_ssh[protected]
    return result, mean


def read_steric_reference(
    path: str,
    lat_cell: np.ndarray,
    lon_cell: np.ndarray,
    depth_name: str | None = None,
    temp_var: str | None = None,
    salt_var: str | None = None,
    lat_name: str | None = None,
    lon_name: str | None = None,
    depth_units: str | None = None,
    depth_positive: str | None = None,
    temperature_kind: str = 'auto',
    time_index: int | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, str]:
    """
    Read and horizontally interpolate a 1D or 3D steric reference dataset.

    Returns ``(depth, temp_horiz, salt_horiz, tracer_convention)``, where
    ``tracer_convention`` is ``'teos-10'`` if the reference stores conservative
    temperature and absolute salinity (e.g. ``ct_an``/``sa_an``) and
    ``'mpas-ocean'`` (potential temperature and practical salinity) otherwise.
    """
    with xr.open_dataset(path, decode_times=False) as reference:
        names = reference.variables
        resolved_depth = depth_name or guess_name(
            ['depth', 'depthBelowSea', 'z', 'lev', 'level'],
            names,
            'reference physical depth',
        )
        resolved_temp = temp_var or guess_name(
            ['ct_an', 'temperature', 'pt_an', 'thetao', 'avg_pt', 't_an'],
            names,
            'reference temperature',
        )
        resolved_salt = salt_var or guess_name(
            ['sa_an', 'salinity', 's_an', 'so', 's'],
            names,
            'reference salinity',
        )
        coordinate = reference[resolved_depth]
        overrides: dict[str, str] = {}
        if depth_units is not None:
            overrides['units'] = depth_units
        if depth_positive is not None:
            overrides['positive'] = depth_positive
        if overrides:
            coordinate = coordinate.assign_attrs(overrides)
        depth = physical_depth(coordinate)
        depth_dim = reference[resolved_depth].dims[0]
        if depth_dim != resolved_depth:
            reference = reference.swap_dims({depth_dim: resolved_depth})
        order = np.argsort(depth)
        reference = reference.isel({resolved_depth: order})
        depth = depth[order]
        reference[resolved_depth] = xr.DataArray(
            depth, dims=(resolved_depth,), attrs={'units': 'm'}
        )

        kind = _resolve_reference_temperature_kind(
            reference[resolved_temp], resolved_temp, temperature_kind
        )
        reference = _select_reference_time(
            reference, resolved_temp, time_index
        )
        temp, salt = _interpolate_reference_profiles(
            reference=reference,
            depth=depth,
            depth_name=resolved_depth,
            temp_name=resolved_temp,
            salt_name=resolved_salt,
            lat_name=lat_name,
            lon_name=lon_name,
            lat_cell=lat_cell,
            lon_cell=lon_cell,
        )
        if kind == 'in-situ':
            p_dbar = jmd_pressure_bar(depth)[:, np.newaxis] * 10.0
            sa = gsw.SA_from_SP(
                salt, p_dbar, lon_cell[np.newaxis, :], lat_cell[np.newaxis, :]
            )
            temp = gsw.pt0_from_t(sa, temp, p_dbar)
            convention = 'mpas-ocean'
        elif kind == 'conservative':
            convention = 'teos-10'
        else:
            convention = 'mpas-ocean'
    return depth, temp, salt, convention


def compute_steric_ssh(
    area: np.ndarray,
    cells: np.ndarray,
    wet: np.ndarray,
    resting_thickness: np.ndarray,
    temp: np.ndarray,
    salt: np.ndarray,
    ref_temp: np.ndarray,
    ref_salt: np.ndarray,
    eos_type: str = 'teos-10',
    source_convention: str = 'mpas-ocean',
    ref_convention: str = 'mpas-ocean',
    lon_cell: np.ndarray | None = None,
    lat_cell: np.ndarray | None = None,
    ref_bottom_depth: np.ndarray | None = None,
) -> tuple[np.ndarray, float, str]:
    """
    Compute zero-mean open-ocean steric SSH using ``teos-10`` or ``jm``.
    """
    for values in (temp, salt, ref_temp, ref_salt):
        if values.shape != wet.shape or np.any(~np.isfinite(values[wet])):
            raise ValueError(
                'Steric SSH requires complete wet-cell T/S coverage for '
                'source and reference.'
            )

    eos = eos_type.strip().lower()
    bottom = np.cumsum(resting_thickness, axis=1)
    top = bottom - resting_thickness
    mid_depth = 0.5 * (top + bottom)

    if eos == 'jm':
        if ref_bottom_depth is not None:
            ref_top = np.concatenate(([0.0], ref_bottom_depth[:-1]))
            if np.any(~np.isfinite(ref_bottom_depth)) or np.any(
                ref_bottom_depth <= ref_top
            ):
                raise ValueError(
                    'JMD95 requires increasing reference bottom depths.'
                )
            p_bar = jmd_pressure_bar(0.5 * (ref_top + ref_bottom_depth))[
                np.newaxis, :
            ]
        else:
            p_bar = jmd_pressure_bar(mid_depth)
        p_pa = p_bar * 1.0e5
        t_pt, s_sp = _ensure_convention(
            temp,
            salt,
            source_convention,
            'mpas-ocean',
            p_pa,
            lon_cell,
            lat_cell,
        )
        rt_pt, rs_sp = _ensure_convention(
            ref_temp,
            ref_salt,
            ref_convention,
            'mpas-ocean',
            p_pa,
            lon_cell,
            lat_cell,
        )
        density = jmd_density(s_sp, t_pt, p_bar)
        ref_density = jmd_density(rs_sp, rt_pt, p_bar)
        dp = (jmd_pressure_bar(bottom) - jmd_pressure_bar(top)) * 1.0e5
        raw = np.where(
            wet, (1.0 / density - 1.0 / ref_density) * dp / 9.80616, 0.0
        ).sum(axis=1)
        eos_desc = 'JMD95; MPAS reference pressure'
    elif eos in ('teos-10', 'teos10'):
        if lon_cell is None or lat_cell is None:
            raise ValueError(
                'TEOS-10 steric SSH requires cell longitudes and latitudes.'
            )
        p_pa = RHO_SW * GRAVITY * mid_depth
        ct, sa = _ensure_convention(
            temp, salt, source_convention, 'teos-10', p_pa, lon_cell, lat_cell
        )
        ref_ct, ref_sa = _ensure_convention(
            ref_temp,
            ref_salt,
            ref_convention,
            'teos-10',
            p_pa,
            lon_cell,
            lat_cell,
        )
        p_dbar = p_pa / 1.0e4
        specvol = gsw.specvol(sa, ct, p_dbar)
        ref_specvol = gsw.specvol(ref_sa, ref_ct, p_dbar)
        dp = RHO_SW * GRAVITY * resting_thickness
        raw = np.where(wet, (specvol - ref_specvol) * dp / GRAVITY, 0.0).sum(
            axis=1
        )
        eos_desc = 'TEOS-10 (gsw.specvol); hydrostatic reference pressure'
    else:
        raise ValueError(
            f'Unsupported steric SSH eos_type {eos_type!r}; '
            "expected 'teos-10' or 'jm'."
        )

    height, mean = remove_ssh_mean(area=area, cells=cells, height=raw)
    return height, mean, eos_desc


def jmd_pressure_bar(depth: np.ndarray) -> np.ndarray:
    """
    MPAS Jackett-McDougall reference pressure in bar.
    """
    return (
        0.059808 * np.expm1(-0.025 * depth)
        + 0.100766 * depth
        + 2.28405e-7 * depth**2
    )


def jmd_density(
    salt: np.ndarray, temp: np.ndarray, pressure_bar: np.ndarray
) -> np.ndarray:
    """
    Jackett and McDougall (1995) in-situ density in kg m-3 from practical
    salinity (PSU), potential temperature (degC), and pressure (bar).
    """
    s = np.clip(np.asarray(salt, dtype=float), 0.0, 42.0)
    t = np.clip(np.asarray(temp, dtype=float), -2.0, 40.0)
    p = np.asarray(pressure_bar, dtype=float)

    t2 = t * t
    t3 = t2 * t
    t4 = t3 * t
    s3o2 = s * np.sqrt(s)
    p2 = p * p

    rho_fw = (
        999.842594
        + 6.793952e-02 * t
        - 9.095290e-03 * t2
        + 1.001685e-04 * t3
        - 1.120083e-06 * t4
        + 6.536332e-09 * t4 * t
    )
    rho_0 = (
        rho_fw
        + s
        * (
            8.244930e-01
            - 4.089900e-03 * t
            + 7.643800e-05 * t2
            - 8.246700e-07 * t3
            + 5.387500e-09 * t4
        )
        + s3o2 * (-5.724660e-03 + 1.022700e-04 * t - 1.654600e-06 * t2)
        + 4.831400e-04 * s * s
    )

    k_fw = (
        1.965933e04
        + 1.444304e02 * t
        - 1.706103e00 * t2
        + 9.648704e-03 * t3
        - 4.190253e-05 * t4
    )
    k_0 = (
        k_fw
        + s
        * (
            5.284855e01
            - 3.101089e-01 * t
            + 6.283263e-03 * t2
            - 5.084188e-05 * t3
        )
        + s3o2 * (3.886640e-01 + 9.085835e-03 * t - 4.619924e-04 * t2)
    )
    bulk_mod = (
        k_0
        + p
        * (
            3.186519e00
            + 2.212276e-02 * t
            - 2.984642e-04 * t2
            + 1.956415e-06 * t3
        )
        + p * s * (6.704388e-03 - 1.847318e-04 * t + 2.059331e-07 * t2)
        + p * s3o2 * 1.480266e-04
        + p2 * (2.102898e-04 - 1.202016e-05 * t + 1.394680e-07 * t2)
        + p2 * s * (-2.040237e-06 + 6.128773e-08 * t + 6.207323e-10 * t2)
    )
    return rho_0 / (1.0 - p / bulk_mod)


def mpas_geometry(
    ds: xr.Dataset,
    cavity_mode: str = 'reject',
    merge_inactive_resting: bool = False,
) -> dict[str, Any]:
    """
    Validate and extract MPAS-Ocean z-star column geometry.
    """
    required = ['bottomDepth', 'layerThickness', 'maxLevelCell']
    missing = [name for name in required if name not in ds]
    if missing:
        raise ValueError(f'Missing MPAS geometry fields: {missing}')
    movement = str(
        ds.attrs.get('config_vert_coord_movement', 'uniform_stretching')
    )
    if movement != 'uniform_stretching':
        raise ValueError('SSH replacement requires uniform z-star movement.')
    protected = _mpas_protected_cells(ds, cavity_mode)
    if 'vertCoordMovementWeights' in ds and not np.allclose(
        ds.vertCoordMovementWeights.values, 1.0
    ):
        raise ValueError(
            'SSH replacement requires uniform z-star vertical movement '
            'weights.'
        )

    bottom = mpas_array(ds, 'bottomDepth', ('nCells',))
    thickness = mpas_array(ds, 'layerThickness', ('nCells', 'nVertLevels'))
    maximum = mpas_array(ds, 'maxLevelCell', ('nCells',))
    minimum = (
        np.ones_like(maximum)
        if 'minLevelCell' not in ds
        else mpas_array(ds, 'minLevelCell', ('nCells',))
    )
    nlevels = thickness.shape[1]
    _validate_mpas_levels(minimum, maximum, nlevels)

    wet = (
        np.arange(nlevels)[np.newaxis, :] >= (minimum[:, np.newaxis] - 1)
    ) & (np.arange(nlevels)[np.newaxis, :] < maximum[:, np.newaxis])
    cells = maximum > 0
    protected &= cells
    ssh_cells = cells & ~protected
    if not ssh_cells.any():
        raise ValueError('SSH replacement requires open-ocean wet cells.')

    total = np.where(wet, thickness, 0.0).sum(axis=1)
    ssh = (
        mpas_array(ds, 'ssh', ('nCells',))
        if 'ssh' in ds
        else np.where(cells, total - bottom, 0.0)
    )
    _validate_mpas_columns(bottom, ssh, thickness, total, cells, wet)

    resting, repaired = _extract_mpas_resting(
        ds, bottom, ssh, thickness, maximum, cells, wet, merge_inactive_resting
    )
    return {
        'bottom': bottom,
        'ssh': ssh,
        'resting': resting,
        'wet': wet,
        'cells': cells,
        'minimum': np.where(cells, minimum.astype(int) - 1, 0),
        'maximum': np.where(cells, maximum.astype(int) - 1, -1),
        'protected': protected,
        'ssh_cells': ssh_cells,
        'repaired_resting': repaired,
    }


def replace_mpas_ssh(
    ds: xr.Dataset, geometry: dict[str, Any], new_ssh: np.ndarray
) -> np.ndarray:
    """
    Stretch MPAS-Ocean z-star columns to ``new_ssh`` and return ``-zMid`` (m).
    """
    cells = geometry['cells']
    bottom = geometry['bottom']
    new_ssh = np.array(new_ssh, dtype=float, copy=True)
    if new_ssh.shape != bottom.shape:
        raise ValueError('SSH must have one value per MPAS cell.')
    new_ssh[~cells] = geometry['ssh'][~cells]
    protected = geometry['protected']
    new_ssh[protected] = geometry['ssh'][protected]
    if np.any(~np.isfinite(new_ssh[cells])) or np.any(
        (bottom + new_ssh)[cells] <= 0.0
    ):
        raise ValueError('New SSH produces invalid column depths.')

    stretch = np.ones_like(bottom)
    stretch[cells] = (bottom + new_ssh)[cells] / bottom[cells]
    thickness = geometry['resting'] * stretch[:, np.newaxis]

    if 'restingThickness' not in ds:
        ds['restingThickness'] = xr.DataArray(
            geometry['resting'],
            dims=('nCells', 'nVertLevels'),
            attrs={'units': 'm', 'long_name': 'resting layer thickness'},
        )
    elif geometry['repaired_resting'].any():
        original_resting = mpas_array(
            ds, 'restingThickness', ('nCells', 'nVertLevels')
        )
        repaired = geometry['repaired_resting']
        original_resting[repaired] = geometry['resting'][repaired]
        assign_mpas_array(
            ds, 'restingThickness', original_resting, ('nCells', 'nVertLevels')
        )

    if 'ssh' not in ds:
        ds['ssh'] = xr.DataArray(
            new_ssh[np.newaxis, :],
            dims=('Time', 'nCells'),
            attrs={'units': 'm', 'long_name': 'sea surface height'},
        )
    assign_mpas_array(ds, 'ssh', new_ssh, ('nCells',))

    original = mpas_array(ds, 'layerThickness', ('nCells', 'nVertLevels'))
    thickness = np.where(
        geometry['wet'] & ~protected[:, np.newaxis], thickness, original
    )
    assign_mpas_array(
        ds, 'layerThickness', thickness, ('nCells', 'nVertLevels')
    )

    active = np.where(geometry['wet'], thickness, 0.0)
    depths = np.cumsum(active, axis=1) - 0.5 * active
    if 'zMid' in ds:
        previous = mpas_array(ds, 'zMid', ('nCells', 'nVertLevels'))
        zmid = np.where(
            geometry['wet'], new_ssh[:, np.newaxis] - depths, previous
        )
        assign_mpas_array(ds, 'zMid', zmid, ('nCells', 'nVertLevels'))
    if not np.allclose(
        active.sum(axis=1)[cells],
        (bottom + new_ssh)[cells],
        rtol=2e-6,
        atol=1e-6,
    ):
        raise ValueError('Output z-star column depth does not close.')
    return depths - new_ssh[:, np.newaxis]


_OMEGA_CHUNK_CELLS = 100000


def diagnose_omega_ssh(
    bottom_depth: np.ndarray,
    pseudo_thickness: np.ndarray,
    min_level_cell: np.ndarray,
    max_level_cell: np.ndarray,
    surface_pressure: np.ndarray,
    temperature: np.ndarray,
    salinity: np.ndarray,
    eos_type: str = 'teos-10',
) -> np.ndarray:
    """
    Diagnose sea surface height (m) from an Omega state.
    """
    n_cells, n_vert = pseudo_thickness.shape
    levels = np.arange(n_vert)[np.newaxis, :]
    ssh = np.zeros(n_cells, dtype=float)
    for start in range(0, n_cells, _OMEGA_CHUNK_CELLS):
        stop = min(start + _OMEGA_CHUNK_CELLS, n_cells)
        sl = slice(start, stop)
        max_sl = max_level_cell[sl]
        min_sl = min_level_cell[sl]
        cells_sl = max_sl >= 0
        if not cells_sl.any():
            continue
        wet_sl = (
            cells_sl[:, np.newaxis]
            & (levels >= min_sl[:, np.newaxis])
            & (levels <= max_sl[:, np.newaxis])
        )
        h_tilde = np.where(wet_sl, pseudo_thickness[sl], 0.0)
        p_mid = _midpoint_pressure_from_pseudo(surface_pressure[sl], h_tilde)
        spec_vol = _omega_specvol(
            temperature[sl], salinity[sl], p_mid, wet_sl, eos_type
        )
        geom_h = np.where(wet_sl, RHO_SW * spec_vol * h_tilde, 0.0)
        ssh_sl = ssh[sl]
        ssh_sl[cells_sl] = (
            -bottom_depth[sl][cells_sl] + geom_h.sum(axis=1)[cells_sl]
        )
    return ssh


def solve_omega_column_state(
    bottom_depth: np.ndarray,
    ref_pseudo_thickness: np.ndarray,
    min_level_cell: np.ndarray,
    max_level_cell: np.ndarray,
    surface_pressure: np.ndarray,
    target_ssh: np.ndarray,
    src_depth: np.ndarray,
    temp_horiz: np.ndarray,
    salt_horiz: np.ndarray,
    lon_cell: np.ndarray,
    lat_cell: np.ndarray,
    source_convention: str = 'mpas-ocean',
    eos_type: str = 'teos-10',
    temp_bounds: tuple[float, float] = (-2.5, 40.0),
    salt_bounds: tuple[float, float] = (0.0, 42.0),
    clip: bool = False,
    tol: float = 1e-10,
    max_iter: int = 20,
) -> dict[str, Any]:
    """
    Solve ``PseudoThickness = gamma * RefPseudoThickness`` and tracers so
    Omega geometric column depths close to ``bottom_depth + target_ssh``.
    """
    n_cells, n_vert = ref_pseudo_thickness.shape
    levels = np.arange(n_vert)[np.newaxis, :]
    wet = (
        (max_level_cell[:, np.newaxis] >= 0)
        & (levels >= min_level_cell[:, np.newaxis])
        & (levels <= max_level_cell[:, np.newaxis])
    )
    cells = max_level_cell >= 0
    target_col = bottom_depth + target_ssh
    if np.any(~np.isfinite(target_col[cells])) or np.any(
        target_col[cells] <= 0.0
    ):
        raise ValueError('Target SSH produces nonpositive Omega column depth.')

    gamma = np.ones(n_cells, dtype=float)
    h_tilde_out = np.zeros((n_cells, n_vert), dtype=float)
    ct_out = np.full((n_cells, n_vert), np.nan, dtype=float)
    sa_out = np.full((n_cells, n_vert), np.nan, dtype=float)
    spec_vol_out = np.full((n_cells, n_vert), np.nan, dtype=float)
    z_mid_out = np.full((n_cells, n_vert), np.nan, dtype=float)

    temp_stats = _empty_field_stats()
    salt_stats = _empty_field_stats()

    for start in range(0, n_cells, _OMEGA_CHUNK_CELLS):
        stop = min(start + _OMEGA_CHUNK_CELLS, n_cells)
        sl = slice(start, stop)
        chunk_t_stats, chunk_s_stats = _solve_omega_chunk(
            bottom_depth=bottom_depth[sl],
            ref_pseudo=ref_pseudo_thickness[sl],
            wet=wet[sl],
            cells=cells[sl],
            min_lev=min_level_cell[sl],
            max_lev=max_level_cell[sl],
            surf_p=surface_pressure[sl],
            target_col=target_col[sl],
            gamma_out=gamma[sl],
            src_depth=src_depth,
            temp_h=temp_horiz[:, sl],
            salt_h=salt_horiz[:, sl],
            lon_c=lon_cell[sl],
            lat_c=lat_cell[sl],
            source_convention=source_convention,
            eos_type=eos_type,
            temp_bounds=temp_bounds,
            salt_bounds=salt_bounds,
            clip=clip,
            tol=tol,
            max_iter=max_iter,
            h_tilde_out=h_tilde_out[sl],
            ct_out=ct_out[sl],
            sa_out=sa_out[sl],
            spec_vol_out=spec_vol_out[sl],
            z_mid_out=z_mid_out[sl],
        )
        _merge_field_stats(temp_stats, chunk_t_stats)
        _merge_field_stats(salt_stats, chunk_s_stats)

    return {
        'pseudo_thickness': h_tilde_out,
        'temperature': ct_out,
        'salinity': sa_out,
        'spec_vol': spec_vol_out,
        'z_mid': z_mid_out,
        'wet': wet,
        'cells': cells,
        'gamma': gamma,
        'temp_stats': _finalize_field_stats(temp_stats),
        'salt_stats': _finalize_field_stats(salt_stats),
    }


def _empty_field_stats() -> dict[str, float | int]:
    return {
        'min': float('inf'),
        'max': float('-inf'),
        'count': 0,
        'n_out_of_bounds': 0,
    }


def _merge_field_stats(
    acc: dict[str, float | int], chunk: dict[str, float | int]
) -> None:
    c_count = int(chunk.get('count', 0))
    if c_count == 0:
        return
    acc['min'] = min(float(acc['min']), float(chunk['min']))
    acc['max'] = max(float(acc['max']), float(chunk['max']))
    acc['count'] = int(acc['count']) + c_count
    acc['n_out_of_bounds'] = int(acc['n_out_of_bounds']) + int(
        chunk.get('n_out_of_bounds', 0)
    )


def _finalize_field_stats(
    acc: dict[str, float | int],
) -> dict[str, float | int]:
    if int(acc['count']) == 0:
        return {'min': 0.0, 'max': 0.0, 'count': 0, 'n_out_of_bounds': 0}
    return acc


def _solve_omega_chunk(
    bottom_depth: np.ndarray,
    ref_pseudo: np.ndarray,
    wet: np.ndarray,
    cells: np.ndarray,
    min_lev: np.ndarray,
    max_lev: np.ndarray,
    surf_p: np.ndarray,
    target_col: np.ndarray,
    gamma_out: np.ndarray,
    src_depth: np.ndarray,
    temp_h: np.ndarray,
    salt_h: np.ndarray,
    lon_c: np.ndarray,
    lat_c: np.ndarray,
    source_convention: str,
    eos_type: str,
    temp_bounds: tuple[float, float],
    salt_bounds: tuple[float, float],
    clip: bool,
    tol: float,
    max_iter: int,
    h_tilde_out: np.ndarray,
    ct_out: np.ndarray,
    sa_out: np.ndarray,
    spec_vol_out: np.ndarray,
    z_mid_out: np.ndarray,
) -> tuple[dict[str, float | int], dict[str, float | int]]:
    if not cells.any():
        gamma_out[...] = 1.0
        h_tilde_out[...] = 0.0
        return _empty_field_stats(), _empty_field_stats()

    h_ref = np.where(wet, ref_pseudo, 0.0)
    ref_sum = h_ref.sum(axis=1)
    if np.any(ref_sum[cells] <= 0.0):
        raise ValueError('Invalid RefPseudoThickness on wet Omega cells.')

    gamma = np.ones(cells.size, dtype=float)
    gamma[cells] = target_col[cells] / ref_sum[cells]

    n_chunk, n_vert = h_ref.shape
    ct = np.full((n_chunk, n_vert), np.nan, dtype=float)
    sa = np.full((n_chunk, n_vert), np.nan, dtype=float)
    spec_vol = np.full((n_chunk, n_vert), 1.0 / RHO_SW, dtype=float)
    temp_stats = _empty_field_stats()
    salt_stats = _empty_field_stats()
    target_conv = 'teos-10' if eos_type != 'linear' else source_convention

    residual = 0.0
    for _ in range(max_iter):
        h_tilde = gamma[:, np.newaxis] * h_ref
        p_mid = _midpoint_pressure_from_pseudo(surf_p, h_tilde)
        geom_h = np.where(wet, RHO_SW * spec_vol * h_tilde, 0.0)
        z_mid = _geom_midpoints_from_bottom(bottom_depth, geom_h, wet)
        phys_depth = np.maximum(-z_mid, 0.0)

        t_raw, t_mask = vertical_interpolate_and_extrapolate(
            src_depth, temp_h, phys_depth, max_lev, min_lev
        )
        s_raw, s_mask = vertical_interpolate_and_extrapolate(
            src_depth, salt_h, phys_depth, max_lev, min_lev
        )
        if not np.array_equal(t_mask, wet) or not np.array_equal(s_mask, wet):
            raise ValueError(
                'Omega SSH solver requires complete wet-cell T/S coverage.'
            )
        t_raw, temp_stats = apply_bounds(
            t_raw, wet, temp_bounds[0], temp_bounds[1], 'Temperature', clip
        )
        s_raw, salt_stats = apply_bounds(
            s_raw, wet, salt_bounds[0], salt_bounds[1], 'Salinity', clip
        )

        ct, sa = _ensure_convention(
            t_raw,
            s_raw,
            source_convention,
            target_conv,
            p_mid,
            lon_c,
            lat_c,
        )
        spec_vol = _omega_specvol(ct, sa, p_mid, wet, eos_type)
        geom_h = np.where(wet, RHO_SW * spec_vol * h_tilde, 0.0)
        col_depth = geom_h.sum(axis=1)
        residual = float(np.max(np.abs(col_depth[cells] - target_col[cells])))
        if residual < tol:
            break
        gamma[cells] = gamma[cells] * (target_col[cells] / col_depth[cells])
    else:
        raise RuntimeError(
            f'Omega column pseudo-thickness solver did not converge within '
            f'{max_iter} iterations (max residual {residual:.3e} m).'
        )

    gamma_out[...] = gamma
    h_tilde_final = np.where(wet, gamma[:, np.newaxis] * h_ref, 0.0)
    h_tilde_out[...] = h_tilde_final
    ct_out[...] = ct
    sa_out[...] = sa
    spec_vol_out[...] = spec_vol
    z_mid_out[...] = _geom_midpoints_from_bottom(
        bottom_depth,
        np.where(wet, RHO_SW * spec_vol * h_tilde_final, 0.0),
        wet,
    )
    return temp_stats, salt_stats


def mpas_array(ds: xr.Dataset, name: str, dims: tuple[str, ...]) -> np.ndarray:
    """
    Extract an array with ``dims`` from ``ds[name]``, squeezing ``Time=0``.
    """
    field = ds[name]
    for tdim in ('Time', 'time'):
        if tdim in field.dims:
            if field.sizes[tdim] != 1:
                raise ValueError('SSH preparation requires one Time record.')
            field = field.isel({tdim: 0})
    return field.transpose(*dims).values.astype(float)


def assign_mpas_array(
    ds: xr.Dataset, name: str, values: np.ndarray, dims: tuple[str, ...]
) -> None:
    """
    Assign ``values`` with ``dims`` into ``ds[name]``, preserving ``Time``.
    """
    field = ds[name]
    replacement = xr.DataArray(values, dims=dims)
    for tdim in ('Time', 'time'):
        if tdim in field.dims:
            replacement = replacement.expand_dims({tdim: field.sizes[tdim]})
    aligned = np.asarray(
        replacement.transpose(*field.dims).values, dtype=field.dtype
    )
    updated = xr.DataArray(aligned, dims=field.dims, attrs=dict(field.attrs))
    updated.encoding = dict(field.encoding)
    ds[name] = updated


def _ensure_convention(
    temp: np.ndarray,
    salt: np.ndarray,
    source_conv: str,
    target_conv: str,
    pressure_pa: np.ndarray,
    lon_cell: np.ndarray | None,
    lat_cell: np.ndarray | None,
) -> tuple[np.ndarray, np.ndarray]:
    if source_conv == target_conv:
        return temp, salt
    if lon_cell is None or lat_cell is None:
        raise ValueError(
            'Converting between tracer conventions requires cell lon/lat.'
        )
    n_cells, n_vert = temp.shape
    out_t = np.full((n_cells, n_vert), np.nan, dtype=float)
    out_s = np.full((n_cells, n_vert), np.nan, dtype=float)
    p_full = np.broadcast_to(pressure_pa, (n_cells, n_vert))

    for start in range(0, n_cells, _OMEGA_CHUNK_CELLS):
        stop = min(start + _OMEGA_CHUNK_CELLS, n_cells)
        sl = slice(start, stop)
        da_t = xr.DataArray(temp[sl], dims=('nCells', 'nVertLevels'))
        da_s = xr.DataArray(salt[sl], dims=('nCells', 'nVertLevels'))
        da_p = xr.DataArray(p_full[sl], dims=('nCells', 'nVertLevels'))
        chunk_t, chunk_s = convert_tracer_pair(
            temperature=da_t,
            salinity=da_s,
            target=target_conv,
            pressure=da_p,
            lon=lon_cell[sl],
            lat=lat_cell[sl],
        )
        out_t[sl] = chunk_t.values
        out_s[sl] = chunk_s.values
    return out_t, out_s


def _omega_specvol(
    temperature: np.ndarray,
    salinity: np.ndarray,
    p_mid_pa: np.ndarray,
    wet: np.ndarray,
    eos_type: str,
) -> np.ndarray:
    eos = eos_type.strip().lower()
    n_cells, n_vert = temperature.shape
    out = np.full((n_cells, n_vert), np.nan, dtype=float)
    if eos == 'linear':
        density = 1000.0 - 0.2 * temperature + 0.8 * salinity
        valid = wet & np.isfinite(density) & (density > 0.0)
        out[valid] = 1.0 / density[valid]
        return out
    for start in range(0, n_cells, _OMEGA_CHUNK_CELLS):
        stop = min(start + _OMEGA_CHUNK_CELLS, n_cells)
        sl = slice(start, stop)
        w_sl = wet[sl]
        da_sa = xr.DataArray(
            np.where(w_sl, salinity[sl], np.nan),
            dims=('nCells', 'nVertLevels'),
        )
        da_ct = xr.DataArray(
            np.where(w_sl, temperature[sl], np.nan),
            dims=('nCells', 'nVertLevels'),
        )
        da_p = xr.DataArray(p_mid_pa[sl], dims=('nCells', 'nVertLevels'))
        sv = compute_specvol(sa=da_sa, ct=da_ct, p=da_p)
        assert isinstance(sv, xr.DataArray)
        out[sl] = sv.values
    return out


def _midpoint_pressure_from_pseudo(
    surface_pressure: np.ndarray, h_tilde: np.ndarray
) -> np.ndarray:
    dp = RHO_SW * GRAVITY * h_tilde
    p_bot = np.cumsum(dp, axis=1)
    p_top = p_bot - dp
    return surface_pressure[:, np.newaxis] + 0.5 * (p_top + p_bot)


def _geom_midpoints_from_bottom(
    bottom_depth: np.ndarray, geom_thickness: np.ndarray, wet: np.ndarray
) -> np.ndarray:
    dz = np.where(wet, geom_thickness, 0.0)
    sum_above = np.cumsum(dz[:, ::-1], axis=1)[:, ::-1]
    z_top = -bottom_depth[:, np.newaxis] + sum_above
    z_mid = z_top - 0.5 * dz
    return np.where(wet, z_mid, np.nan)


def _resolve_reference_temperature_kind(
    temp_da: xr.DataArray, temp_name: str, kind: str
) -> str:
    if kind != 'auto':
        return kind
    standard = str(temp_da.attrs.get('standard_name', ''))
    if 'conservative_temperature' in standard or temp_name == 'ct_an':
        return 'conservative'
    if 'potential_temperature' in standard or temp_name in (
        'pt_an',
        'thetao',
        'avg_pt',
    ):
        return 'potential'
    if standard == 'sea_water_temperature' or temp_name == 't_an':
        return 'in-situ'
    raise ValueError(
        'Reference temperature kind is ambiguous; specify '
        'temperature_kind explicitly.'
    )


def _select_reference_time(
    reference: xr.Dataset, temp_name: str, time_index: int | None
) -> xr.Dataset:
    if time_index is not None and time_index < 0:
        raise ValueError('Reference time index must be nonnegative.')
    for time_dim in ('time', 'Time', 'month'):
        if time_dim in reference[temp_name].dims:
            idx = time_index
            if idx is None:
                if reference.sizes[time_dim] != 1:
                    raise ValueError(
                        'Select the reference climatology record with '
                        'steric_reference_time_index.'
                    )
                idx = 0
            reference = reference.isel({time_dim: idx})
    return reference


def _interpolate_reference_profiles(
    reference: xr.Dataset,
    depth: np.ndarray,
    depth_name: str,
    temp_name: str,
    salt_name: str,
    lat_name: str | None,
    lon_name: str | None,
    lat_cell: np.ndarray,
    lon_cell: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    is_profile = reference[temp_name].dims == (depth_name,)
    resolved_lat = ''
    resolved_lon = ''
    if not is_profile:
        resolved_lat = lat_name or guess_name(
            ['lat', 'latitude'], reference.variables, 'reference latitude'
        )
        resolved_lon = lon_name or guess_name(
            ['lon', 'longitude'], reference.variables, 'reference longitude'
        )
    profiles: list[np.ndarray] = []
    for name, field_kind in (
        (temp_name, 'temperature'),
        (salt_name, 'salinity'),
    ):
        if is_profile:
            field = reference[name].transpose(depth_name)
            values = convert_source_units(
                field.values.astype(float),
                field.attrs.get('units'),
                field_kind,
            )
            profiles.append(
                np.broadcast_to(
                    values[:, np.newaxis], (depth.size, lat_cell.size)
                ).copy()
            )
        else:
            levels, lat, lon, values = prepare_source_3d(
                reference,
                name,
                depth_name,
                resolved_lat,
                resolved_lon,
                0,
                field_kind,
            )
            profiles.append(
                horizontal_interpolate_levels(
                    levels, lat, lon, values, lat_cell, lon_cell
                )
            )
    return profiles[0], profiles[1]


def _mpas_protected_cells(ds: xr.Dataset, cavity_mode: str) -> np.ndarray:
    protected = np.zeros(ds.sizes['nCells'], dtype=bool)
    for name in (
        'landIceMask',
        'landIceFloatingMask',
        'landIceFraction',
        'landIceFloatingFraction',
        'landIceDraft',
        'landIcePressure',
    ):
        if name in ds:
            values = mpas_array(ds, name, ('nCells',))
            if np.any(~np.isfinite(values)):
                raise ValueError(f'Nonfinite ice-shelf field {name}.')
            protected |= values != 0
    if protected.any():
        if cavity_mode != 'preserve':
            raise ValueError(
                'SSH replacement in ice-shelf cavities requires explicit '
                'cavity_mode="preserve".'
            )
        if (
            not str(ds.attrs.get('git_version', '')).startswith(
                HYBRID_PROFILE_VERSION
            )
            or ds.attrs.get('config_land_ice_flux_mode') != 'pressure_only'
            or ds.attrs.get('config_land_ice_draft_mode') != 'data'
            or ds.attrs.get('config_use_time_varying_land_ice_forcing') != 'NO'
        ):
            raise ValueError(
                f'Cavity preservation is audited only for E3SM '
                f'{HYBRID_PROFILE_VERSION}, pressure_only fluxes, data draft '
                'and static land-ice forcing.'
            )
        for name in ('landIceDraft', 'landIcePressure'):
            if name not in ds:
                raise ValueError(f'Cavity preservation requires {name}.')
        if np.any(ds.landIceDraft.values > 0.0) or np.any(
            ds.landIcePressure.values < 0.0
        ):
            raise ValueError(
                'Expected nonpositive landIceDraft and nonnegative '
                'landIcePressure.'
            )
    return protected


def _validate_mpas_levels(
    minimum: np.ndarray, maximum: np.ndarray, nlevels: int
) -> None:
    if (
        np.any(~np.isfinite(maximum))
        or np.any(maximum != np.floor(maximum))
        or np.any((maximum < 0) | (maximum > nlevels))
        or np.any(~np.isfinite(minimum))
        or np.any(minimum != np.floor(minimum))
        or np.any((maximum > 0) & ((minimum < 1) | (minimum > maximum)))
    ):
        raise ValueError(
            'Expected MPAS one-based levels and dry-cell maxLevelCell=0.'
        )


def _validate_mpas_columns(
    bottom: np.ndarray,
    ssh: np.ndarray,
    thickness: np.ndarray,
    total: np.ndarray,
    cells: np.ndarray,
    wet: np.ndarray,
) -> None:
    if (
        np.any(~np.isfinite(bottom[cells]))
        or np.any(bottom[cells] <= 0.0)
        or np.any(~np.isfinite(ssh[cells]))
        or np.any(bottom[cells] + ssh[cells] <= 0.0)
        or np.any(~np.isfinite(thickness[wet]))
        or np.any(thickness[wet] <= 0.0)
    ):
        raise ValueError('Invalid wet-cell depth, SSH or layer thickness.')
    if not np.allclose(
        total[cells], (bottom + ssh)[cells], rtol=2e-6, atol=1e-6
    ):
        raise ValueError(
            'Input layerThickness does not close to bottomDepth + ssh.'
        )


def _extract_mpas_resting(
    ds: xr.Dataset,
    bottom: np.ndarray,
    ssh: np.ndarray,
    thickness: np.ndarray,
    maximum: np.ndarray,
    cells: np.ndarray,
    wet: np.ndarray,
    merge_inactive_resting: bool,
) -> tuple[np.ndarray, np.ndarray]:
    if 'restingThickness' in ds:
        resting = mpas_array(ds, 'restingThickness', ('nCells', 'nVertLevels'))
    else:
        stretch = np.ones_like(bottom)
        stretch[cells] = bottom[cells] / (bottom + ssh)[cells]
        resting = thickness * stretch[:, np.newaxis]

    repaired = np.zeros_like(cells)
    if merge_inactive_resting:
        if 'restingThickness' not in ds:
            raise ValueError(
                'Inactive resting-layer merging requires restingThickness in '
                'the template.'
            )
        if (
            np.any(~np.isfinite(resting))
            or np.any(resting < 0.0)
            or not np.allclose(
                resting.sum(axis=1)[cells], bottom[cells], rtol=2e-6, atol=1e-6
            )
        ):
            raise ValueError(
                'Inactive resting-layer merging requires nonnegative finite '
                'layers and full resting columns closing to bottomDepth.'
            )
        tail = np.where(wet, 0.0, resting).sum(axis=1)
        repaired = cells & (tail > 0.0)
        indices = np.flatnonzero(repaired)
        resting[indices, maximum[indices].astype(int) - 1] += tail[indices]

    resting = np.where(wet, resting, 0.0)
    if (
        np.any(~np.isfinite(resting[wet]))
        or np.any(resting[wet] <= 0.0)
        or not np.allclose(
            resting.sum(axis=1)[cells], bottom[cells], rtol=2e-6, atol=1e-6
        )
    ):
        raise ValueError('Invalid restingThickness or resting column depth.')
    return resting, repaired
