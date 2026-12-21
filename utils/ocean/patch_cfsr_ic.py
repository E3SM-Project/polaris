#!/usr/bin/env python3
"""
Patch an existing MPAS-Ocean or Omega initial condition or restart with
day-1 00Z CFSR/CFSv2 temperature, salinity, and optional sea surface height,
writing a new versioned NetCDF file.
"""

import argparse
import os
import sys

from polaris.config import PolarisConfigParser
from polaris.ocean.cfsr.cycle import (
    resolve_cfsr_file,
    validate_cfsr_year_month,
)
from polaris.ocean.cfsr.patch import patch_initial_condition


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            'Interpolate CFSR/CFSv2 T/S (and optional SSH) onto an existing '
            'MPAS-Ocean or Omega initial condition or restart, writing a new '
            'versioned file.'
        )
    )
    src_group = parser.add_mutually_exclusive_group(required=False)
    src_group.add_argument(
        '--cfsr-file',
        default=None,
        help='Local CFSR/CFSv2 GRIB2 or NetCDF file.',
    )
    src_group.add_argument(
        '--year',
        type=int,
        default=None,
        help='Year (>= 1979) for day-1 00Z CFSR/CFSv2 download.',
    )
    parser.add_argument(
        '--month',
        type=int,
        default=None,
        help='Month (1-12) for CFSR/CFSv2 download (required with --year).',
    )
    parser.add_argument(
        '--download-dir',
        default=None,
        help=(
            'Directory for cached/downloaded CFSR GRIB2 files (defaults to '
            '<database_root>/ocean/initial_condition_database/cfsr if a '
            'Polaris machine is active, otherwise cwd).'
        ),
    )
    parser.add_argument(
        '--force-download',
        action='store_true',
        help='Re-download even if a validated local file exists.',
    )
    parser.add_argument(
        '--archive',
        choices=['auto', 'ncei', 'gdex'],
        default='auto',
        help='Archive routing (auto falls back from NCEI to GDEX).',
    )
    parser.add_argument(
        '--download-only',
        action='store_true',
        help=(
            'Stage and validate the CFSR file into --download-dir, then exit.'
        ),
    )

    parser.add_argument(
        '--input',
        '--rst-in',
        dest='input_file',
        default=None,
        help='Input MPAS-Ocean or Omega initial condition or restart file.',
    )
    parser.add_argument(
        '--output',
        '--rst-out',
        dest='output_file',
        default=None,
        help=(
            'Output path (defaults to a versioned '
            '<stem>.cfsr<YYYYMM>.<YYYYMMDD>.nc sibling).'
        ),
    )
    parser.add_argument(
        '--horiz-mesh',
        default=None,
        help='Horizontal mesh file (for split Polaris state files).',
    )
    parser.add_argument(
        '--vert-coord',
        default=None,
        help='Omega vertical-coordinate file (for split Polaris state files).',
    )
    parser.add_argument(
        '--model',
        '--target-model',
        dest='model',
        choices=['auto', 'mpas-ocean', 'omega'],
        default='auto',
        help='Target ocean model (auto-detected by default).',
    )

    parser.add_argument(
        '--ssh-mode',
        choices=['cfsr', 'zero', 'preserve', 'steric'],
        default='cfsr',
        help='Sea surface height treatment (default: cfsr).',
    )
    parser.add_argument(
        '--eos-type',
        choices=['auto', 'teos-10', 'jm', 'linear'],
        default='auto',
        help='Equation of state for steric SSH and Omega column closure.',
    )
    parser.add_argument(
        '--steric-reference-file',
        default=None,
        help=(
            'NetCDF reference T/S profile or climatology for '
            '--ssh-mode steric.'
        ),
    )
    for opt in ('temp-var', 'salt-var', 'depth-name', 'lat-name', 'lon-name'):
        parser.add_argument(f'--steric-{opt}', default=None)
    parser.add_argument(
        '--steric-depth-units',
        choices=['m', 'cm', 'mm', 'km'],
        default=None,
    )
    parser.add_argument(
        '--steric-depth-positive',
        choices=['up', 'down'],
        default=None,
    )
    parser.add_argument(
        '--steric-reference-temperature-kind',
        choices=['auto', 'conservative', 'potential', 'in-situ'],
        default='auto',
    )
    parser.add_argument(
        '--steric-reference-time-index',
        type=int,
        default=None,
    )

    parser.add_argument(
        '--zero-velocities',
        action='store_true',
        help='Zero velocity fields in the output file.',
    )
    parser.add_argument(
        '--velocity-vars',
        default=None,
        help='Comma-separated velocity variable names overriding defaults.',
    )
    parser.add_argument(
        '--velocities-only',
        action='store_true',
        help='Skip T/S interpolation and only zero velocity fields.',
    )
    parser.add_argument(
        '--prepare-hybrid-ic',
        action='store_true',
        help=(
            'Zero velocities and strip restart-only state for fresh-start ICs.'
        ),
    )
    parser.add_argument(
        '--ic-date',
        default=None,
        help='Initialization clock date YYYY-MM-DD_HH:MM:SS for hybrid ICs.',
    )
    parser.add_argument(
        '--cavity-mode',
        choices=['reject', 'preserve'],
        default='reject',
        help='MPAS-Ocean ice-shelf cavity handling during SSH replacement.',
    )
    parser.add_argument(
        '--merge-inactive-resting-layers',
        action='store_true',
        help='Fold nonnegative inactive MPAS resting-layer tails into kmax.',
    )
    parser.add_argument('--temp-var-src', default='avg_pt')
    parser.add_argument('--salt-var-src', default='s')
    parser.add_argument('--ssh-var-src', default=None)
    parser.add_argument('--time-index', type=int, default=0)
    parser.add_argument('--restart-time-index', type=int, default=0)
    parser.add_argument('--temp-min', type=float, default=-2.5)
    parser.add_argument('--temp-max', type=float, default=40.0)
    parser.add_argument('--salt-min', type=float, default=0.0)
    parser.add_argument('--salt-max', type=float, default=42.0)
    parser.add_argument('--clip', action='store_true')
    parser.add_argument('--creation-date', default=None)
    parser.add_argument('--overwrite', action='store_true')

    args = parser.parse_args(argv)
    _validate_cli_args(parser, args)
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    download_dir = args.download_dir or _default_download_dir()

    if args.download_only:
        path, _ = resolve_cfsr_file(
            year=args.year,
            month=args.month,
            download_dir=download_dir,
            force=args.force_download,
            archive=args.archive,
        )
        print(f'CFSR file ready: {path}')
        return 0

    cfsr_file = args.cfsr_file
    if not args.velocities_only and cfsr_file is None:
        cfsr_file, _ = resolve_cfsr_file(
            year=args.year,
            month=args.month,
            download_dir=download_dir,
            force=args.force_download,
            archive=args.archive,
        )

    vel_override = (
        [v.strip() for v in args.velocity_vars.split(',') if v.strip()]
        if args.velocity_vars
        else None
    )
    steric_options = {
        'temp_var': args.steric_temp_var,
        'salt_var': args.steric_salt_var,
        'depth_name': args.steric_depth_name,
        'lat_name': args.steric_lat_name,
        'lon_name': args.steric_lon_name,
        'depth_units': args.steric_depth_units,
        'depth_positive': args.steric_depth_positive,
        'temperature_kind': args.steric_reference_temperature_kind,
        'time_index': args.steric_reference_time_index,
    }

    stats = patch_initial_condition(
        input_file=args.input_file,
        output_file=args.output_file,
        cfsr_file=cfsr_file,
        year=args.year,
        month=args.month,
        horiz_mesh_file=args.horiz_mesh,
        vert_coord_file=args.vert_coord,
        model=args.model,
        ssh_mode='preserve' if args.velocities_only else args.ssh_mode,
        eos_type=args.eos_type,
        steric_reference_file=args.steric_reference_file,
        steric_options=steric_options,
        zero_velocities=args.zero_velocities or args.velocities_only,
        velocity_vars=vel_override,
        velocities_only=args.velocities_only,
        prepare_hybrid_ic=args.prepare_hybrid_ic,
        ic_date=args.ic_date,
        cavity_mode=args.cavity_mode,
        merge_inactive_resting_layers=args.merge_inactive_resting_layers,
        temp_var_src=args.temp_var_src,
        salt_var_src=args.salt_var_src,
        ssh_var_src=args.ssh_var_src,
        time_index=args.time_index,
        restart_time_index=args.restart_time_index,
        temp_min=args.temp_min,
        temp_max=args.temp_max,
        salt_min=args.salt_min,
        salt_max=args.salt_max,
        clip=args.clip,
        creation_date=args.creation_date,
        overwrite=args.overwrite,
    )
    print(f'Wrote {stats["output_file"]} ({stats["model"]})')
    return 0


def _validate_cli_args(
    parser: argparse.ArgumentParser, args: argparse.Namespace
) -> None:
    if args.year is not None:
        if args.month is None:
            parser.error('--month is required when using --year.')
        try:
            validate_cfsr_year_month(args.year, args.month)
        except ValueError as exc:
            parser.error(str(exc))
    if args.download_only:
        if args.year is None or args.month is None:
            parser.error('--download-only requires --year and --month.')
        return
    if args.input_file is None:
        parser.error('--input is required unless using --download-only.')
    if (
        not args.velocities_only
        and args.cfsr_file is None
        and args.year is None
    ):
        parser.error(
            'Provide --cfsr-file or --year/--month, or use --velocities-only.'
        )


def _default_download_dir() -> str:
    machine = os.environ.get('POLARIS_MACHINE')
    if not machine:
        return '.'
    config = PolarisConfigParser()
    config.add_from_package('polaris', 'default.cfg')
    config.add_from_package(
        'mache.machines', f'{machine}.cfg', exception=False
    )
    config.add_from_package(
        'polaris.machines', f'{machine}.cfg', exception=False
    )
    if config.has_option('paths', 'database_root'):
        db_root = config.get('paths', 'database_root').strip()
        if db_root:
            return os.path.join(
                db_root, 'ocean', 'initial_condition_database', 'cfsr'
            )
    return '.'


if __name__ == '__main__':
    sys.exit(main())
