import hashlib
import os
import re
import shutil
import subprocess
import tempfile
from datetime import datetime
from typing import Any

import cftime
import netCDF4
import numpy as np
import xarray as xr

from polaris.ocean.cfsr.cycle import format_cfsr_cycle
from polaris.ocean.cfsr.interp import (
    apply_bounds,
    count_deep_extrapolated_points,
    horizontal_interpolate_levels,
    vertical_interpolate_and_extrapolate,
)
from polaris.ocean.cfsr.source import read_cfsr_ssh_grid, read_cfsr_ts
from polaris.ocean.cfsr.ssh import (
    HYBRID_PROFILE_VERSION,
    RHO_SW,
    assign_mpas_array,
    compute_steric_ssh,
    diagnose_omega_ssh,
    mpas_array,
    mpas_geometry,
    read_steric_reference,
    remove_ssh_mean,
    replace_mpas_ssh,
    solve_omega_column_state,
)

MPAS_VELOCITY_VARS = (
    'normalVelocity',
    'normalBarotropicVelocity',
    'normalBaroclinicVelocity',
    'normalVelocityTendOld',
    'normalTransportVelocity',
    'normalGMBolusVelocity',
    'surfaceVelocityZonal',
    'surfaceVelocityMeridional',
    'vertVelocityTop',
    'vertTransportVelocityTop',
    'barotropicThicknessFlux',
)

OMEGA_VELOCITY_VARS = (
    'NormalVelocity',
    'VerticalPseudoVelocity',
    'EddyVelocity',
)

HYBRID_RESTART_ONLY = (
    'CoriolisTermOld',
    'SFWFScalingFactor',
    'SSHfinal',
    'SSHinitial',
    'accumulatedFrazilIceMass',
    'accumulatedFrazilIceSalinity',
    'accumulatedLandIceFrazilMass',
    'accumulatedLandIceHeat',
    'accumulatedLandIceMass',
    'atmosphericPressure',
    'avgRemovedIceRunoff',
    'avgfwFlux',
    'avgprecFlux',
    'boundaryLayerDepth',
    'forcingGroupNames',
    'forcingGroupRestartTimes',
    'frazilSurfacePressure',
    'gotmDissTopOfCell',
    'gotmEpsbTopOfCell',
    'gotmKbTopOfCell',
    'gotmLengthTopOfCell',
    'gotmTKETopOfCell',
    'gotmVertDiffTopOfCell',
    'gotmVertViscTopOfCell',
    'indMLD',
    'nAccumulatedRemovedIceRunoff',
    'nAccumulatedfwFlux',
    'nValidTotalRemovedIceRunoffHistory',
    'nValidTotalfwFluxHistory',
    'pgf_sal',
    'runningMeanRemovedIceRunoff',
    'seaIcePressure',
    'totalAccumulatedfwFluxHistory',
    'totalAccumulatedprecFluxHistory',
    'totalRemovedIceRunoffHistory',
)

HYBRID_DERIVED_FIELDS = (
    'density',
    'SSHGradientZonal',
    'SSHGradientMeridional',
    'avgSSHGradientZonal',
    'avgSSHGradientMeridional',
    'nonLocalTemperatureSurfaceFlux',
    'nonLocalSalinitySurfaceFlux',
    'vertNonLocalFluxTemp',
)

OMEGA_STARTUP_KEEP = {
    'NormalVelocity',
    'PseudoThickness',
    'SurfacePressure',
    'Temperature',
    'Salinity',
    'ExtinctionCoeffRedCell',
    'ExtinctionCoeffBlueCell',
}

_E3SM_NAME_RE = re.compile(
    r'^(?P<prefix>(?:mpaso|omega|ocean)\..+)\.(?P<date>\d{6,8})\.nc$'
)


def resolve_versioned_output_path(
    input_path: str,
    year: int | None,
    month: int | None,
    output_path: str | None = None,
    creation_date: str | None = None,
    extra_inputs: tuple[str | None, ...] = (),
    overwrite: bool = False,
) -> str:
    """
    Resolve a versioned output path and reject overwriting any input file.
    """
    stamp = creation_date or datetime.now().strftime('%Y%m%d')
    cycle_tag = (
        f'cfsr{format_cfsr_cycle(year, month)}'
        if year is not None and month is not None
        else 'cfsr'
    )
    if output_path is None or not output_path.strip():
        output_path = _default_versioned_filename(input_path, cycle_tag, stamp)
    elif os.path.isdir(output_path):
        default_name = os.path.basename(
            _default_versioned_filename(input_path, cycle_tag, stamp)
        )
        output_path = os.path.join(output_path, default_name)

    real_out = os.path.realpath(os.path.abspath(output_path))
    for candidate in (input_path, *extra_inputs):
        if (
            candidate
            and os.path.realpath(os.path.abspath(candidate)) == real_out
        ):
            raise ValueError(
                f'Output path {output_path!r} resolves to input file '
                f'{candidate!r}; patching never overwrites an input file.'
            )
    if os.path.exists(output_path) and not overwrite:
        raise FileExistsError(
            f'Output file {output_path!r} already exists; choose a new path '
            'or pass overwrite=True.'
        )
    return output_path


def detect_ocean_model(
    ds_state: xr.Dataset,
    ds_mesh: xr.Dataset | None = None,
    ds_vert: xr.Dataset | None = None,
) -> str:
    """
    Detect whether ``ds_state`` belongs to ``'mpas-ocean'`` or ``'omega'``.
    """
    omega_markers = {
        'PseudoThickness',
        'RefPseudoThickness',
        'BottomGeomDepth',
        'LonCell',
        'Temperature',
    }
    mpas_markers = {
        'layerThickness',
        'restingThickness',
        'bottomDepth',
        'lonCell',
        'temperature',
    }
    for ds in (ds_state, ds_vert, ds_mesh):
        if ds is None:
            continue
        names = set(ds.variables) | set(ds.dims)
        if (names & omega_markers) or 'NCells' in names:
            return 'omega'
        if (names & mpas_markers) or 'nCells' in names:
            return 'mpas-ocean'
    raise ValueError(
        'Could not detect target ocean model; specify model="mpas-ocean" or '
        'model="omega".'
    )


def patch_initial_condition(
    input_file: str,
    output_file: str | None = None,
    cfsr_file: str | None = None,
    year: int | None = None,
    month: int | None = None,
    horiz_mesh_file: str | None = None,
    vert_coord_file: str | None = None,
    model: str = 'auto',
    ssh_mode: str = 'cfsr',
    eos_type: str = 'auto',
    steric_reference_file: str | None = None,
    steric_options: dict[str, Any] | None = None,
    zero_velocities: bool = False,
    velocity_vars: list[str] | None = None,
    velocities_only: bool = False,
    prepare_hybrid_ic: bool = False,
    ic_date: str | None = None,
    cavity_mode: str = 'reject',
    merge_inactive_resting_layers: bool = False,
    temp_var_src: str = 'avg_pt',
    salt_var_src: str = 's',
    ssh_var_src: str | None = None,
    time_index: int = 0,
    restart_time_index: int = 0,
    temp_min: float = -2.5,
    temp_max: float = 40.0,
    salt_min: float = 0.0,
    salt_max: float = 42.0,
    clip: bool = False,
    creation_date: str | None = None,
    overwrite: bool = False,
) -> dict[str, Any]:
    """
    Patch an existing MPAS-Ocean or Omega initial condition or restart with
    CFSR temperature, salinity, and optional SSH, writing a new file.
    """
    _validate_patch_options(
        cfsr_file=cfsr_file,
        ssh_mode=ssh_mode,
        steric_reference_file=steric_reference_file,
        velocities_only=velocities_only,
        prepare_hybrid_ic=prepare_hybrid_ic,
        ic_date=ic_date,
        cavity_mode=cavity_mode,
        merge_inactive_resting_layers=merge_inactive_resting_layers,
    )
    resolved_out = resolve_versioned_output_path(
        input_path=input_file,
        year=year,
        month=month,
        output_path=output_file,
        creation_date=creation_date,
        extra_inputs=(horiz_mesh_file, vert_coord_file),
        overwrite=overwrite,
    )

    ds_in = xr.open_dataset(input_file, decode_times=False)
    ds_mesh = (
        xr.open_dataset(horiz_mesh_file, decode_times=False)
        if horiz_mesh_file
        else None
    )
    ds_vert = (
        xr.open_dataset(vert_coord_file, decode_times=False)
        if vert_coord_file
        else None
    )
    try:
        ds_out = ds_in.copy(deep=False)
        resolved_model = (
            detect_ocean_model(ds_out, ds_mesh, ds_vert)
            if model == 'auto'
            else model
        )
        if resolved_model not in ('mpas-ocean', 'omega'):
            raise ValueError(f'Unsupported ocean model {resolved_model!r}.')

        sliced = _has_multi_time(ds_out)
        ds_out = _slice_restart_time(ds_out, restart_time_index)
        if prepare_hybrid_ic:
            zero_velocities = True
            if resolved_model == 'mpas-ocean':
                _check_mpas_hybrid_profile(ds_out, ic_date)

        modified_vars: set[str] = set()
        zeroed_vars: list[str] = []
        can_patch_in_place = not prepare_hybrid_ic and not sliced

        stats: dict[str, Any] = {
            'output_file': resolved_out,
            'model': resolved_model,
        }
        if not velocities_only:
            assert cfsr_file is not None
            source = read_cfsr_ts(
                path=cfsr_file,
                temp_var=temp_var_src,
                salt_var=salt_var_src,
                time_index=time_index,
            )
            if resolved_model == 'mpas-ocean':
                ts_stats, mod = _patch_mpas_dataset(
                    ds_out=ds_out,
                    ds_mesh=ds_mesh,
                    source=source,
                    cfsr_file=cfsr_file,
                    ssh_mode=ssh_mode,
                    eos_type=eos_type,
                    steric_reference_file=steric_reference_file,
                    steric_options=steric_options or {},
                    cavity_mode=cavity_mode,
                    merge_inactive_resting=merge_inactive_resting_layers,
                    ssh_var_src=ssh_var_src,
                    time_index=time_index,
                    temp_bounds=(temp_min, temp_max),
                    salt_bounds=(salt_min, salt_max),
                    clip=clip,
                )
            else:
                if cavity_mode != 'reject':
                    raise ValueError(
                        'Ice-shelf cavity preservation is only supported for '
                        'MPAS-Ocean.'
                    )
                ts_stats, mod = _patch_omega_dataset(
                    ds_out=ds_out,
                    ds_mesh=ds_mesh,
                    ds_vert=ds_vert,
                    source=source,
                    cfsr_file=cfsr_file,
                    ssh_mode=ssh_mode,
                    eos_type=eos_type,
                    steric_reference_file=steric_reference_file,
                    steric_options=steric_options or {},
                    ssh_var_src=ssh_var_src,
                    time_index=time_index,
                    temp_bounds=(temp_min, temp_max),
                    salt_bounds=(salt_min, salt_max),
                    clip=clip,
                )
            modified_vars.update(mod)
            stats.update(ts_stats)
            _record_provenance(
                ds_out=ds_out,
                cfsr_file=cfsr_file,
                year=year,
                month=month,
                ssh_mode=ssh_mode,
                source_meta=source[5],
                steric_reference_file=steric_reference_file,
            )

        if zero_velocities:
            if can_patch_in_place:
                zeroed_vars, _ = _find_velocity_fields(
                    ds_out, resolved_model, velocity_vars
                )
                stats['zeroed_velocities'] = zeroed_vars
            else:
                ds_out = ds_out.load()
                zeroed_vars, _ = zero_velocity_fields(
                    ds_out, resolved_model, velocity_vars
                )
                stats['zeroed_velocities'] = zeroed_vars

        if prepare_hybrid_ic:
            ds_out = _prepare_hybrid_state(
                ds_out.load(), resolved_model, ic_date
            )

        if can_patch_in_place:
            _write_copy_and_patch_netcdf(
                input_path=input_file,
                output_path=resolved_out,
                ds_out=ds_out,
                modified_vars=modified_vars,
                zeroed_vars=zeroed_vars,
            )
        else:
            _write_atomic_netcdf(ds_out.load(), resolved_out, input_file)
    finally:
        ds_in.close()
        if ds_mesh is not None:
            ds_mesh.close()
        if ds_vert is not None:
            ds_vert.close()

    return stats


def zero_velocity_fields(
    ds: xr.Dataset, model: str, override: list[str] | None = None
) -> tuple[list[str], list[str]]:
    """
    Set velocity variables present in ``ds`` to zero.
    """
    zeroed, missing = _find_velocity_fields(ds, model, override)
    for name in zeroed:
        ds[name] = ds[name].load()
        ds[name].values[...] = 0.0
    return zeroed, missing


def _find_velocity_fields(
    ds: xr.Dataset, model: str, override: list[str] | None = None
) -> tuple[list[str], list[str]]:
    if override:
        names = list(override)
    elif model == 'omega':
        names = list(OMEGA_VELOCITY_VARS)
    else:
        names = list(MPAS_VELOCITY_VARS)
    present = [name for name in names if name in ds]
    missing = [name for name in names if name not in ds]
    return present, missing


def _has_multi_time(ds: xr.Dataset) -> bool:
    return any(
        tdim in ds.dims and ds.sizes[tdim] > 1 for tdim in ('Time', 'time')
    )


def _default_versioned_filename(
    input_path: str, cycle_tag: str, stamp: str
) -> str:
    directory = os.path.dirname(os.path.abspath(input_path))
    basename = os.path.basename(input_path)
    match = _E3SM_NAME_RE.match(basename)
    if match is not None:
        prefix = match.group('prefix')
        return os.path.join(directory, f'{prefix}.{cycle_tag}.{stamp}.nc')
    stem, ext = os.path.splitext(basename)
    ext = ext or '.nc'
    return os.path.join(directory, f'{stem}.{cycle_tag}.{stamp}{ext}')


def _validate_patch_options(
    cfsr_file: str | None,
    ssh_mode: str,
    steric_reference_file: str | None,
    velocities_only: bool,
    prepare_hybrid_ic: bool,
    ic_date: str | None,
    cavity_mode: str,
    merge_inactive_resting_layers: bool,
) -> None:
    if ssh_mode not in ('cfsr', 'zero', 'preserve', 'steric'):
        raise ValueError(f'Invalid ssh_mode {ssh_mode!r}.')
    if not velocities_only and not cfsr_file:
        raise ValueError('cfsr_file is required unless velocities_only=True.')
    if ssh_mode == 'steric' and not steric_reference_file:
        raise ValueError('ssh_mode="steric" requires steric_reference_file.')
    if ssh_mode == 'cfsr' and steric_reference_file is not None:
        raise ValueError(
            'Direct CFSR SSH cannot be combined with a steric reference.'
        )
    if cavity_mode == 'preserve' and ssh_mode not in ('cfsr', 'zero'):
        raise ValueError(
            'Cavity preservation requires ssh_mode="cfsr" or "zero".'
        )
    if merge_inactive_resting_layers and ssh_mode == 'preserve':
        raise ValueError(
            'Inactive resting-layer merging requires SSH replacement.'
        )
    if velocities_only and (ssh_mode != 'preserve' or prepare_hybrid_ic):
        raise ValueError(
            'velocities_only cannot replace SSH or prepare hybrid ICs.'
        )
    if prepare_hybrid_ic and ssh_mode == 'preserve':
        raise ValueError(
            'Hybrid ICs require explicit ssh_mode="zero", "steric", or "cfsr".'
        )
    if (
        prepare_hybrid_ic
        and ic_date is not None
        and not re.fullmatch(r'\d{4}-\d{2}-\d{2}_\d{2}:\d{2}:\d{2}', ic_date)
    ):
        raise ValueError('ic_date must have format YYYY-MM-DD_HH:MM:SS.')


def _slice_restart_time(ds: xr.Dataset, restart_time_index: int) -> xr.Dataset:
    if restart_time_index < 0:
        raise ValueError('restart_time_index must be nonnegative.')
    for tdim in ('Time', 'time'):
        if tdim in ds.dims and ds.sizes[tdim] > 1:
            if restart_time_index >= ds.sizes[tdim]:
                raise ValueError('restart_time_index is out of range.')
            return ds.isel(
                {tdim: slice(restart_time_index, restart_time_index + 1)}
            )
    return ds


def _resolve_eos_type(ds: xr.Dataset, model: str, eos_type: str) -> str:
    if eos_type != 'auto':
        return eos_type
    if model == 'omega':
        return 'teos-10'
    raw = str(ds.attrs.get('config_eos_type', 'teos-10')).strip().lower()
    if raw == 'jm':
        return 'jm'
    if raw in ('linear',):
        return 'linear'
    return 'teos-10'


def _mpas_coords(
    ds_out: xr.Dataset, ds_mesh: xr.Dataset | None
) -> tuple[np.ndarray, np.ndarray, np.ndarray | None]:
    mesh_src = (
        ds_out if 'lonCell' in ds_out and 'latCell' in ds_out else ds_mesh
    )
    if (
        mesh_src is None
        or 'lonCell' not in mesh_src
        or 'latCell' not in mesh_src
    ):
        raise ValueError(
            'MPAS horizontal coordinates (lonCell/latCell) not found; supply '
            'horiz_mesh_file for split Polaris files.'
        )
    lon = np.rad2deg(mesh_src['lonCell'].values.astype(float))
    lat = np.rad2deg(mesh_src['latCell'].values.astype(float))
    area = None
    if 'areaCell' in ds_out:
        area = mpas_array(ds_out, 'areaCell', ('nCells',))
    elif ds_mesh is not None and 'areaCell' in ds_mesh:
        area = mpas_array(ds_mesh, 'areaCell', ('nCells',))
    return lon, lat, area


def _patch_mpas_dataset(
    ds_out: xr.Dataset,
    ds_mesh: xr.Dataset | None,
    source: tuple[Any, ...],
    cfsr_file: str,
    ssh_mode: str,
    eos_type: str,
    steric_reference_file: str | None,
    steric_options: dict[str, Any],
    cavity_mode: str,
    merge_inactive_resting: bool,
    ssh_var_src: str | None,
    time_index: int,
    temp_bounds: tuple[float, float],
    salt_bounds: tuple[float, float],
    clip: bool,
) -> tuple[dict[str, Any], set[str]]:
    modified: set[str] = {'temperature', 'salinity'}
    if 'temperatureSurfaceValue' in ds_out:
        modified.add('temperatureSurfaceValue')
    z_src, lat_src, lon_src, temp_src, salt_src, src_meta = source
    lon_cell, lat_cell, area_cell = _mpas_coords(ds_out, ds_mesh)
    resolved_eos = _resolve_eos_type(ds_out, 'mpas-ocean', eos_type)

    temp_h = horizontal_interpolate_levels(
        z_src, lat_src, lon_src, temp_src, lat_cell, lon_cell
    )
    salt_h = horizontal_interpolate_levels(
        z_src, lat_src, lon_src, salt_src, lat_cell, lon_cell
    )

    if ssh_mode == 'preserve':
        z_tgt = _mpas_preserved_depths(ds_out)
        max_lev = _mpas_zero_based_max_level(ds_out)
        min_lev = _mpas_zero_based_min_level(ds_out, max_lev)
        geometry = None
    else:
        geometry = mpas_geometry(
            ds_out,
            cavity_mode=cavity_mode,
            merge_inactive_resting=merge_inactive_resting,
        )
        max_lev = geometry['maximum']
        min_lev = geometry['minimum']
        new_ssh = _compute_target_ssh(
            ds_out=ds_out,
            area_cell=area_cell,
            cells=geometry['cells'],
            wet=geometry['wet'],
            resting_thickness=geometry['resting'],
            min_lev=min_lev,
            max_lev=max_lev,
            protected=geometry['protected'],
            preserved_ssh=geometry['ssh'],
            cfsr_file=cfsr_file,
            z_src=z_src,
            temp_h=temp_h,
            salt_h=salt_h,
            lon_cell=lon_cell,
            lat_cell=lat_cell,
            ssh_mode=ssh_mode,
            eos_type=resolved_eos,
            steric_reference_file=steric_reference_file,
            steric_options=steric_options,
            ssh_var_src=ssh_var_src,
            time_index=time_index,
            src_meta=src_meta,
            temp_bounds=temp_bounds,
            salt_bounds=salt_bounds,
            clip=clip,
        )
        z_tgt = replace_mpas_ssh(ds_out, geometry, new_ssh)
        modified.update({'ssh', 'layerThickness', 'restingThickness'})
        if 'zMid' in ds_out:
            modified.add('zMid')
        _record_mpas_geometry_attrs(ds_out, geometry, cavity_mode)

    temp_new, temp_mask = vertical_interpolate_and_extrapolate(
        z_src, temp_h, z_tgt, max_lev, min_lev
    )
    salt_new, salt_mask = vertical_interpolate_and_extrapolate(
        z_src, salt_h, z_tgt, max_lev, min_lev
    )
    temp_new, temp_stats = apply_bounds(
        temp_new,
        temp_mask,
        temp_bounds[0],
        temp_bounds[1],
        'Temperature',
        clip,
    )
    salt_new, salt_stats = apply_bounds(
        salt_new, salt_mask, salt_bounds[0], salt_bounds[1], 'Salinity', clip
    )
    if geometry is not None and (
        not np.array_equal(temp_mask, geometry['wet'])
        or not np.array_equal(salt_mask, geometry['wet'])
    ):
        raise ValueError(
            'SSH preparation requires complete wet-cell T/S coverage.'
        )

    if resolved_eos in ('teos-10', 'teos10') and _mpas_uses_teos10_tracers(
        ds_out
    ):
        # MPAS-Ocean itself always stores potential temperature and practical
        # salinity even when config_eos_type == 'teos-10'.
        pass
    _update_mpas_field(ds_out, 'temperature', temp_new, temp_mask)
    _update_mpas_field(ds_out, 'salinity', salt_new, salt_mask)

    temp_stats['deep'] = count_deep_extrapolated_points(
        z_tgt, max_lev, float(z_src[-1]), temp_mask, min_lev
    )
    salt_stats['deep'] = count_deep_extrapolated_points(
        z_tgt, max_lev, float(z_src[-1]), salt_mask, min_lev
    )
    return {'temperature': temp_stats, 'salinity': salt_stats}, modified


def _mpas_uses_teos10_tracers(ds: xr.Dataset) -> bool:
    return False


def _omega_inputs(
    ds_out: xr.Dataset,
    ds_mesh: xr.Dataset | None,
    ds_vert: xr.Dataset | None,
) -> dict[str, np.ndarray]:
    mesh_src = (
        ds_out if 'LonCell' in ds_out and 'LatCell' in ds_out else ds_mesh
    )
    if (
        mesh_src is None
        or 'LonCell' not in mesh_src
        or 'LatCell' not in mesh_src
    ):
        raise ValueError(
            'Omega horizontal coordinates (LonCell/LatCell) not found; '
            'supply horiz_mesh_file for split Polaris files.'
        )
    vert_src = (
        ds_out
        if 'BottomGeomDepth' in ds_out and 'RefPseudoThickness' in ds_out
        else ds_vert
    )
    if vert_src is None:
        raise ValueError(
            'Omega vertical coordinate (BottomGeomDepth/RefPseudoThickness) '
            'not found; supply vert_coord_file for split Polaris files.'
        )
    cell_dim = 'NCells' if 'NCells' in mesh_src.dims else 'nCells'
    vert_cell_dim = 'NCells' if 'NCells' in vert_src.dims else 'nCells'
    vert_lev_dim = (
        'NVertLayers' if 'NVertLayers' in vert_src.dims else 'nVertLevels'
    )

    lon = np.rad2deg(
        mpas_array(mesh_src, 'LonCell', (cell_dim,))
        if 'LonCell' in mesh_src
        else mpas_array(mesh_src, 'lonCell', (cell_dim,))
    )
    lat = np.rad2deg(
        mpas_array(mesh_src, 'LatCell', (cell_dim,))
        if 'LatCell' in mesh_src
        else mpas_array(mesh_src, 'latCell', (cell_dim,))
    )
    area_name = 'AreaCell' if 'AreaCell' in mesh_src else 'areaCell'
    area = mpas_array(mesh_src, area_name, (cell_dim,))

    bottom = mpas_array(
        vert_src,
        'BottomGeomDepth' if 'BottomGeomDepth' in vert_src else 'bottomDepth',
        (vert_cell_dim,),
    )
    ref_pseudo = mpas_array(
        vert_src, 'RefPseudoThickness', (vert_cell_dim, vert_lev_dim)
    )
    max_raw = mpas_array(
        vert_src,
        'MaxLayerCell' if 'MaxLayerCell' in vert_src else 'maxLevelCell',
        (vert_cell_dim,),
    )
    min_raw = (
        mpas_array(vert_src, 'MinLayerCell', (vert_cell_dim,))
        if 'MinLayerCell' in vert_src
        else np.ones_like(max_raw)
    )
    if 'VertCoordMovementWeights' in vert_src and not np.allclose(
        vert_src['VertCoordMovementWeights'].values, 1.0
    ):
        raise ValueError(
            'Omega CFSR patching requires uniform VertCoordMovementWeights=1.'
        )
    cells = max_raw > 0
    min_lev = np.where(cells, min_raw.astype(int) - 1, 0)
    max_lev = np.where(cells, max_raw.astype(int) - 1, -1)
    return {
        'lon': lon,
        'lat': lat,
        'area': area,
        'bottom': bottom,
        'ref_pseudo': ref_pseudo,
        'min_lev': min_lev,
        'max_lev': max_lev,
    }


def _patch_omega_dataset(
    ds_out: xr.Dataset,
    ds_mesh: xr.Dataset | None,
    ds_vert: xr.Dataset | None,
    source: tuple[Any, ...],
    cfsr_file: str,
    ssh_mode: str,
    eos_type: str,
    steric_reference_file: str | None,
    steric_options: dict[str, Any],
    ssh_var_src: str | None,
    time_index: int,
    temp_bounds: tuple[float, float],
    salt_bounds: tuple[float, float],
    clip: bool,
) -> tuple[dict[str, Any], set[str]]:
    modified: set[str] = {'PseudoThickness', 'Temperature', 'Salinity'}
    z_src, lat_src, lon_src, temp_src, salt_src, src_meta = source
    geom = _omega_inputs(ds_out, ds_mesh, ds_vert)
    resolved_eos = _resolve_eos_type(ds_out, 'omega', eos_type)
    steric_eos = 'teos-10' if resolved_eos == 'linear' else resolved_eos

    state_cell_dim = 'NCells' if 'NCells' in ds_out.dims else 'nCells'
    state_lev_dim = (
        'NVertLayers' if 'NVertLayers' in ds_out.dims else 'nVertLevels'
    )
    n_cells, n_vert = geom['ref_pseudo'].shape
    surf_p = (
        mpas_array(ds_out, 'SurfacePressure', (state_cell_dim,))
        if 'SurfacePressure' in ds_out
        else np.zeros(n_cells, dtype=float)
    )

    temp_h = horizontal_interpolate_levels(
        z_src, lat_src, lon_src, temp_src, geom['lat'], geom['lon']
    )
    salt_h = horizontal_interpolate_levels(
        z_src, lat_src, lon_src, salt_src, geom['lat'], geom['lon']
    )

    levels = np.arange(n_vert)[np.newaxis, :]
    wet = (
        (geom['max_lev'][:, np.newaxis] >= 0)
        & (levels >= geom['min_lev'][:, np.newaxis])
        & (levels <= geom['max_lev'][:, np.newaxis])
    )
    cells = geom['max_lev'] >= 0

    if ssh_mode == 'preserve':
        old_pseudo = mpas_array(
            ds_out, 'PseudoThickness', (state_cell_dim, state_lev_dim)
        )
        old_temp = mpas_array(
            ds_out, 'Temperature', (state_cell_dim, state_lev_dim)
        )
        old_salt = mpas_array(
            ds_out, 'Salinity', (state_cell_dim, state_lev_dim)
        )
        target_ssh = diagnose_omega_ssh(
            bottom_depth=geom['bottom'],
            pseudo_thickness=old_pseudo,
            min_level_cell=geom['min_lev'],
            max_level_cell=geom['max_lev'],
            surface_pressure=surf_p,
            temperature=old_temp,
            salinity=old_salt,
            eos_type='linear' if resolved_eos == 'linear' else 'teos-10',
        )
        del old_pseudo, old_temp, old_salt
    elif ssh_mode == 'steric':
        resting_state = solve_omega_column_state(
            bottom_depth=geom['bottom'],
            ref_pseudo_thickness=geom['ref_pseudo'],
            min_level_cell=geom['min_lev'],
            max_level_cell=geom['max_lev'],
            surface_pressure=np.zeros(n_cells, dtype=float),
            target_ssh=np.zeros(n_cells, dtype=float),
            src_depth=z_src,
            temp_horiz=temp_h,
            salt_horiz=salt_h,
            lon_cell=geom['lon'],
            lat_cell=geom['lat'],
            source_convention='mpas-ocean',
            eos_type='linear' if resolved_eos == 'linear' else 'teos-10',
            temp_bounds=temp_bounds,
            salt_bounds=salt_bounds,
            clip=clip,
        )
        resting_geom = np.where(
            wet,
            RHO_SW
            * resting_state['spec_vol']
            * resting_state['pseudo_thickness'],
            0.0,
        )
        del resting_state
        target_ssh = _compute_target_ssh(
            ds_out=ds_out,
            area_cell=geom['area'],
            cells=cells,
            wet=wet,
            resting_thickness=resting_geom,
            min_lev=geom['min_lev'],
            max_lev=geom['max_lev'],
            protected=None,
            preserved_ssh=None,
            cfsr_file=cfsr_file,
            z_src=z_src,
            temp_h=temp_h,
            salt_h=salt_h,
            lon_cell=geom['lon'],
            lat_cell=geom['lat'],
            ssh_mode=ssh_mode,
            eos_type=steric_eos,
            steric_reference_file=steric_reference_file,
            steric_options=steric_options,
            ssh_var_src=ssh_var_src,
            time_index=time_index,
            src_meta=src_meta,
            temp_bounds=temp_bounds,
            salt_bounds=salt_bounds,
            clip=clip,
        )
        del resting_geom
    else:
        target_ssh = _compute_target_ssh(
            ds_out=ds_out,
            area_cell=geom['area'],
            cells=cells,
            wet=wet,
            resting_thickness=geom['ref_pseudo'],
            min_lev=geom['min_lev'],
            max_lev=geom['max_lev'],
            protected=None,
            preserved_ssh=None,
            cfsr_file=cfsr_file,
            z_src=z_src,
            temp_h=temp_h,
            salt_h=salt_h,
            lon_cell=geom['lon'],
            lat_cell=geom['lat'],
            ssh_mode=ssh_mode,
            eos_type=steric_eos,
            steric_reference_file=steric_reference_file,
            steric_options=steric_options,
            ssh_var_src=ssh_var_src,
            time_index=time_index,
            src_meta=src_meta,
            temp_bounds=temp_bounds,
            salt_bounds=salt_bounds,
            clip=clip,
        )

    solved = solve_omega_column_state(
        bottom_depth=geom['bottom'],
        ref_pseudo_thickness=geom['ref_pseudo'],
        min_level_cell=geom['min_lev'],
        max_level_cell=geom['max_lev'],
        surface_pressure=surf_p,
        target_ssh=target_ssh,
        src_depth=z_src,
        temp_horiz=temp_h,
        salt_horiz=salt_h,
        lon_cell=geom['lon'],
        lat_cell=geom['lat'],
        source_convention='mpas-ocean',
        eos_type='linear' if resolved_eos == 'linear' else 'teos-10',
        temp_bounds=temp_bounds,
        salt_bounds=salt_bounds,
        clip=clip,
    )
    del temp_h, salt_h
    del geom['ref_pseudo']

    pseudo = solved.pop('pseudo_thickness')
    spec_vol = solved.pop('spec_vol')
    if 'GeomLayerThickness' in ds_out:
        geom_h = np.where(wet, RHO_SW * spec_vol * pseudo, 0.0)
        assign_mpas_array(
            ds_out,
            'GeomLayerThickness',
            geom_h,
            (state_cell_dim, state_lev_dim),
        )
        del geom_h
        modified.add('GeomLayerThickness')
    assign_mpas_array(
        ds_out,
        'PseudoThickness',
        pseudo,
        (state_cell_dim, state_lev_dim),
    )
    del pseudo

    if 'Density' in ds_out:
        density = np.where(wet, 1.0 / spec_vol, np.nan)
        _update_omega_tracer(
            ds_out, 'Density', density, wet, state_cell_dim, state_lev_dim
        )
        del density
        modified.add('Density')
    del spec_vol

    z_mid = solved.pop('z_mid')
    deep_count = _count_omega_deep_points(
        z_mid, geom['max_lev'], float(z_src[-1]), wet, geom['min_lev']
    )
    if 'GeomZMid' in ds_out:
        _update_omega_tracer(
            ds_out,
            'GeomZMid',
            z_mid,
            wet,
            state_cell_dim,
            state_lev_dim,
        )
        modified.add('GeomZMid')
    del z_mid

    temp = solved.pop('temperature')
    _update_omega_tracer(
        ds_out,
        'Temperature',
        temp,
        wet,
        state_cell_dim,
        state_lev_dim,
    )
    del temp

    salt = solved.pop('salinity')
    _update_omega_tracer(
        ds_out,
        'Salinity',
        salt,
        wet,
        state_cell_dim,
        state_lev_dim,
    )
    del salt

    if 'SshCell' in ds_out:
        assign_mpas_array(ds_out, 'SshCell', target_ssh, (state_cell_dim,))
        modified.add('SshCell')

    t_stats = dict(solved['temp_stats'])
    s_stats = dict(solved['salt_stats'])
    t_stats['deep'] = deep_count
    s_stats['deep'] = deep_count
    return {'temperature': t_stats, 'salinity': s_stats}, modified


def _compute_target_ssh(
    ds_out: xr.Dataset,
    area_cell: np.ndarray | None,
    cells: np.ndarray,
    wet: np.ndarray,
    resting_thickness: np.ndarray,
    min_lev: np.ndarray,
    max_lev: np.ndarray,
    protected: np.ndarray | None,
    preserved_ssh: np.ndarray | None,
    cfsr_file: str,
    z_src: np.ndarray,
    temp_h: np.ndarray,
    salt_h: np.ndarray,
    lon_cell: np.ndarray,
    lat_cell: np.ndarray,
    ssh_mode: str,
    eos_type: str,
    steric_reference_file: str | None,
    steric_options: dict[str, Any],
    ssh_var_src: str | None,
    time_index: int,
    src_meta: dict[str, str],
    temp_bounds: tuple[float, float],
    salt_bounds: tuple[float, float],
    clip: bool,
) -> np.ndarray:
    if ssh_mode == 'zero':
        return np.zeros(cells.size, dtype=float)
    if area_cell is None:
        raise ValueError(
            f'ssh_mode={ssh_mode!r} requires areaCell (supply horiz_mesh_file '
            'for split Polaris files).'
        )
    if ssh_mode == 'cfsr':
        s_lat, s_lon, s_ssh, ssh_meta = read_cfsr_ssh_grid(
            path=cfsr_file,
            ssh_var=ssh_var_src,
            time_index=time_index,
            source_time_metadata=src_meta,
        )
        interp_ssh = horizontal_interpolate_levels(
            np.array([0.0]),
            s_lat,
            s_lon,
            s_ssh[np.newaxis, :, :],
            lat_cell,
            lon_cell,
        )[0]
        new_ssh, mean = remove_ssh_mean(
            area=area_cell,
            cells=cells,
            height=interp_ssh,
            protected=protected,
            preserved_ssh=preserved_ssh,
        )
        ds_out.attrs.update(ssh_meta)
        ds_out.attrs['cfsr_ssh_mean_removed_m'] = mean
        return new_ssh

    assert steric_reference_file is not None
    ref_depth, ref_temp_h, ref_salt_h, ref_conv = read_steric_reference(
        path=steric_reference_file,
        lat_cell=lat_cell,
        lon_cell=lon_cell,
        **steric_options,
    )
    resting_depth = (
        np.cumsum(resting_thickness, axis=1) - 0.5 * resting_thickness
    )
    profiles: list[np.ndarray] = []
    for depths, values, bounds, label in (
        (z_src, temp_h, temp_bounds, 'source temperature'),
        (z_src, salt_h, salt_bounds, 'source salinity'),
        (ref_depth, ref_temp_h, temp_bounds, 'reference temperature'),
        (ref_depth, ref_salt_h, salt_bounds, 'reference salinity'),
    ):
        prof, mask = vertical_interpolate_and_extrapolate(
            depths, values, resting_depth, max_lev, min_lev
        )
        if not np.array_equal(mask, wet):
            raise ValueError(f'Incomplete wet-cell {label} coverage.')
        prof, _ = apply_bounds(prof, mask, bounds[0], bounds[1], label, clip)
        profiles.append(prof)

    ref_bot = (
        mpas_array(ds_out, 'refBottomDepth', ('nVertLevels',))
        if 'refBottomDepth' in ds_out
        else None
    )
    height, mean, eos_desc = compute_steric_ssh(
        area=area_cell,
        cells=cells,
        wet=wet,
        resting_thickness=resting_thickness,
        temp=profiles[0],
        salt=profiles[1],
        ref_temp=profiles[2],
        ref_salt=profiles[3],
        eos_type=eos_type,
        source_convention='mpas-ocean',
        ref_convention=ref_conv,
        lon_cell=lon_cell,
        lat_cell=lat_cell,
        ref_bottom_depth=ref_bot,
    )
    ds_out.attrs['cfsr_steric_mean_removed_m'] = mean
    ds_out.attrs['cfsr_steric_eos'] = eos_desc
    return height


def _mpas_preserved_depths(ds: xr.Dataset) -> np.ndarray:
    if 'zMid' in ds:
        return -mpas_array(ds, 'zMid', ('nCells', 'nVertLevels'))
    if 'refZMid' in ds and ds['refZMid'].ndim == 1:
        return np.abs(ds['refZMid'].values.astype(float))
    if 'refBottomDepth' in ds:
        bottom = ds['refBottomDepth'].values.astype(float)
        top = np.concatenate(([0.0], bottom[:-1]))
        return 0.5 * (top + bottom)
    if 'layerThickness' in ds:
        h = mpas_array(ds, 'layerThickness', ('nCells', 'nVertLevels'))
        return np.cumsum(h, axis=1) - 0.5 * h
    raise ValueError('Could not infer MPAS target depth levels.')


def _mpas_zero_based_max_level(ds: xr.Dataset) -> np.ndarray:
    if 'maxLevelCell' not in ds:
        raise ValueError('MPAS maxLevelCell variable not found.')
    ml = mpas_array(ds, 'maxLevelCell', ('nCells',)).astype(int)
    return ml - 1


def _mpas_zero_based_min_level(
    ds: xr.Dataset, max_lev: np.ndarray
) -> np.ndarray:
    if 'minLevelCell' not in ds:
        return np.zeros_like(max_lev)
    raw = mpas_array(ds, 'minLevelCell', ('nCells',)).astype(int)
    return np.where(max_lev >= 0, raw - 1, 0)


def _update_mpas_field(
    ds: xr.Dataset,
    var_name: str,
    new_values: np.ndarray,
    write_mask: np.ndarray,
) -> None:
    if var_name not in ds:
        raise ValueError(f'MPAS variable {var_name!r} not found in file.')
    ds[var_name] = ds[var_name].load()
    field = ds[var_name]
    expected = {'nCells', 'nVertLevels'}
    if set(field.dims) not in (expected, expected | {'Time'}):
        raise ValueError(
            f'{var_name!r} must have nCells, nVertLevels and optional Time '
            'dimensions.'
        )
    selected = field.isel(Time=0) if 'Time' in field.dims else field
    values = selected.transpose('nCells', 'nVertLevels').values.copy()
    values[write_mask] = new_values[write_mask]
    replacement = xr.DataArray(values, dims=('nCells', 'nVertLevels'))
    index = tuple(0 if dim == 'Time' else slice(None) for dim in field.dims)
    field.values[index] = replacement.transpose(*selected.dims).values
    if var_name == 'temperature' and 'temperatureSurfaceValue' in ds:
        ds['temperatureSurfaceValue'] = ds['temperatureSurfaceValue'].load()
        surface = ds['temperatureSurfaceValue']
        if set(surface.dims) not in ({'nCells'}, {'Time', 'nCells'}):
            raise ValueError(
                'temperatureSurfaceValue must have nCells and optional Time '
                'dimensions.'
            )
        s_idx = tuple(
            0 if dim == 'Time' else slice(None) for dim in surface.dims
        )
        surface.values[s_idx] = values[:, 0]


def _count_omega_deep_points(
    z_mid: np.ndarray,
    max_lev: np.ndarray,
    max_source_depth: float,
    wet: np.ndarray,
    min_lev: np.ndarray,
    chunk: int = 100000,
) -> int:
    total = 0
    n_cells = z_mid.shape[0]
    for start in range(0, n_cells, chunk):
        stop = min(start + chunk, n_cells)
        sl = slice(start, stop)
        phys_depth = np.maximum(-z_mid[sl], 0.0)
        total += count_deep_extrapolated_points(
            phys_depth, max_lev[sl], max_source_depth, wet[sl], min_lev[sl]
        )
    return total


def _update_omega_tracer(
    ds: xr.Dataset,
    var_name: str,
    new_values: np.ndarray,
    write_mask: np.ndarray,
    cell_dim: str,
    lev_dim: str,
) -> None:
    if var_name not in ds:
        raise ValueError(f'Omega variable {var_name!r} not found in file.')
    field = ds[var_name]
    has_fill = (
        '_FillValue' in field.encoding
        and field.encoding['_FillValue'] is not None
    )
    if has_fill:
        masked = np.where(write_mask, new_values, np.nan)
        assign_mpas_array(ds, var_name, masked, (cell_dim, lev_dim))
        return

    ds[var_name] = field.load()
    field = ds[var_name]
    tdim = (
        'time'
        if 'time' in field.dims
        else ('Time' if 'Time' in field.dims else None)
    )
    if field.dims == (cell_dim, lev_dim):
        field.values[write_mask] = new_values[write_mask]
        return
    if tdim is not None and field.dims == (tdim, cell_dim, lev_dim):
        field.values[0][write_mask] = new_values[write_mask]
        return
    selected = field.isel({tdim: 0}) if tdim is not None else field
    values = selected.transpose(cell_dim, lev_dim).values.copy()
    values[write_mask] = new_values[write_mask]
    replacement = xr.DataArray(values, dims=(cell_dim, lev_dim))
    index = tuple(
        0 if dim in ('time', 'Time') else slice(None) for dim in field.dims
    )
    field.values[index] = replacement.transpose(*selected.dims).values


def _record_mpas_geometry_attrs(
    ds_out: xr.Dataset, geometry: dict[str, Any], cavity_mode: str
) -> None:
    if geometry['repaired_resting'].any():
        repaired = np.flatnonzero(geometry['repaired_resting'])
        ds_out.attrs['cfsr_merged_resting_cell_indices_zero_based'] = ','.join(
            str(idx) for idx in repaired
        )
    if cavity_mode == 'preserve':
        ds_out.attrs['cfsr_cavity_mode'] = 'preserve'
        ds_out.attrs['cfsr_cavity_preserved_cells'] = int(
            np.count_nonzero(geometry['protected'])
        )
        ds_out.attrs['cfsr_ssh_mean_domain'] = 'open-ocean wet cells'


def _check_mpas_hybrid_profile(ds: xr.Dataset, ic_date: str | None) -> None:
    if not ic_date:
        raise ValueError(
            'MPAS-Ocean hybrid preparation requires ic_date '
            '(YYYY-MM-DD_HH:MM:SS).'
        )
    version = str(ds.attrs.get('git_version', ''))
    if version and not version.startswith(HYBRID_PROFILE_VERSION):
        raise ValueError(
            f'MPAS hybrid cleanup has only been audited for E3SM '
            f'{HYBRID_PROFILE_VERSION}; found {version!r}.'
        )
    if any(name in ds for name in ('highFreqThickness', 'lowFreqDivergence')):
        raise ValueError(
            'Thickness-filter IC fields are not supported by hybrid cleanup.'
        )
    if 'normalVelocity' not in ds:
        raise ValueError('MPAS hybrid preparation requires normalVelocity.')
    parts = [int(value) for value in re.split('[-_:]', ic_date)]
    calendar = str(ds.attrs.get('config_calendar_type', 'gregorian'))
    if calendar == 'gregorian_noleap':
        calendar = 'noleap'
    cftime.datetime(*parts, calendar=calendar)


def _prepare_hybrid_state(
    ds: xr.Dataset, model: str, ic_date: str | None
) -> xr.Dataset:
    if model == 'mpas-ocean':
        assert ic_date is not None
        zeroed, _ = zero_velocity_fields(ds, 'mpas-ocean')
        if 'CoriolisTermOld' in ds:
            ds['CoriolisTermOld'].values[...] = 0.0
        removed = [
            name
            for name in HYBRID_RESTART_ONLY + HYBRID_DERIVED_FIELDS
            if name in ds
        ]
        ds = ds.drop_vars(removed)
        for clock_name in ('xtime', 'simulationStartTime'):
            _set_mpas_clock(ds, clock_name, ic_date)
        ds.attrs['cfsr_hybrid_removed_fields'] = ','.join(removed)
        ds.attrs['cfsr_hybrid_zeroed_fields'] = ','.join(zeroed)
        ds.attrs['cfsr_hybrid_initialization_date'] = ic_date
        ds.attrs['cfsr_hybrid_required_start_mode'] = (
            'fresh input stream; config_do_restart=false; not branch/continue'
        )
        return ds

    zeroed, _ = zero_velocity_fields(ds, 'omega')
    ds = ds.drop_vars('time', errors='ignore')
    drop_omega = [
        str(var)
        for var in ds.data_vars
        if str(var) not in OMEGA_STARTUP_KEEP
        and not _is_omega_mesh_or_vert_var(str(var))
    ]
    if drop_omega:
        ds = ds.drop_vars(drop_omega)
    for attr in list(ds.attrs):
        if attr.startswith('config_') or attr == 'SimulationTime':
            ds.attrs.pop(attr)
    ds.attrs['cfsr_hybrid_removed_fields'] = ','.join(drop_omega)
    ds.attrs['cfsr_hybrid_zeroed_fields'] = ','.join(zeroed)
    if ic_date:
        ds.attrs['cfsr_hybrid_initialization_date'] = ic_date
    return ds


def _is_omega_mesh_or_vert_var(name: str) -> bool:
    mesh_or_vert = {
        'indexToCellID',
        'indexToEdgeID',
        'indexToVertexID',
        'CellsOnCell',
        'NEdgesOnCell',
        'EdgesOnCell',
        'VerticesOnCell',
        'CellsOnEdge',
        'EdgesOnEdge',
        'NEdgesOnEdge',
        'VerticesOnEdge',
        'CellsOnVertex',
        'EdgesOnVertex',
        'XCell',
        'YCell',
        'ZCell',
        'LatCell',
        'LonCell',
        'XEdge',
        'YEdge',
        'ZEdge',
        'LatEdge',
        'LonEdge',
        'XVertex',
        'YVertex',
        'ZVertex',
        'LatVertex',
        'LonVertex',
        'AreaCell',
        'MeshDensity',
        'AreaTriangle',
        'DvEdge',
        'DcEdge',
        'AngleEdge',
        'KiteAreasOnVertex',
        'WeightsOnEdge',
        'FCell',
        'FEdge',
        'FVertex',
        'ReconStencilCell',
        'NEdgesReconOnCell',
        'ReconWeightsCell',
        'MinLayerCell',
        'MaxLayerCell',
        'BottomGeomDepth',
        'VertCoordMovementWeights',
        'RefPseudoThickness',
    }
    return name in mesh_or_vert


def _set_mpas_clock(ds: xr.Dataset, name: str, date: str) -> None:
    if name not in ds:
        dims = ('Time',) if name == 'xtime' else ()
        values = (
            np.array([date], dtype='S64')
            if dims
            else np.array(date, dtype='S64')
        )
        ds[name] = xr.DataArray(values, dims=dims)
        ds[name].encoding['char_dim_name'] = 'StrLen'
        return
    field = ds[name]
    if field.dtype.kind not in ('S', 'U'):
        raise ValueError(f'Unexpected clock representation for {name}.')
    if 'StrLen' in field.dims:
        if field.sizes['StrLen'] < len(date):
            raise ValueError(f'{name} string length is too short.')
        letters = np.full(field.sizes['StrLen'], b' ', dtype='S1')
        letters[: len(date)] = np.frombuffer(date.encode('ascii'), dtype='S1')
        field.values[...] = letters
    else:
        field.values[...] = date.encode('ascii')


def _record_provenance(
    ds_out: xr.Dataset,
    cfsr_file: str,
    year: int | None,
    month: int | None,
    ssh_mode: str,
    source_meta: dict[str, str],
    steric_reference_file: str | None,
) -> None:
    ds_out.attrs['cfsr_ssh_mode'] = ssh_mode
    ds_out.attrs['cfsr_source_file'] = os.path.basename(
        os.path.realpath(cfsr_file)
    )
    ds_out.attrs['cfsr_source_sha256'] = _file_checksum(cfsr_file)
    ds_out.attrs.update(source_meta)
    if year is not None and month is not None:
        ds_out.attrs['cfsr_source_cycle'] = (
            f'{year:04d}-{month:02d}-01T00:00:00'
        )
    if ssh_mode == 'steric' and steric_reference_file is not None:
        ds_out.attrs['cfsr_steric_reference_file'] = os.path.basename(
            steric_reference_file
        )
        ds_out.attrs['cfsr_steric_reference_sha256'] = _file_checksum(
            steric_reference_file
        )


def _file_checksum(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, 'rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


_NCKS_FMT_FLAGS = {
    'NETCDF3_64BIT_DATA': '-5',
    'NETCDF3_64BIT_OFFSET': '-6',
    'NETCDF3_CLASSIC': '-3',
}


def _write_copy_and_patch_netcdf(
    input_path: str,
    output_path: str,
    ds_out: xr.Dataset,
    modified_vars: set[str],
    zeroed_vars: list[str],
) -> None:
    directory = os.path.dirname(os.path.abspath(output_path))
    os.makedirs(directory, exist_ok=True)
    with netCDF4.Dataset(input_path, mode='r') as nc_in:
        data_model = nc_in.data_model
        in_vars = set(nc_in.variables)
        in_attrs = {k: nc_in.getncattr(k) for k in nc_in.ncattrs()}

    extra_names = [
        name
        for name in sorted(modified_vars)
        if name not in in_vars and name in ds_out
    ]
    ncks_bin = shutil.which('ncks')
    need_nc4_stage = (
        bool(extra_names)
        and data_model in _NCKS_FMT_FLAGS
        and ncks_bin is not None
    )

    descriptor, temporary = tempfile.mkstemp(dir=directory, suffix='.nc.part')
    os.close(descriptor)
    nc4_stage = f'{temporary}.nc4' if need_nc4_stage else None
    work_path = nc4_stage if nc4_stage is not None else temporary
    try:
        if nc4_stage is not None:
            assert ncks_bin is not None
            subprocess.run(
                [
                    ncks_bin,
                    '-O',
                    '-h',
                    '--no_tmp_fl',
                    '-4',
                    input_path,
                    nc4_stage,
                ],
                check=True,
            )
        elif data_model in _NCKS_FMT_FLAGS and ncks_bin is not None:
            subprocess.run(
                [
                    ncks_bin,
                    '-O',
                    '-h',
                    '--no_tmp_fl',
                    '--hdr_pad=65536',
                    input_path,
                    temporary,
                ],
                check=True,
            )
        else:
            shutil.copyfile(input_path, temporary)

        _apply_inplace_netcdf_updates(
            work_path, ds_out, modified_vars, zeroed_vars, in_attrs
        )

        if nc4_stage is not None:
            assert ncks_bin is not None
            subprocess.run(
                [
                    ncks_bin,
                    '-O',
                    '-h',
                    '--no_tmp_fl',
                    _NCKS_FMT_FLAGS[data_model],
                    nc4_stage,
                    temporary,
                ],
                check=True,
            )
        os.replace(temporary, output_path)
    finally:
        if nc4_stage is not None and os.path.exists(nc4_stage):
            os.remove(nc4_stage)
        if os.path.exists(temporary):
            os.remove(temporary)


def _apply_inplace_netcdf_updates(
    path: str,
    ds_out: xr.Dataset,
    modified_vars: set[str],
    zeroed_vars: list[str],
    in_attrs: dict[str, Any],
) -> None:
    with netCDF4.Dataset(path, mode='r+') as nc_out:
        nc_out.set_auto_mask(False)
        for name in sorted(modified_vars):
            if name not in ds_out:
                continue
            da = ds_out[name]
            arr = np.asarray(da.values)
            if name not in nc_out.variables:
                for dim in da.dims:
                    if str(dim) not in nc_out.dimensions:
                        nc_out.createDimension(str(dim), da.sizes[dim])
                nc_var = nc_out.createVariable(
                    name, arr.dtype, tuple(str(d) for d in da.dims)
                )
                for ak, av in da.attrs.items():
                    nc_var.setncattr(ak, av)
                _write_netcdf_variable_chunked(nc_var, arr, None)
            else:
                nc_var = nc_out.variables[name]
                fill_val = (
                    nc_var.getncattr('_FillValue')
                    if '_FillValue' in nc_var.ncattrs()
                    else None
                )
                _write_netcdf_variable_chunked(nc_var, arr, fill_val)

        for vel_name in zeroed_vars:
            if vel_name in nc_out.variables:
                _zero_netcdf_variable_chunked(nc_out.variables[vel_name])

        for attr_key, attr_val in ds_out.attrs.items():
            if not _same_ncattr(in_attrs.get(attr_key), attr_val):
                nc_out.setncattr(attr_key, attr_val)


def _same_ncattr(old_val: Any, new_val: Any) -> bool:
    if old_val is None:
        return False
    try:
        return bool(np.array_equal(np.asarray(old_val), np.asarray(new_val)))
    except Exception:
        return False


def _write_netcdf_variable_chunked(
    nc_var: Any,
    arr: np.ndarray,
    fill_val: Any = None,
    chunk: int = 500000,
) -> None:
    use_fill = (
        fill_val is not None
        and np.isfinite(fill_val)
        and np.issubdtype(arr.dtype, np.floating)
    )
    if arr.ndim == 0:
        val = fill_val if (use_fill and not np.isfinite(arr)) else arr
        nc_var[...] = np.asarray(val, dtype=nc_var.dtype)
        return
    if arr.ndim == 1:
        n = arr.shape[0]
        for start in range(0, n, chunk):
            stop = min(start + chunk, n)
            sub = arr[start:stop]
            if use_fill:
                sub = np.where(np.isfinite(sub), sub, fill_val)
            nc_var[start:stop] = sub.astype(nc_var.dtype, copy=False)
        return
    if arr.shape[0] == 1 and arr.ndim >= 2:
        n = arr.shape[1]
        for start in range(0, n, chunk):
            stop = min(start + chunk, n)
            sub = arr[0:1, start:stop, ...]
            if use_fill:
                sub = np.where(np.isfinite(sub), sub, fill_val)
            nc_var[0:1, start:stop, ...] = sub.astype(nc_var.dtype, copy=False)
        return
    n = arr.shape[0]
    for start in range(0, n, chunk):
        stop = min(start + chunk, n)
        sub = arr[start:stop, ...]
        if use_fill:
            sub = np.where(np.isfinite(sub), sub, fill_val)
        nc_var[start:stop, ...] = sub.astype(nc_var.dtype, copy=False)


def _zero_netcdf_variable_chunked(nc_var: Any, chunk: int = 500000) -> None:
    if nc_var.ndim == 0:
        nc_var[...] = 0
        return
    if nc_var.ndim == 1:
        n = nc_var.shape[0]
        for start in range(0, n, chunk):
            stop = min(start + chunk, n)
            nc_var[start:stop] = np.zeros(stop - start, dtype=nc_var.dtype)
        return
    if nc_var.shape[0] == 1 and nc_var.ndim >= 2:
        n = nc_var.shape[1]
        tail = nc_var.shape[2:]
        for start in range(0, n, chunk):
            stop = min(start + chunk, n)
            nc_var[0, start:stop, ...] = np.zeros(
                (1, stop - start, *tail), dtype=nc_var.dtype
            )
        return
    nc_var[...] = np.zeros(nc_var.shape, dtype=nc_var.dtype)


def _write_atomic_netcdf(
    ds: xr.Dataset, path: str, template_path: str | None = None
) -> None:
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    fmt = None
    if template_path is not None and os.path.isfile(template_path):
        with netCDF4.Dataset(template_path, mode='r') as nc_in:
            if nc_in.data_model in (
                'NETCDF3_64BIT_DATA',
                'NETCDF3_64BIT_OFFSET',
                'NETCDF3_CLASSIC',
                'NETCDF4',
                'NETCDF4_CLASSIC',
            ):
                fmt = nc_in.data_model
    descriptor, temporary = tempfile.mkstemp(dir=directory, suffix='.nc.part')
    os.close(descriptor)
    try:
        unlimited = ds.encoding.get('unlimited_dims', set())
        kwargs: dict[str, Any] = {'unlimited_dims': unlimited}
        if fmt is not None:
            kwargs['format'] = fmt
            kwargs['engine'] = 'netcdf4'
        ds.to_netcdf(temporary, **kwargs)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)
