import os
import shutil
import tarfile
import tempfile
import urllib.error
import urllib.request
from typing import TYPE_CHECKING

import eccodes

from polaris.config import PolarisConfigParser

if TYPE_CHECKING:
    from polaris.step import Step

VALID_ARCHIVES = ('auto', 'ncei', 'gdex')


def get_cfsr_year_month(
    config: PolarisConfigParser, section: str = 'cfsr'
) -> tuple[int, int]:
    """
    Read and validate the CFSR/CFSv2 ``year`` and ``month`` config options.

    Parameters
    ----------
    config : polaris.config.PolarisConfigParser
        Config options containing ``section``.

    section : str, optional
        Config section holding ``year`` and ``month``.

    Returns
    -------
    year : int
        Year (>= 1979).

    month : int
        Month (1 to 12).
    """
    year = config.getint(section, 'year')
    month = config.getint(section, 'month')
    validate_cfsr_year_month(year, month)
    return year, month


def validate_cfsr_year_month(year: int, month: int) -> None:
    """
    Validate that ``year`` and ``month`` lie within the CFSR/CFSv2 record.
    """
    if year < 1979:
        raise ValueError(
            f'CFSR year must be >= 1979 (start of CFSR), got {year}.'
        )
    if month < 1 or month > 12:
        raise ValueError(f'CFSR month must be between 1 and 12, got {month}.')


def format_cfsr_cycle(year: int, month: int) -> str:
    """
    Format a ``(year, month)`` pair as ``YYYYMM``.
    """
    validate_cfsr_year_month(year, month)
    return f'{year:04d}{month:02d}'


def get_cfsr_database_filename(year: int, month: int) -> str:
    """
    Cycle-unique local filename for a day-1 00Z CFSR or CFSv2 GRIB2 file.
    """
    yyyymm = format_cfsr_cycle(year, month)
    yyyymmdd = f'{yyyymm}01'
    if (year, month) <= (2011, 3):
        return f'ocnh01.gdas.{yyyymmdd}00.grb2'
    return f'cdas1.t00z.ocngrbh01.{yyyymmdd}.grib2'


def build_cfsr_sources(
    year: int, month: int, archive: str = 'auto'
) -> list[tuple[str, str]]:
    """
    Ordered ``(url, local_filename)`` candidates for day-1 00Z CFSR/CFSv2.

    CFSR runs through 2011-03-31 (``ocnh01.gdas``); CFSv2 starts on
    2011-04-01 (``cdas1.t00z.ocngrbh01``, with NCAR GDEX tar fallback).
    """
    if archive not in VALID_ARCHIVES:
        raise ValueError(
            f'Unknown CFSR archive {archive!r}; expected one of '
            f'{", ".join(VALID_ARCHIVES)}.'
        )
    yyyymm = format_cfsr_cycle(year, month)
    yyyymmdd = f'{yyyymm}01'
    ocnh_fname = f'ocnh01.gdas.{yyyymmdd}00.grb2'
    cdas_remote = 'cdas1.t00z.ocngrbh01.grib2'
    cdas_unique = f'cdas1.t00z.ocngrbh01.{yyyymmdd}.grib2'

    ocnh_url = (
        f'https://www.ncei.noaa.gov/oa/prod-cfs-reanalysis/'
        f'6-hourly-ocean/{year:04d}/{yyyymm}/{yyyymmdd}/{ocnh_fname}'
    )
    cdas_url = (
        f'https://www.ncei.noaa.gov/data/climate-forecast-system/'
        f'access/operational-analysis/6-hourly-ocean/'
        f'{year:04d}/{yyyymm}/{yyyymmdd}/{cdas_remote}'
    )
    gdex_url = (
        f'https://osdf-director.osg-htc.org/ncar/gdex/d094000/'
        f'{year:04d}/cdas1.{yyyymmdd}.ocngrbh.tar'
    )

    if (year, month) <= (2011, 3):
        if archive == 'gdex':
            raise ValueError(
                'GDEX CFSv2 download requires April 2011 or later; '
                'use auto or ncei for CFSR.'
            )
        return [(ocnh_url, ocnh_fname), (cdas_url, cdas_unique)]

    sources = [(cdas_url, cdas_unique), (gdex_url, cdas_unique)]
    if archive == 'ncei':
        return sources[:1]
    if archive == 'gdex':
        return sources[1:]
    return sources


def validate_cfsr_grib(
    path: str, year: int | None = None, month: int | None = None
) -> None:
    """
    Validate a day-1 00Z CFSR/CFSv2 GRIB2 file with ecCodes.
    """
    expected_date = (
        None
        if year is None or month is None
        else year * 10000 + month * 100 + 1
    )
    is_cfsv2 = (
        year is not None and month is not None and (year, month) > (2011, 3)
    )
    levels: dict[str, set[int]] = {'temp': set(), 's': set()}
    with open(path, 'rb') as handle:
        if handle.read(4) != b'GRIB':
            raise ValueError('Downloaded response is not GRIB (HTML/login?).')
        handle.seek(-4, os.SEEK_END)
        if handle.read(4) != b'7777':
            raise ValueError('Incomplete GRIB payload.')
        handle.seek(0)
        _scan_grib_levels(handle, levels, expected_date, is_cfsv2)

    if len(levels['temp']) < 2 or levels['temp'] != levels['s']:
        raise ValueError(
            'Expected matching subsurface pt/avg_pt and s levels.'
        )


def resolve_cfsr_file(
    year: int,
    month: int,
    download_dir: str,
    force: bool = False,
    archive: str = 'auto',
    allow_download: bool = True,
) -> tuple[str, bool]:
    """
    Find a validated local CFSR/CFSv2 file or download the first valid source.

    Returns
    -------
    path : str
        Path to the validated GRIB2 file.

    downloaded : bool
        ``True`` if the file was newly downloaded during this call.
    """
    validate_cfsr_year_month(year, month)
    local_paths = [
        os.path.join(download_dir, fname)
        for fname in _cfsr_local_filenames(year, month)
    ]

    if not force:
        existing = _find_valid_local_grib(local_paths, year, month)
        if existing is not None:
            return existing, False

    if not allow_download:
        expected = os.path.join(
            download_dir, get_cfsr_database_filename(year, month)
        )
        raise OSError(
            f'CFSR file not found and downloading is disabled: {expected}'
        )

    os.makedirs(download_dir, exist_ok=True)
    errors: list[str] = []
    for url, fname in build_cfsr_sources(year, month, archive):
        dest_path = os.path.join(download_dir, fname)
        try:
            return _download_cfsr(url, dest_path, year=year, month=month), True
        except RuntimeError as exc:
            errors.append(str(exc))

    checked = '\n  '.join(local_paths)
    attempted = '\n  '.join(errors)
    raise RuntimeError(
        'Could not find or download CFSR/CFSv2 ocean data.\n'
        f'Checked local files:\n  {checked}\n'
        f'Attempted downloads:\n  {attempted}'
    )


def stage_cfsr_input_at_setup(
    step: 'Step',
    section: str = 'cfsr',
    local_filename: str = 'cfsr_source.grib2',
) -> str:
    """
    Stage and validate a step's CFSR source file during ``polaris setup``.

    When ``[cfsr] cfsr_file`` is unset, resolves the cycle-unique GRIB2 file
    into ``[cfsr] download_dir`` (if configured) or directly into
    ``step.work_dir`` on the login node and registers an input link so
    compute-node ``run()`` requires no network access without writing into the
    shared Polaris database.
    """
    config = step.config
    explicit = (
        config.get(section, 'cfsr_file').strip()
        if config.has_option(section, 'cfsr_file')
        else ''
    )
    if explicit:
        target = os.path.abspath(explicit)
        ext = os.path.splitext(target)[1]
        if local_filename == 'cfsr_source.grib2' and ext.lower() == '.nc':
            local_filename = 'cfsr_source.nc'
        _register_step_input(step, local_filename, target)
        return local_filename

    year, month = get_cfsr_year_month(config, section=section)
    archive = (
        config.get(section, 'archive').strip()
        if config.has_option(section, 'archive')
        else 'auto'
    )
    allow_download = (
        config.getboolean('download', 'download')
        if config.has_option('download', 'download')
        else True
    )
    configured_dir = (
        config.get(section, 'download_dir').strip()
        if config.has_option(section, 'download_dir')
        else ''
    )
    download_dir = (
        os.path.abspath(configured_dir)
        if configured_dir
        else os.path.abspath(step.work_dir)
    )

    resolved, _ = resolve_cfsr_file(
        year=year,
        month=month,
        download_dir=download_dir,
        force=False,
        archive=archive,
        allow_download=allow_download,
    )

    ext = os.path.splitext(resolved)[1] or '.grib2'
    if local_filename == 'cfsr_source.grib2' and ext.lower() == '.nc':
        local_filename = 'cfsr_source.nc'
    _register_step_input(step, local_filename, resolved)
    return local_filename


def cleanup_staged_cfsr_input(
    step: 'Step',
    section: str = 'cfsr',
    local_filename: str = 'cfsr_source.grib2',
) -> None:
    """
    Remove a step's staged CFSR source file after ``run()`` when
    ``[cfsr] keep_source_file`` is ``False``.

    Files outside ``step.work_dir`` (such as an explicit ``cfsr_file`` or a
    shared ``download_dir``) are never deleted; only the step's local symlink
    and any downloaded source file inside ``step.work_dir`` are removed.
    """
    config = step.config
    keep_source = (
        config.getboolean(section, 'keep_source_file')
        if config.has_option(section, 'keep_source_file')
        else True
    )
    if keep_source:
        return

    explicit = (
        config.get(section, 'cfsr_file').strip()
        if config.has_option(section, 'cfsr_file')
        else ''
    )
    explicit_real = os.path.realpath(explicit) if explicit else None
    work_real = os.path.realpath(step.work_dir)
    link_path = os.path.join(step.work_dir, local_filename)
    target_real = (
        os.path.realpath(link_path) if os.path.exists(link_path) else None
    )

    if os.path.islink(link_path):
        os.unlink(link_path)
    elif (
        os.path.isfile(link_path)
        and os.path.realpath(link_path) != explicit_real
    ):
        os.remove(link_path)

    if (
        target_real is not None
        and os.path.isfile(target_real)
        and os.path.commonpath([work_real, target_real]) == work_real
        and target_real != explicit_real
    ):
        os.remove(target_real)


def _register_step_input(
    step: 'Step', local_filename: str, target: str
) -> None:
    dest_in_work = os.path.abspath(os.path.join(step.work_dir, local_filename))
    if os.path.abspath(target) == dest_in_work:
        step.add_input_file(filename=local_filename)
    else:
        step.add_input_file(filename=local_filename, target=target)


def _cfsr_local_filenames(year: int, month: int) -> list[str]:
    yyyymm = format_cfsr_cycle(year, month)
    yyyymmdd = f'{yyyymm}01'
    ocnh_fname = f'ocnh01.gdas.{yyyymmdd}00.grb2'
    cdas_unique = f'cdas1.t00z.ocngrbh01.{yyyymmdd}.grib2'
    cdas_archive = 'cdas1.t00z.ocngrbh01.grib2'
    if (year, month) <= (2011, 3):
        return [ocnh_fname, cdas_unique, cdas_archive]
    return [cdas_unique, cdas_archive, ocnh_fname]


def _find_valid_local_grib(
    local_paths: list[str], year: int, month: int
) -> str | None:
    for path in local_paths:
        if not os.path.isfile(path):
            continue
        try:
            validate_cfsr_grib(path, year, month)
        except (RuntimeError, ValueError):
            continue
        return path
    return None


def _scan_grib_levels(
    handle,
    levels: dict[str, set[int]],
    expected_date: int | None,
    is_cfsv2: bool,
) -> None:
    while True:
        message = eccodes.codes_grib_new_from_file(handle)
        if message is None:
            break
        try:
            name = eccodes.codes_get(message, 'shortName')
            bucket = (
                'temp'
                if name in ('avg_pt', 'pt')
                else ('s' if name == 's' else None)
            )
            if bucket is None:
                continue
            if eccodes.codes_get(message, 'typeOfLevel') != 'depthBelowSea':
                continue
            if expected_date is not None:
                _check_message_cycle(message, expected_date, is_cfsv2)
            levels[bucket].add(int(eccodes.codes_get(message, 'level')))
        finally:
            eccodes.codes_release(message)


def _check_message_cycle(message, expected_date: int, is_cfsv2: bool) -> None:
    date = int(eccodes.codes_get(message, 'dataDate'))
    time = int(eccodes.codes_get(message, 'dataTime'))
    if date != expected_date or time != 0:
        raise ValueError(
            f'GRIB T/S initialization cycle is not {expected_date:08d} 00Z.'
        )
    if is_cfsv2:
        start = int(eccodes.codes_get(message, 'startStep'))
        end = int(eccodes.codes_get(message, 'endStep'))
        step_type = str(eccodes.codes_get(message, 'stepType'))
        if start != 0 or end != 1 or step_type != 'avg':
            raise ValueError(
                'Expected first-hour average from the 00Z CFSv2 cycle.'
            )


def _download_cfsr(
    url: str, dest_path: str, year: int | None = None, month: int | None = None
) -> str:
    directory = os.path.dirname(os.path.abspath(dest_path))
    os.makedirs(directory, exist_ok=True)
    for attempt in range(3):
        descriptor, temporary = tempfile.mkstemp(dir=directory, suffix='.part')
        try:
            with os.fdopen(descriptor, 'wb') as output:
                _stream_url_to_file(url, output)
            validate_cfsr_grib(temporary, year, month)
            os.replace(temporary, dest_path)
            return dest_path
        except (OSError, ValueError, tarfile.TarError, RuntimeError) as exc:
            transient = not isinstance(exc, (ValueError, RuntimeError))
            if isinstance(exc, urllib.error.HTTPError):
                transient = exc.code == 429 or exc.code >= 500
            if not transient or attempt == 2:
                raise RuntimeError(
                    f'Failed download from {url}: {exc}'
                ) from exc
        finally:
            if os.path.exists(temporary):
                os.remove(temporary)
    raise RuntimeError(f'Failed download from {url}')


def _stream_url_to_file(url: str, output) -> None:
    with urllib.request.urlopen(url, timeout=60) as response:
        if not url.endswith('.tar'):
            shutil.copyfileobj(response, output)
            return
        with tarfile.open(fileobj=response, mode='r|') as bundle:
            for member in bundle:
                if os.path.basename(member.name) != (
                    'cdas1.t00z.ocngrbh01.grib2'
                ):
                    continue
                if not member.isfile():
                    raise ValueError('Ocean member is not a regular file.')
                payload = bundle.extractfile(member)
                if payload is None:
                    raise ValueError('Could not read ocean member stream.')
                with payload:
                    shutil.copyfileobj(payload, output)
                return
        raise ValueError('00Z ocean member missing from daily GDEX bundle.')
