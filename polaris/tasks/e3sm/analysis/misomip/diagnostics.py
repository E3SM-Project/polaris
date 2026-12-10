import glob
import hashlib
import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional

import numpy as np
import xarray as xr
from mpas_tools.io import write_netcdf
from mpas_tools.ocean import compute_barotropic_streamfunction
from mpas_tools.ocean.viz.transect import compute_transect

from polaris import Step
from polaris.constants import get_constant
from polaris.e3sm.analysis.builds import (
    describe_namelist_value,
    fortran_float,
    job_namelist_value,
)
from polaris.e3sm.analysis.calendar import (
    days_to_date,
    month_start_days,
    xtime_to_days,
)
from polaris.e3sm.analysis.case import E3smCase, resolve_logs
from polaris.e3sm.analysis.jobs import (
    check_jobs_cover,
    job_reaching,
    read_clobber_modes,
    read_jobs,
    read_namelist_flag,
    startup_record_days,
)
from polaris.e3sm.analysis.runs import E3smRun
from polaris.landice.diagnostics import (
    compute_volume_and_area,
    grounding_line_on_row,
    grounding_line_points,
    thickness_above_flotation,
)
from polaris.mpas.time_series_stats import (
    MONTHLY_PREFIX,
    read_time_series,
)
from polaris.ocean.ice_shelf.diagnostics import (
    compute_flux_sent_to_land_ice,
    compute_grounding_line_band_diagnostics,
    compute_haline_driving,
    compute_melt_diagnostics,
    compute_melt_rate,
    compute_melt_rate_by_draft,
    compute_open_ocean_ssh_diagnostics,
    compute_thermal_driving,
    compute_thin_film_diagnostics,
    compute_wet_time_mean,
    get_film_columns,
    get_open_ocean_mask,
)
from polaris.ocean.overturning import (
    compute_line_interfaces,
    compute_line_transport,
    compute_overturning_from_edge_transport,
    get_line_edges,
)
from polaris.streams import get_stream
from polaris.tasks.e3sm.analysis.misomip.health import (
    compute_dry_cells,
    compute_salt_excess,
    compute_spike_cells,
    get_source_max_salinity,
)
from polaris.tasks.e3sm.analysis.misomip.runs import (
    CUSTOM_STREAM,
    DAILY_MEANS_STREAM,
    DAILY_STREAM,
    SNAPSHOT_STREAM,
    get_mean_months,
)
from polaris.tasks.e3sm.analysis.misomip.years import (
    get_cache_key,
    map_years,
    read_cached_year,
    write_cached_year,
)

#: The files a diagnostics step writes
TIME_SERIES_FILENAME = 'time_series.nc'
TIME_MEAN_FILENAME = 'time_mean.nc'
MONTHLY_MAPS_FILENAME = 'monthly_maps.nc'
DAILY_FILENAME = 'daily.nc'
DAILY_EXCHANGE_FILENAME = 'daily_exchange.nc'
DAILY_VOLUME_FILENAME = 'daily_volume.nc'
MONTHLY_VOLUME_FILENAME = 'monthly_volume.nc'
TIDAL_MASK_FILENAME = 'tidal_forcing_mask.nc'
INIT_FILENAME = 'init.nc'
MESH_FILENAME = 'mesh.nc'
LANDICE_FILENAME = 'landice.nc'
LANDICE_INIT_FILENAME = 'landice_init.nc'
PEAK_SPEED_FILENAME = 'peak_speed.nc'
CENTERLINE_FILENAME = 'centerline.nc'
SNAPSHOTS_FILENAME = 'snapshots.nc'
DAILY_MELT_FILENAME = 'daily_melt.nc'
RUN_HEALTH_FILENAME = 'run_health.nc'
RESTORING_FILENAME = 'interior_restoring.nc'

#: The ocean's restart stream, which holds its state at the start of each
#: year
RESTART_STREAM = 'restart'

#: The fields of the daily global statistics that hold the ocean's state,
#: which a job computes correctly at its start.  Every other field, such as
#: a flux, is left out of a record a job writes on startup.
STARTUP_STATE_FIELDS = [
    'xtime',
    'daysSinceStartOfSim',
    'volumeCellGlobal',
    'temperatureAvg',
    'salinityAvg',
    'kineticEnergyCellAvg',
    'normalVelocityMax',
    'normalVelocityMin',
]

#: The namelist option by which the daily global statistics are written
#: when a job starts
STATS_STARTUP_OPTION = 'config_am_globalstats_write_on_startup'

#: The ocean's namelist in an E3SM run directory, a copy of which, named
#: with a Slurm job ID as its suffix, is the namelist of that job
OCEAN_NAMELIST = 'mpaso_in'

#: The ocean's namelist options for its reference density and the density
#: of seawater for land ice's flotation, each with the constant of the
#: Physical Constants Dictionary that the ocean uses instead where it has
#: no such option
DENSITY_OPTIONS = [
    ('config_density0', 'seawater_density_reference'),
    ('config_land_ice_rho_ocean', 'ice_shelf_seawater_density_reference'),
]

#: The fields of the ocean's state at an instant the snapshots read
STATE_FIELDS = [
    'xtime',
    'temperature',
    'salinity',
    'layerThickness',
    'landIcePressure',
    'landIceFloatingFraction',
    'landIceMask',
]

#: MALI's history stream
LANDICE_STREAM = 'output'

#: The ocean's input stream of interior restoring
RESTORING_STREAM = 'interior_restoring'

#: MALI's stream of daily output, with the melt it applies
LANDICE_DAILY_STREAM = 'dailyOutput'

#: The fields of the ocean's state whose means over several months take
#: only the months each column is wet, each with the field that weights
#: them, or ``None`` to weight the months equally.  Fluxes, such as melt and
#: the transports, keep their means over all months.
WET_MEAN_WEIGHTS = {
    'temperature': 'layerThickness',
    'salinity': 'layerThickness',
    'velocityZonal': 'layerThickness',
    'velocityMeridional': 'layerThickness',
    'temperatureBottom': 'layerThicknessBottom',
    'salinityBottom': 'layerThicknessBottom',
    'layerThickness': None,
    'layerThicknessBottom': None,
    'ssh': None,
    'landIceBoundaryLayerTemperature': None,
    'landIceBoundaryLayerSalinity': None,
    'landIceInterfaceTemperature': None,
    'landIceInterfaceSalinity': None,
    'landIceFrictionVelocity': None,
    'thermalDriving': None,
    'halineDriving': None,
}

#: The fields of the daily global statistics kept for comparisons
DAILY_FIELDS = [
    'volumeCellGlobal',
    'temperatureAvg',
    'salinityAvg',
    'kineticEnergyCellAvg',
]

#: The fields of the ocean's monthly means the diagnostics read, by their
#: names without the prefix of time-series statistics.  It includes the
#: fields used only where a run writes them.
MONTHLY_MEAN_FIELDS = [
    'daysSinceStartOfSim',
    'ssh',
    'layerThickness',
    'temperature',
    'salinity',
    'density',
    'velocityZonal',
    'velocityMeridional',
    'normalVelocity',
    'normalLayerThicknessFlux',
    'frazilLayerThicknessTendency',
    'tidalDirectLayerThicknessTendency',
    'frazilIceFreshwaterFlux',
    'landIceFreshwaterFlux',
    'landIceFreshwaterFluxNotSentToGlc',
    'landIceFraction',
    'landIceFloatingFraction',
    'landIceGlcFloatingFraction',
    'landIceDraftForSsh',
    'landIcePressure',
    'landIceFrictionVelocity',
    'landIceBoundaryLayerTemperature',
    'landIceBoundaryLayerSalinity',
    'landIceInterfaceTemperature',
    'landIceInterfaceSalinity',
]

#: The fields of the ocean's monthly means, on layers, that MPAS-Ocean
#: writes without a fill value below the seafloor and that the diagnostics
#: sum over layers, so each must be zero there
ZERO_BELOW_SEAFLOOR_FIELDS = [
    'frazilLayerThicknessTendency',
    'tidalDirectLayerThicknessTendency',
    'normalLayerThicknessFlux',
]

#: The prefix of the fields in the ocean's daily means
DAILY_MEANS_PREFIX = 'timeDaily_avg_'

#: The fields of the ocean's daily means the diagnostics read, without
#: their prefix, including those used only where a run writes them
DAILY_MEAN_FIELDS = [
    'landIceFreshwaterFlux',
    'frazilIceFreshwaterFlux',
    'frazilColumnThicknessTendency',
    'tidalDirectColumnThicknessTendency',
    'landIceFreshwaterFluxNotSentToGlc',
    'landIceFraction',
    'landIceGlcFloatingFraction',
]

#: The daily means whose column sums are the terms of the daily volume
#: budget
DAILY_VOLUME_FIELDS = [
    'landIceFreshwaterFlux',
    'frazilColumnThicknessTendency',
    'tidalDirectColumnThicknessTendency',
]

#: The fields of MALI's history the diagnostics read
LANDICE_FIELDS = ['xtime', 'daysSinceStart', 'thickness', 'lowerSurface']

#: The seconds in a year of 365 days
SECONDS_PER_YEAR = 365.0 * 86400.0


class RunDiagnostics(Step):
    """
    A step that computes the diagnostics of one run of a MISOMIP experiment

    It writes monthly time series, time means over the end of the run,
    monthly maps for comparing runs, and the daily global statistics.

    Attributes
    ----------
    experiment : str
        The experiment, such as ``ocean0``

    monthly_filenames : list of str
        The local names of the monthly means, in order

    daily_filenames : list of str
        The local names of the files of daily global statistics, in order

    daily_mean_filenames : list of str
        The local names of the files of the ocean's daily means, in order,
        empty if the run wrote none

    custom_filenames : list of str
        The local names of the files of the ocean's daily maxima of kinetic
        energy, in order, empty if the run wrote none

    has_peak_speed : bool
        Whether the run wrote daily maxima of kinetic energy or global
        statistics, from which the ocean's peak speed is found

    restart_filenames : list of str
        The local names of the ocean's restarts at the start of each year
        analyzed and at the end of the last

    freezing_coefficients : list of float or None
        The coefficients of the freezing temperature under the ice, for its
        constant, salinity, pressure and their product, from the namelist

    has_daily_volume : bool
        Whether the run wrote both daily global statistics and daily means,
        from which the ocean's daily volume budget is computed

    snapshot_filenames : list of str
        The local names of the files of layer thickness at the start of each
        month analyzed and of the month after, empty if the run wrote none

    has_monthly_volume : bool
        Whether the run has tidal forcing and wrote snapshots of layer
        thickness, from which the volume budget of the cells outside the
        tidally forced ones is computed each month

    min_thickness : float
        The minimum thickness (m) of a layer from the run's namelist, which
        sets which columns are dry

    min_floating_fraction : float
        The floating fraction from the land-ice model above which the ocean
        and land-ice model exchange melt, from the run's namelist

    ref_density : float or None
        The reference density (kg m-3) of the run's hydrostatic balance,
        ``config_density0`` or, where the ocean has no such option, the
        constant ``seawater_density_reference``; found from the jobs when
        the step runs, for an E3SM run

    land_ice_ocean_density : float or None
        The density (kg m-3) of the seawater the land ice displaces, which
        converts the land-ice pressure to the column it calls for:
        ``config_land_ice_rho_ocean`` or, where the ocean has no such
        option, the constant ``ice_shelf_seawater_density_reference``;
        found from the jobs when the step runs, for an E3SM run

    case_dir : str or None
        The case directory of an E3SM run

    frazil_overstated : str or None
        When the run stopped overstating the ocean's frazil under the ice
        (``YYYY-MM-DD`` or ``never``), if it does in the months analyzed,
        for captions

    has_restoring : bool
        Whether the run restores its interior salinity, whose largest
        restoring value counts toward the salinity it starts with or
        restores to

    landice_filenames : list of str
        The local names of MALI's history files in the years analyzed, empty
        for a run without MALI

    landice_restart_filenames : list of str
        The local names of MALI's restarts at the start of each year
        analyzed and at the end of the last

    landice_daily_filenames : list of str
        The local names of MALI's daily output in the years analyzed, with
        the melt it applies, empty if it wrote none

    landice_intervals : dict of str to str or None
        The ``filename_interval`` of MALI's history and daily output, which
        with the dates in their files' names give the times each file holds

    densities : tuple of float
        MALI's ice and ocean densities (kg m-3) from its namelist, for the
        flotation criterion

    job_files : dict of str to list of str or None
        The names of the coupler's and the ocean's logs of each job, found
        in ``log_dirs`` when the step runs, and the local names of the
        ocean's namelist saved for each job, for an E3SM run

    log_dirs : list of str
        The directories that hold an E3SM run's logs

    case_start : float
        The model time an E3SM run's case starts at, in days since
        0001-01-01
    """

    def __init__(self, component, subdir, configured_run, experiment):
        """
        Create the step

        Parameters
        ----------
        component : polaris.Component
            The component the step belongs to

        subdir : str
            The subdirectory for the step

        configured_run : polaris.tasks.e3sm.analysis.misomip.runs.ConfiguredRun
            The run

        experiment : str
            The experiment
        """
        super().__init__(
            component=component,
            # unique across experiments and meshes, since the comparison
            # tasks hold the diagnostics of several
            name=subdir.replace('/', '_'),
            subdir=subdir,
            ntasks=1,
            cpus_per_task=1,
        )
        self.experiment = experiment
        run = configured_run.run
        initial_run = configured_run.initial_run
        self.add_input_file(
            filename=INIT_FILENAME, target=initial_run.initial_condition
        )
        self.add_input_file(
            filename=MESH_FILENAME, target=initial_run.mesh_file
        )
        self.monthly_filenames = []
        for stream_file in configured_run.monthly:
            filename = os.path.join(
                'monthly', os.path.basename(stream_file.path)
            )
            self.add_input_file(filename=filename, target=stream_file.path)
            self.monthly_filenames.append(filename)
        first = configured_run.monthly[0]
        last = configured_run.monthly[-1]
        self.daily_filenames = self._add_daily_inputs(
            run.find_stream_files(DAILY_STREAM), 'daily', first, last
        )
        try:
            daily_means = run.find_stream_files(DAILY_MEANS_STREAM)
        except ValueError:
            # the run's streams file has no daily means
            daily_means = []
        self.daily_mean_filenames = self._add_daily_inputs(
            daily_means, 'daily_means', first, last
        )
        try:
            custom = run.find_stream_files(CUSTOM_STREAM)
        except ValueError:
            # the run's streams file has no daily maxima
            custom = []
        self.custom_filenames = self._add_daily_inputs(
            custom, 'custom', first, last
        )
        self.has_peak_speed = bool(
            self.custom_filenames or self.daily_filenames
        )
        if self.has_peak_speed:
            self.add_output_file(filename=PEAK_SPEED_FILENAME)
        if self.daily_mean_filenames:
            self.add_output_file(filename=DAILY_EXCHANGE_FILENAME)
            self.add_output_file(filename=DAILY_MELT_FILENAME)
        self.has_daily_volume = bool(
            self.daily_mean_filenames and self.daily_filenames
        )
        if self.has_daily_volume:
            self.add_output_file(filename=DAILY_VOLUME_FILENAME)
        self.snapshot_filenames = self._add_snapshot_inputs(run, first, last)
        self.has_monthly_volume = bool(self.snapshot_filenames)
        self.restart_filenames = []
        try:
            restarts = run.find_stream_files(RESTART_STREAM)
        except ValueError:
            restarts = []
        for stream_file in restarts:
            # the restarts at the start of each year analyzed and the one
            # at the end of the last
            if (
                stream_file.month == 1
                and first.year <= stream_file.year <= last.year + 1
            ):
                filename = os.path.join(
                    'restarts', os.path.basename(stream_file.path)
                )
                self.add_input_file(filename=filename, target=stream_file.path)
                self.restart_filenames.append(filename)
        self.freezing_coefficients = None
        try:
            self.freezing_coefficients = [
                fortran_float(
                    run.namelist_option(
                        f'config_land_ice_cavity_freezing_temperature_coeff_'
                        f'{key}'
                    )
                )
                for key in ['0', 's', 'p', 'ps']
            ]
        except (KeyError, ValueError):
            # the namelist has no freezing coefficients under the ice
            pass
        self.add_output_file(filename=SNAPSHOTS_FILENAME)
        if self.has_monthly_volume:
            self.add_input_file(
                filename=TIDAL_MASK_FILENAME,
                target=run.input_filename('tidal_forcing_mask'),
            )
            self.add_output_file(filename=MONTHLY_VOLUME_FILENAME)
        self.min_thickness = fortran_float(
            run.namelist_option('config_drying_min_cell_height')
        )
        self.min_floating_fraction = fortran_float(
            run.namelist_option(
                'config_glc_ice_shelf_coupling_min_floating_fraction'
            )
        )
        # an E3SM run's densities are found from its jobs when the step runs
        self.ref_density = None
        self.land_ice_ocean_density = None
        if configured_run.kind != 'e3sm':
            self.ref_density, self.land_ice_ocean_density = [
                _standalone_option(run, option)
                for option, _ in DENSITY_OPTIONS
            ]
        self.frazil_overstated = configured_run.frazil_overstated
        self.has_restoring = False
        if _restores_tracers(run):
            self.add_input_file(
                filename=RESTORING_FILENAME,
                target=run.input_filename(RESTORING_STREAM),
            )
            self.has_restoring = True
        for filename in [
            TIME_SERIES_FILENAME,
            TIME_MEAN_FILENAME,
            MONTHLY_MAPS_FILENAME,
            DAILY_FILENAME,
            CENTERLINE_FILENAME,
            RUN_HEALTH_FILENAME,
        ]:
            self.add_output_file(filename=filename)
        self.landice_filenames = []
        self.landice_daily_filenames = []
        self.landice_restart_filenames = []
        self.landice_intervals: dict = dict(history=None, daily=None)
        self.densities = (0.0, 0.0)
        self.job_files = None
        self.log_dirs: list = []
        self.case_start = 0.0
        self.case_dir = None
        if configured_run.kind == 'e3sm':
            self._add_landice_inputs(configured_run, first.year, last.year)
            self._add_job_inputs(run)

    def _add_job_inputs(self, run):
        """Name the coupler's and the ocean's logs of each job, and link the
        ocean's namelist saved for a job, from which the records of the
        global statistics that each job wrote wrong at its start are
        found.  The logs are found when the step runs, since a job's logs
        are compressed when it ends."""
        case = run.case
        self.case_start = case.start_days
        self.case_dir = case.case_dir
        self.log_dirs = case.log_dirs
        self.job_files = dict(
            cpl=case.find_log_names('cpl'),
            ocn=case.find_log_names('ocn'),
            namelist=[],
        )
        pattern = os.path.join(case.run_dir, f'{OCEAN_NAMELIST}.*')
        for path in sorted(glob.glob(pattern)):
            job_id = os.path.basename(path)[len(OCEAN_NAMELIST) + 1 :]
            if job_id.isdigit():
                filename = os.path.join('jobs', os.path.basename(path))
                self.add_input_file(filename=filename, target=path)
                self.job_files['namelist'].append(filename)

    def _add_daily_inputs(self, stream_files, subdir, first, last):
        """Link the daily files in the months of the first and last
        monthly means"""
        filenames = []
        for stream_file in stream_files:
            if (
                (first.year, first.month)
                <= (stream_file.year, stream_file.month)
                <= (last.year, last.month)
            ):
                filename = os.path.join(
                    subdir, os.path.basename(stream_file.path)
                )
                self.add_input_file(filename=filename, target=stream_file.path)
                filenames.append(filename)
        return filenames

    def _add_snapshot_inputs(self, run, first, last):
        """Link the snapshots of layer thickness at the start of each month
        of the monthly means and of the month after, if the run has tidal
        forcing and wrote them"""
        if not _has_tidal_forcing(run):
            return []
        try:
            stream_files = run.find_stream_files(SNAPSHOT_STREAM)
        except ValueError:
            # the run's streams file has no snapshots
            return []
        after = (
            (last.year, last.month + 1)
            if last.month < 12
            else (last.year + 1, 1)
        )
        filenames = []
        for stream_file in stream_files:
            if (
                (first.year, first.month)
                <= (stream_file.year, stream_file.month)
                <= after
            ):
                filename = os.path.join(
                    'snapshots', os.path.basename(stream_file.path)
                )
                self.add_input_file(filename=filename, target=stream_file.path)
                filenames.append(filename)
        return filenames

    def _add_landice_inputs(self, configured_run, start_year, end_year):
        """Link MALI's initial condition and history, if it wrote any"""
        landice = E3smRun(configured_run.path, 'mali')
        streams = os.path.join(landice.case.run_dir, 'streams.landice')
        if not os.path.exists(streams):
            return
        start = month_start_days(start_year, 1)
        end = month_start_days(end_year + 1, 1)
        self.landice_intervals['history'] = get_filename_interval(
            landice, LANDICE_STREAM
        )
        # the files that may hold records in the years, by their names
        stream_files = [
            stream_file
            for stream_file in landice.find_stream_files(LANDICE_STREAM)
            if _may_hold(
                stream_file.path,
                self.landice_intervals['history'],
                start,
                end,
            )
        ]
        if not stream_files:
            return
        # a run that continues from another reads that run's initial
        # condition, which holds MALI's mesh and bed
        base = configured_run
        while base.continues is not None:
            base = base.continues
        initial = E3smRun(base.path, 'mali')
        self.add_input_file(
            filename=LANDICE_INIT_FILENAME,
            target=initial.initial_condition,
        )
        for stream_file in stream_files:
            filename = os.path.join(
                'landice', os.path.basename(stream_file.path)
            )
            self.add_input_file(filename=filename, target=stream_file.path)
            self.landice_filenames.append(filename)
        try:
            daily_files = landice.find_stream_files(LANDICE_DAILY_STREAM)
            self.landice_intervals['daily'] = get_filename_interval(
                landice, LANDICE_DAILY_STREAM
            )
        except ValueError:
            # MALI's streams file has no daily output
            daily_files = []
        for stream_file in daily_files:
            # with the record at the start of the year after, which is
            # MALI's at the end of the last year
            if _may_hold(
                stream_file.path,
                self.landice_intervals['daily'],
                start,
                end + _ONE_SECOND,
            ):
                filename = os.path.join(
                    'landice_daily', os.path.basename(stream_file.path)
                )
                self.add_input_file(filename=filename, target=stream_file.path)
                self.landice_daily_filenames.append(filename)
        # MALI's restarts hold its state at the start of each year, which
        # its history may lack where a segment starts
        try:
            restart_files = landice.find_stream_files(RESTART_STREAM)
        except ValueError:
            restart_files = []
        for stream_file in restart_files:
            if (
                stream_file.month == 1
                and start_year <= stream_file.year <= end_year + 1
            ):
                filename = os.path.join(
                    'landice_restarts', os.path.basename(stream_file.path)
                )
                self.add_input_file(filename=filename, target=stream_file.path)
                self.landice_restart_filenames.append(filename)
        self.densities = (
            fortran_float(landice.namelist_option('config_ice_density')),
            fortran_float(landice.namelist_option('config_ocean_density')),
        )
        self.add_output_file(filename=LANDICE_FILENAME)

    def setup(self):
        """
        Set the processes the years are reduced in from the config
        """
        self.cpus_per_task = self.config.getint(
            'misomip_analysis', 'diagnostics_cpus_per_task'
        )

    def constrain_resources(self, available_resources):
        """
        Constrain the processes the years are reduced in to the cores
        available
        """
        self.cpus_per_task = self.config.getint(
            'misomip_analysis', 'diagnostics_cpus_per_task'
        )
        super().constrain_resources(available_resources)

    def run(self):
        """
        Compute the diagnostics
        """
        config = self.config
        section = config['misomip_analysis']
        logger = self.logger
        ds_restoring = None
        if self.has_restoring:
            ds_restoring = xr.open_dataset(
                RESTORING_FILENAME, decode_times=False
            )
        source_max_salinity = get_source_max_salinity(
            read_initial_condition(), ds_restoring
        )
        jobs = []
        if self.job_files is not None:
            jobs = read_jobs(self._job_logs('cpl'), self.case_start)
            self._find_densities(jobs)
        options = dict(
            deep_draft=section.getfloat('deep_draft'),
            restoring_x=section.getfloat('restoring_x'),
            overturning_dx=section.getfloat('overturning_dx'),
            overturning_dz=section.getfloat('overturning_dz'),
            bottom_slab_thickness=section.getfloat('bottom_slab_thickness'),
            section_y=section.getfloat('section_y'),
            min_thickness=self.min_thickness,
            min_floating_fraction=self.min_floating_fraction,
            ref_density=self.ref_density,
            land_ice_ocean_density=self.land_ice_ocean_density,
            source_max_salinity=source_max_salinity,
            spike_speed=section.getfloat('spike_speed'),
            salt_near_distance=section.getfloat('salt_near_distance'),
            ice_front_x=section.getfloat('ice_front_x'),
            densities=list(self.densities),
            freezing_coefficients=self.freezing_coefficients,
            has_daily_volume=self.has_daily_volume,
            has_monthly_volume=self.has_monthly_volume,
            has_restoring=self.has_restoring,
        )
        years = self._year_inputs(
            options,
            self._startup_record_days(),
            self._landice_years(section.get('cache_dir'), jobs),
        )
        results = self._reduce_years(years, section.get('cache_dir'))
        messages = []
        for _, year_messages in results:
            for message in year_messages:
                if message not in messages:
                    messages.append(message)
        for message in messages:
            logger.info(message)
        reduced = [datasets for datasets, _ in results]

        write_netcdf(_concat_years(reduced, 'series'), TIME_SERIES_FILENAME)
        write_netcdf(_concat_years(reduced, 'maps'), MONTHLY_MAPS_FILENAME)
        write_netcdf(self._time_mean(options), TIME_MEAN_FILENAME)

        if self.daily_filenames:
            ds_daily = _concat_years(reduced, 'daily')
            _, unique = np.unique(
                ds_daily.daysSinceStartOfSim, return_index=True
            )
            write_netcdf(ds_daily.isel(Time=unique), DAILY_FILENAME)
        else:
            write_netcdf(xr.Dataset(), DAILY_FILENAME)

        if self.daily_mean_filenames:
            write_netcdf(
                _concat_years(reduced, 'daily_exchange'),
                DAILY_EXCHANGE_FILENAME,
            )
            write_netcdf(_assemble_daily_melt(reduced), DAILY_MELT_FILENAME)

        if self.has_daily_volume:
            write_netcdf(
                _assemble_daily_volume(reduced), DAILY_VOLUME_FILENAME
            )

        if self.has_monthly_volume:
            ds_volume = _concat_years(reduced, 'monthly_volume')
            write_netcdf(ds_volume, MONTHLY_VOLUME_FILENAME)

        if self.landice_filenames:
            write_netcdf(_assemble_landice(reduced), LANDICE_FILENAME)

        if self.has_peak_speed:
            write_netcdf(_assemble_peak_speed(reduced), PEAK_SPEED_FILENAME)

        write_netcdf(_assemble_centerline(reduced), CENTERLINE_FILENAME)

        write_netcdf(_assemble_snapshots(reduced), SNAPSHOTS_FILENAME)

        ds_health = _assemble_run_health(reduced)
        ds_health.attrs.update(
            source_max_salinity=source_max_salinity,
            spike_speed=options['spike_speed'],
            salt_near_distance=options['salt_near_distance'],
            ice_front_x=options['ice_front_x'],
            min_thickness=self.min_thickness,
            land_ice_ocean_density=self.land_ice_ocean_density,
            has_custom=int(bool(self.custom_filenames)),
        )
        write_netcdf(ds_health, RUN_HEALTH_FILENAME)

    def _job_logs(self, component):
        """The paths to a component's logs of each job, plain or
        compressed, for an E3SM run"""
        if self.job_files is None:
            raise ValueError('Only an E3SM run has logs.')
        return resolve_logs(self.log_dirs, self.job_files[component])

    def _analyzed_period(self):
        """The start and end of the months analyzed, in days since
        0001-01-01"""
        first = _file_year_month(self.monthly_filenames[0])
        last = _file_year_month(self.monthly_filenames[-1])
        start = month_start_days(*first)
        end = (
            month_start_days(last[0], last[1] + 1)
            if last[1] < 12
            else month_start_days(last[0] + 1, 1)
        )
        return start, end

    def _find_densities(self, jobs):
        """
        Find the reference density and the density of seawater for land
        ice's flotation that the jobs in the months analyzed ran with: each
        from the namelist saved for a job, or, where it has no such option,
        from the Physical Constants Dictionary at the commit of the job's
        build.  A job without a saved namelist is taken to have run with
        the case's current namelist.
        """
        start, end = self._analyzed_period()
        job_ids = [
            job.job_id for job in jobs if job.start < end and job.end > start
        ]
        assert self.job_files is not None
        saved = {
            os.path.basename(filename)[len(OCEAN_NAMELIST) + 1 :]: filename
            for filename in self.job_files['namelist']
        }
        case = E3smCase(self.case_dir)
        case_namelist = os.path.join(case.run_dir, OCEAN_NAMELIST)
        values = []
        for option, pcd_name in DENSITY_OPTIONS:
            found = job_namelist_value(
                option, pcd_name, case, job_ids, saved, case_namelist
            )
            self.logger.info(describe_namelist_value(option, found))
            values.append(found.value)
        self.ref_density, self.land_ice_ocean_density = values

    def _startup_record_days(self):
        """The times of the records of the daily global statistics that a
        job wrote wrong or erased at its start, from the jobs' logs"""
        if self.job_files is None:
            return []
        start, end = self._analyzed_period()
        jobs = read_jobs(self._job_logs('cpl'), self.case_start)
        check_jobs_cover(jobs, start, end)
        modes = read_clobber_modes(self._job_logs('ocn'), DAILY_STREAM)
        writes_on_startup = dict()
        for filename in self.job_files['namelist']:
            value = read_namelist_flag(filename, STATS_STARTUP_OPTION)
            if value is not None:
                writes_on_startup[filename.split(f'{OCEAN_NAMELIST}.')[-1]] = (
                    value
                )
        days = startup_record_days(
            jobs,
            modes,
            writes_on_startup,
            DAILY_STREAM,
            start=start,
            end=end,
        )
        self.logger.info(
            f'{len(days)} job starts in the period, from {len(jobs)} jobs, '
            f'have the fluxes of the daily global statistics wrong or '
            f'missing.'
        )
        return days

    def _landice_years(self, cache_dir, jobs):
        """MALI's history and daily output of each year, and its daily output
        at the end of the last, by the times of their records, each time
        once"""
        if not self.landice_filenames:
            return dict()
        history, resolved = select_records(
            self.landice_filenames, self.landice_intervals['history'], jobs
        )
        daily, resolved_daily = select_records(
            self.landice_daily_filenames, self.landice_intervals['daily'], jobs
        )
        self.logger.info(
            f"{resolved} times in MALI's history and {resolved_daily} in its "
            f'daily output had more than one record, each resolved to the '
            f'record of the job that last ran up to it.'
        )
        if cache_dir:
            subset_dir = os.path.join(cache_dir, 'landice_subsets')
        else:
            subset_dir = os.path.abspath('landice_subsets')
        years = sorted(
            {_file_year_month(name)[0] for name in self.monthly_filenames}
        )
        by_year = dict()
        for year in years:
            start = month_start_days(year, 1)
            end = month_start_days(year + 1, 1)
            context = []
            if year == years[-1]:
                context = subset_files(
                    records_between(daily, end, end + _ONE_SECOND),
                    subset_dir,
                )
            by_year[year] = dict(
                landice=subset_files(
                    records_between(history, start, end), subset_dir
                ),
                landice_daily=subset_files(
                    records_between(daily, start, end), subset_dir
                ),
                landice_daily_context=context,
            )
        return by_year

    def _year_inputs(self, options, startup_days, landice_years):
        """The inputs from which each year of the run is reduced, with the
        job starts in each year whose daily global statistics are left
        out and MALI's records in it"""
        step_dir = os.getcwd()
        by_year: dict = dict()
        for filename in self.monthly_filenames:
            year, _ = _file_year_month(filename)
            by_year.setdefault(year, []).append(filename)
        daily = [
            (_file_year_month(name), name) for name in self.daily_filenames
        ]
        means = [
            (_file_year_month(name), name)
            for name in self.daily_mean_filenames
        ]
        snapshots = [
            (_file_year_month(name), name) for name in self.snapshot_filenames
        ]
        custom = [
            (_file_year_month(name), name) for name in self.custom_filenames
        ]
        restarts = [
            (_file_year_month(name), name) for name in self.restart_filenames
        ]
        landice_restarts = [
            (_file_year_month(name), name)
            for name in self.landice_restart_filenames
        ]
        last_year = max(by_year)
        years = []
        for year, monthly in by_year.items():
            before = (year - 1, 12)
            after = (year + 1, 1)
            landice = landice_years.get(
                year,
                dict(landice=[], landice_daily=[], landice_daily_context=[]),
            )
            years.append(
                YearInputs(
                    year=year,
                    monthly=monthly,
                    daily=[name for (y, _), name in daily if y == year],
                    # the volumes at the ends of the year's first and last
                    # days are in the months before and after it
                    daily_context=[
                        name
                        for month, name in daily
                        if month in (before, after)
                    ],
                    daily_means=[name for (y, _), name in means if y == year],
                    snapshots=[
                        name
                        for month, name in snapshots
                        if (year, 1) <= month <= after
                    ],
                    landice=landice['landice'],
                    custom=[name for (y, _), name in custom if y == year],
                    landice_daily=landice['landice_daily'],
                    # the restart at the start of the year and, for the
                    # last, the one at its end
                    restarts=[
                        name
                        for (y, _), name in restarts
                        if y == year or (year == last_year and y == year + 1)
                    ],
                    landice_restarts=[
                        name
                        for (y, _), name in landice_restarts
                        if y == year or (year == last_year and y == year + 1)
                    ],
                    # the daily means of the last month before the year,
                    # with the day that ends at its start
                    daily_means_context=[
                        name for month, name in means if month == before
                    ],
                    landice_daily_context=landice['landice_daily_context'],
                    step_dir=step_dir,
                    # only the year's own job starts, so that a new one
                    # changes only its year's key in the cache
                    options=dict(
                        options,
                        startup_record_days=[
                            day
                            for day in startup_days
                            if month_start_days(year, 1)
                            <= day
                            <= month_start_days(year + 1, 1)
                        ],
                    ),
                )
            )
        return years

    def _reduce_years(self, years, cache_dir):
        """
        Reduce each year, from the cache where it holds the year reduced
        with the same key, and otherwise in parallel processes, caching it
        """
        logger = self.logger
        results: list = [None] * len(years)
        keys: list = []
        run_cache = None
        if cache_dir:
            run_dir = os.path.dirname(
                os.path.realpath(self.monthly_filenames[0])
            )
            run_key = hashlib.sha256(run_dir.encode()).hexdigest()[:12]
            run_name = os.path.basename(os.path.dirname(run_dir))
            run_cache = os.path.join(cache_dir, f'{run_name}_{run_key}')
        for index, inputs in enumerate(years):
            if run_cache is None:
                keys.append(None)
                continue
            key = get_cache_key(_year_files(inputs), inputs.options)
            keys.append(key)
            cached = read_cached_year(
                os.path.join(run_cache, f'year_{inputs.year:04d}'), key
            )
            if cached is not None:
                results[index] = (cached, [])
        todo = [
            index for index, result in enumerate(results) if result is None
        ]
        if run_cache is not None:
            logger.info(
                f'{len(years) - len(todo)} of {len(years)} years from the '
                f'cache in {run_cache}'
            )
        logger.info(
            f'reducing {len(todo)} years in up to {self.cpus_per_task} '
            f'processes'
        )
        reduced = map_years(
            reduce_year, [years[index] for index in todo], self.cpus_per_task
        )
        for index, result in zip(todo, reduced, strict=True):
            results[index] = result
            if run_cache is not None:
                write_cached_year(
                    os.path.join(run_cache, f'year_{years[index].year:04d}'),
                    keys[index],
                    result[0],
                )
        return results

    def _time_mean(self, options):
        """The time means over the months at the end of the run"""
        section = self.config['misomip_analysis']
        count = min(
            get_mean_months(self.config, self.experiment),
            len(self.monthly_filenames),
        )
        ds_init = read_initial_condition()
        ds_end = read_time_series(
            self.monthly_filenames[-count:],
            MONTHLY_MEAN_FIELDS,
            prefix=MONTHLY_PREFIX,
            check=below_seafloor_check(ds_init),
        )
        ds_end = _add_bottom_values(ds_end, ds_init)
        geometry = _geometry(ds_end, ds_init)
        ds_end = _add_wet_columns(
            ds_end, ds_init, geometry, options['min_thickness']
        )
        ds_mean = _time_mean(
            ds_end,
            ds_init,
            geometry,
            draft_bin_width=section.getfloat('draft_bin_width'),
            dx=options['overturning_dx'],
            dz=options['overturning_dz'],
        )
        ds_mean.attrs['first_month'] = _start_date(ds_end, 0)
        ds_mean.attrs['last_month'] = _start_date(ds_end, -1)
        ds_mean.attrs['month_count'] = count
        return ds_mean


@dataclass
class YearInputs:
    """
    The files and options from which one year of a run is reduced

    Attributes
    ----------
    year : int
        The year

    monthly : list of str
        The year's monthly means

    daily : list of str
        The year's daily global statistics

    daily_context : list of str
        The daily global statistics of the months before and after the
        year, which hold the volume at the ends of its first and last days

    daily_means : list of str
        The year's daily means

    snapshots : list of str
        The snapshots of layer thickness from the start of the year to the
        start of the next

    landice : list of str
        MALI's history in the year

    custom : list of str
        The ocean's daily maxima of kinetic energy in the year

    landice_daily : list of str
        MALI's daily output in the year

    restarts : list of str
        The ocean's restarts at the start of the year and, for the last
        year, at its end

    daily_means_context : list of str
        The ocean's daily means in the month before the year

    landice_restarts : list of str
        MALI's restarts at the start of the year and, for the last year, at
        its end

    landice_daily_context : list of str
        For the last year, MALI's daily output with its record at the end
        of the year

    step_dir : str
        The diagnostics step's directory, which the files are relative to

    options : dict
        The config and namelist options the year is reduced with
    """

    year: int
    monthly: list
    daily: list
    daily_context: list
    daily_means: list
    snapshots: list
    landice: list
    custom: list
    landice_daily: list
    restarts: list
    daily_means_context: list
    landice_restarts: list
    landice_daily_context: list
    step_dir: str
    options: dict


def reduce_year(inputs):
    """
    Reduce one year of a run to its monthly time series and maps, its daily
    global statistics, exchange and volume budget, its monthly volume
    budget and the ice sheet in each of MALI's records

    Each file is read once.  The values of each month, day and record
    depend only on that month, day or record, so the years concatenated
    are the run's values, except for what spans years, which
    :py:class:`RunDiagnostics` assembles.

    Parameters
    ----------
    inputs : YearInputs
        The year's files and options

    Returns
    -------
    datasets : dict of str to xarray.Dataset
        The year's reduced values

    messages : list of str
        Notes on fields the year lacks, for the step's log
    """
    options = inputs.options
    step_dir = inputs.step_dir

    def paths(filenames):
        return [os.path.join(step_dir, name) for name in filenames]

    ds_init = read_initial_condition(prefix=os.path.join(step_dir, ''))
    datasets = dict()
    messages: list = []

    ds = read_time_series(
        paths(inputs.monthly),
        MONTHLY_MEAN_FIELDS,
        prefix=MONTHLY_PREFIX,
        check=below_seafloor_check(ds_init),
    )
    ds = _add_bottom_values(ds, ds_init)
    geometry = _geometry(ds, ds_init)
    ds = _add_wet_columns(ds, ds_init, geometry, options['min_thickness'])
    datasets['series'] = _monthly_series(ds, ds_init, geometry, options)
    datasets['maps'] = _add_time(_monthly_maps(ds), ds)
    cells = get_centerline_cells(ds_init, options['section_y'])
    datasets['centerline'] = _centerline(ds, cells)
    states = _year_states(inputs, ds_init, paths)
    datasets['snapshots'] = _snapshots(inputs, ds_init, states, cells, paths)
    datasets['salt_excess'] = _add_time(
        compute_salt_excess(
            ds,
            ds_init,
            options['source_max_salinity'],
            options['salt_near_distance'],
            options['ice_front_x'],
        ),
        ds,
    )
    datasets['dry_cells'] = _dry_cells(states, ds_init, options)

    ds_stats = None
    if inputs.daily:
        ds_stats = read_time_series(paths(inputs.daily), DAILY_STATS_FIELDS)
        ds_stats = _leave_out_startup_records(
            ds_stats, options['startup_record_days'], messages
        )
        fields = [field for field in DAILY_FIELDS if field in ds_stats]
        ds_daily = ds_stats[fields + ['daysSinceStartOfSim']]
        _, unique = np.unique(ds_daily.daysSinceStartOfSim, return_index=True)
        datasets['daily'] = ds_daily.isel(Time=unique)
        if 'normalVelocityMax' in ds_stats and 'normalVelocityMin' in ds_stats:
            datasets['edge_speed'] = _edge_speed(ds_stats)

    if inputs.custom:
        ds_custom = read_time_series(paths(inputs.custom), CUSTOM_FIELDS)
        _check_daily_maxima(ds_custom)
        datasets['cell_speed'] = _cell_speed(ds_custom)
        datasets['spikes'] = compute_spike_cells(
            ds_custom.timeCustom_max_kineticEnergyCell,
            _day_starts(ds_custom),
            options['spike_speed'],
            ds_init,
        )

    snapshot_volumes = None
    if options['has_monthly_volume']:
        snapshot_volumes = _snapshot_volumes(
            ds_init,
            paths(inputs.snapshots),
            os.path.join(step_dir, TIDAL_MASK_FILENAME),
            states,
        )

    restoring = None
    if snapshot_volumes is not None and options['has_restoring']:
        restoring = _restoring_cells(
            os.path.join(step_dir, RESTORING_FILENAME)
        )

    if inputs.daily_means:
        # a file a month, each one chunk, so that the 3D daily means of the
        # first months are not filled out for every day
        ds_means = read_time_series(
            paths(inputs.daily_means),
            DAILY_MEAN_FIELDS,
            prefix=DAILY_MEANS_PREFIX,
            chunk=True,
        )
        datasets['daily_exchange'] = _daily_exchange(
            ds_init, ds_means, options['min_floating_fraction'], messages
        ).load()
        if 'landIceFreshwaterFlux' in ds_means:
            datasets['daily_melt'] = _daily_melt(ds_means, ds_init)
        if options['has_daily_volume'] and ds_stats is not None:
            ds_volumes = ds_stats[['xtime', 'volumeCellGlobal']]
            if inputs.daily_context:
                # the day before gives the volume at the year's start
                ds_context = read_time_series(
                    paths(inputs.daily_context), ['xtime', 'volumeCellGlobal']
                )
                ds_volumes = xr.concat(
                    [ds_context, ds_volumes], dim='Time', data_vars='minimal'
                )
            datasets['daily_volume'] = _daily_volume(
                ds_init,
                ds_means,
                ds_volumes,
                snapshot_volumes,
                options,
                messages,
                restoring,
                _land_ice_mask(states),
            ).load()

    if snapshot_volumes is not None:
        datasets['monthly_volume'] = _monthly_volume(
            ds,
            ds_init,
            snapshot_volumes,
            options['ref_density'],
            messages,
            restoring,
            _land_ice_mask(states),
        )

    if inputs.landice:
        init_filename = os.path.join(step_dir, LANDICE_INIT_FILENAME)
        ds_history = read_time_series(paths(inputs.landice), LANDICE_FIELDS)
        datasets['landice'] = _landice(
            ds_history,
            init_filename,
            options['densities'],
            options['section_y'],
        )
        ds_states = _landice_states(
            ds_history,
            paths(inputs.landice_restarts),
            init_filename,
            options['densities'],
        )
        datasets['landice_snapshots'] = _landice_snapshots(
            ds_states,
            paths(inputs.landice_daily + inputs.landice_daily_context),
        )
        datasets['landice_gl'] = _landice_grounding_lines(
            ds_states, init_filename, options['densities']
        )
        row = get_landice_row(init_filename, options['section_y'])
        datasets['landice_centerline'] = _landice_centerline(ds_states, row)
        if inputs.landice_daily:
            datasets['landice_applied'] = _landice_applied(
                paths(inputs.landice_daily), row
            )
    return datasets, messages


#: The fields of the daily global statistics the diagnostics read
DAILY_STATS_FIELDS = DAILY_FIELDS + [
    'daysSinceStartOfSim',
    'xtime',
    'normalVelocityMax',
    'normalVelocityMin',
]

#: The daily maxima of kinetic energy at cell centers, and the start and
#: end of each day
CUSTOM_FIELDS = [
    'xtime_startCustom',
    'xtime_endCustom',
    'timeCustom_max_kineticEnergyCell',
]


def _monthly_series(ds, ds_init, geometry, options):
    """The time series of each month"""
    ds_series = _time_series(
        ds,
        ds_init,
        geometry,
        deep_draft=options['deep_draft'],
        min_thickness=options['min_thickness'],
        min_floating_fraction=options['min_floating_fraction'],
        restoring_x=options['restoring_x'],
        ref_density=options['ref_density'],
    )
    strengths = _streamfunction_strengths(
        ds,
        ds_init,
        geometry,
        dx=options['overturning_dx'],
        dz=options['overturning_dz'],
        restoring_x=options['restoring_x'],
        bottom_slab=options['bottom_slab_thickness'],
    )
    ds_series = xr.merge([ds_series, strengths])
    ds_series['openOceanSshOffset'] = (
        ds_series.openOceanSshResidual
        - ds_series.openOceanBottomGeostrophicSsh
    )
    ds_series.openOceanSshOffset.attrs = dict(
        long_name=(
            "the open ocean's mean residual SSH less the geostrophic "
            'height of its bottom flow'
        ),
        units='m',
    )
    return _add_time(ds_series, ds)


def _landice(ds, init_filename, densities, section_y):
    """
    Compute the ice sheet's volume, volume above flotation, grounded area
    and grounding line from MALI's thickness and bed
    """
    ds_mesh = xr.open_dataset(init_filename, decode_times=False)
    if 'Time' in ds_mesh.dims:
        ds_mesh = ds_mesh.isel(Time=0)
    thickness = ds.thickness
    ice_density, ocean_density = densities
    bed = ds_mesh.bedTopography
    ds_landice = compute_volume_and_area(
        thickness, bed, ds_mesh.areaCell, ice_density, ocean_density
    )
    haf = thickness_above_flotation(thickness, bed, ice_density, ocean_density)
    ds_landice['xGL'] = grounding_line_on_row(haf, ds_mesh, y=section_y)
    ds_landice.xGL.attrs = dict(
        long_name=f'grounding line along y = {section_y:g} m', units='m'
    )
    ds_landice['daysSinceStart'] = ds.daysSinceStart
    ds_landice['daysSince0001'] = (
        'Time',
        xtime_to_days(ds.xtime.values),
    )
    ds_landice.daysSince0001.attrs = dict(
        long_name='time of the record', units='days since 0001-01-01'
    )
    for label, t_index in [('First', 0), ('Last', -1)]:
        x_gl, y_gl = grounding_line_points(haf.isel(Time=t_index), ds_mesh)
        ds_landice[f'xGroundingLine{label}'] = (
            f'nPointsGroundingLine{label}',
            np.asarray(x_gl),
        )
        ds_landice[f'yGroundingLine{label}'] = (
            f'nPointsGroundingLine{label}',
            np.asarray(y_gl),
        )
    return ds_landice.load()


def _daily_exchange(ds_init, ds, min_floating_fraction, messages):
    """
    Compute the ocean's daily melt and the net flux it sends to the
    land-ice model from its daily means
    """
    ds_exchange = xr.Dataset()
    # the start is the first sample, which the compute interval puts
    # after the start of the day
    ds_exchange['dayStart'] = (
        'Time',
        np.floor(xtime_to_days(ds.xtime_startDaily.values)),
    )
    ds_exchange['dayEnd'] = (
        'Time',
        xtime_to_days(ds.xtime_endDaily.values),
    )
    for name in ['dayStart', 'dayEnd']:
        ds_exchange[name].attrs = dict(
            long_name=f'{name[3:].lower()} of the day',
            units='days since 0001-01-01',
        )
    if 'landIceFreshwaterFlux' not in ds:
        messages.append(
            "The ocean's daily means have no landIceFreshwaterFlux, so "
            'the daily exchange is not computed.'
        )
        return ds_exchange
    fields = [
        name
        for name in [
            'landIceFreshwaterFlux',
            'frazilIceFreshwaterFlux',
            'landIceFreshwaterFluxNotSentToGlc',
            'landIceFraction',
            'landIceGlcFloatingFraction',
        ]
        if name in ds
    ]
    ds = ds[fields]
    area = ds_init.areaCell
    ds_exchange['totalMeltFlux'] = (ds.landIceFreshwaterFlux * area).sum(
        dim='nCells'
    )
    ds_exchange.totalMeltFlux.attrs = dict(
        long_name='total melt flux', units='kg s-1'
    )
    if (
        'landIceFreshwaterFluxNotSentToGlc' not in ds
        and 'landIceGlcFloatingFraction' not in ds
    ):
        messages.append(
            "The ocean's daily means have neither "
            'landIceFreshwaterFluxNotSentToGlc nor '
            'landIceGlcFloatingFraction, so the daily flux sent to the '
            'land-ice model is not computed.'
        )
        return ds_exchange
    land_ice_fraction = ds_init.landIceFraction
    if 'landIceFraction' in ds:
        land_ice_fraction = ds.landIceFraction
    coupled = ds_init.landIceFloatingFraction
    if 'landIceGlcFloatingFraction' in ds:
        coupled = ds.landIceGlcFloatingFraction
    return xr.merge(
        [
            ds_exchange,
            compute_flux_sent_to_land_ice(
                area,
                ds,
                land_ice_fraction,
                coupled,
                min_floating_fraction,
            ),
        ]
    )


def _daily_volume(
    ds_init,
    ds_means,
    ds_stats,
    snapshot_volumes,
    options,
    messages,
    restoring=None,
    land_ice_mask=None,
):
    """
    Compute the ocean's daily volume budget from its daily global
    statistics and daily means, with the volumes of the snapshots where the
    statistics have none
    """
    _check_record_seconds(ds_means, 'Daily', messages)
    missing = [name for name in DAILY_VOLUME_FIELDS if name not in ds_means]
    if missing:
        messages.append(
            f"The ocean's daily means have no {', '.join(missing)}, so "
            f'there is no daily volume budget.'
        )
    elif land_ice_mask is None or snapshot_volumes is None:
        messages.append(
            'Without landIceMask or the tidally forced cells, daily frazil '
            'is not split by region.'
        )
    snapshot_days = None
    snapshot_totals = None
    interior = None
    if snapshot_volumes is not None:
        interior, snapshot_days, volumes = snapshot_volumes
        snapshot_totals = volumes.sum(axis=1)
    return compute_daily_volume_budget(
        ds_means,
        ds_stats,
        ds_init,
        options['ref_density'],
        snapshot_days=snapshot_days,
        snapshot_volumes=snapshot_totals,
        interior=interior,
        restoring=restoring,
        land_ice_mask=land_ice_mask,
    )


def _snapshot_volumes(ds_init, snapshot_filenames, mask_filename, states=()):
    """
    The cells outside the tidally forced ones, and the days (since
    0001-01-01) of the initial condition and of each snapshot of layer
    thickness with the volumes (m3) of those cells and of the forced ones
    then

    A state from a restart gives the volumes at its time where no snapshot
    does, as at the start of a run that continues another from its restart.
    """
    ds_mask = _open_without_time(mask_filename)
    interior = ds_mask.tidalInputMask.values == 0
    area = ds_init.areaCell.values
    days = []
    volumes = []
    if 'xtime' in ds_init:
        start = ds_init.xtime.values.item()
    else:
        # an initial condition without a time is at the start of year 1
        start = '0001-01-01_00:00:00'
    days.append(xtime_to_days(start))
    volumes.append(_region_volumes(ds_init.layerThickness, area, interior))
    for filename in snapshot_filenames:
        with xr.open_dataset(filename, decode_times=False) as ds_snapshot:
            for t_index in range(ds_snapshot.sizes['Time']):
                ds_one = ds_snapshot.isel(Time=t_index)
                days.append(xtime_to_days(ds_one.xtime.values.item()))
                volumes.append(
                    _region_volumes(ds_one.layerThickness, area, interior)
                )
    seconds = set(np.round(86400.0 * np.array(days)))
    for state in states:
        day = xtime_to_days(state.xtime.values.item())
        if np.round(86400.0 * day) in seconds:
            continue
        days.append(day)
        volumes.append(_region_volumes(state.layerThickness, area, interior))
    return interior, np.array(days), np.array(volumes)


def _land_ice_mask(states):
    """
    The land-ice mask of the year's first state, from the restart at its
    start or the initial condition, or None if it has none: the mask is
    fixed during a run, and frazil counts a column as under land ice where
    it is 1
    """
    for state in sorted(states, key=_file_days):
        if 'landIceMask' in state:
            mask = state.landIceMask
            if 'Time' in mask.dims:
                mask = mask.isel(Time=0)
            return mask.values
    return None


def _monthly_volume(
    ds,
    ds_init,
    snapshot_volumes,
    ref_density,
    messages,
    restoring=None,
    land_ice_mask=None,
):
    """
    Compute the volume budgets of the tidally forced cells and of the cells
    outside them each month, from the snapshots of layer thickness and the
    monthly means
    """
    interior, days, volumes = snapshot_volumes
    _check_record_seconds(ds, 'Monthly', messages)
    if land_ice_mask is None and 'frazilLayerThicknessTendency' in ds:
        messages.append(
            'No restart at the start of the year or initial condition has '
            'landIceMask, so frazil is not split by region.'
        )
    missing = [
        name
        for name in [
            'normalLayerThicknessFlux',
            'landIceFreshwaterFlux',
            'frazilLayerThicknessTendency',
        ]
        if name not in ds
    ]
    if missing:
        messages.append(
            f"The ocean's monthly means have no {', '.join(missing)}, "
            f'so the monthly volume budget leaves out the terms that '
            f'need them.'
        )
    return compute_monthly_volume_budget(
        ds,
        days,
        volumes[:, 0],
        volumes[:, 1],
        ds_init,
        interior,
        ref_density,
        restoring,
        land_ice_mask,
    )


def _record_seconds(ds_means, period):
    """
    The seconds each record of time means covers, from its start to its
    end: at the start of a job, the means leave out its first time step
    """
    start = xtime_to_days(ds_means[f'xtime_start{period}'].values)
    end = xtime_to_days(ds_means[f'xtime_end{period}'].values)
    return np.round(86400.0 * (end - start))


def _check_record_seconds(ds_means, period, messages):
    """
    Note the records of time means that start after their day or month
    does, as at the start of a job, and any whose time does not match its
    count of time steps
    """
    seconds = _record_seconds(ds_means, period)
    starts = [
        value.decode() if isinstance(value, bytes) else str(value)
        for value in np.atleast_1d(ds_means[f'xtime_start{period}'].values)
    ]
    late = [
        start.strip()[:10]
        for start in starts
        if not start.strip().endswith('00:00:00')
    ]
    if late:
        messages.append(
            f'The {period.lower()} means of {", ".join(late)} start after '
            f'midnight, leaving out the first time step of a job, so those '
            f'records cover less time.'
        )
    counter = f'time{period}_counter'
    if counter not in ds_means:
        return
    steps = seconds / ds_means[counter].values
    if not np.allclose(steps, steps[0]):
        values = ', '.join(f'{step:g}' for step in np.unique(steps))
        messages.append(
            f"The {period.lower()} means' time over their count of time "
            f'steps varies: {values} s.'
        )


def _restoring_cells(filename):
    """Whether the interior restoring acts on each cell's temperature or
    salinity at any level"""
    ds = _open_without_time(filename)
    restored = None
    for name in [
        'temperatureInteriorRestoringRate',
        'salinityInteriorRestoringRate',
    ]:
        if name not in ds:
            continue
        rate = ds[name]
        others = [dim for dim in rate.dims if dim != 'nCells']
        cells = (rate > 0.0).any(dim=others).values
        restored = cells if restored is None else restored | cells
    return restored


def _year_files(inputs):
    """Every file a year is reduced from"""
    step_dir = inputs.step_dir
    names = (
        [INIT_FILENAME, MESH_FILENAME]
        + inputs.monthly
        + inputs.daily
        + inputs.daily_context
        + inputs.daily_means
        + inputs.snapshots
        + inputs.landice
        + inputs.custom
        + inputs.landice_daily
        + inputs.restarts
        + inputs.daily_means_context
        + inputs.landice_restarts
        + inputs.landice_daily_context
    )
    if inputs.options['has_monthly_volume']:
        names.append(TIDAL_MASK_FILENAME)
        if inputs.options['has_restoring']:
            names.append(RESTORING_FILENAME)
    if inputs.landice:
        names.append(LANDICE_INIT_FILENAME)
    return [os.path.join(step_dir, name) for name in names]


def _file_year_month(filename):
    """The year and month of a file from the date in its name"""
    date = os.path.basename(filename).split('.')[-2]
    return int(date[0:4]), int(date[5:7])


#: How long after the coupler's last stamp a job may still write a file as
#: it ends
JOB_END_GRACE = timedelta(hours=1)

#: The date and optional seconds of the day at the end of an MPAS file name
_NAME_DATE = re.compile(r'\.(\d{4,})-(\d\d)-(\d\d)(?:_(\d{5}))?\.nc$')

#: The tolerance (days) on times of records, a tenth of a second
_DAY_TOLERANCE = 1e-6

#: One second, in days
_ONE_SECOND = 1.0 / 86400.0


@dataclass
class StreamRecords:
    """
    The records of one file of one of MALI's streams that the analysis
    keeps

    Attributes
    ----------
    path : str
        The file

    start, end : float
        The times its name and its stream's ``filename_interval`` give for
        its records, in days since 0001-01-01, from ``start`` up to but not
        including ``end``, which is infinite if the interval is unknown

    days : numpy.ndarray or None
        The times of its records, if they were read

    kept : numpy.ndarray or None
        The indices of the records kept, if their times were read
    """

    path: str
    start: float
    end: float
    days: Optional[np.ndarray] = None
    kept: Optional[np.ndarray] = None


def get_filename_interval(run, stream_name):
    """
    Get the ``filename_interval`` of one of a model's streams

    Parameters
    ----------
    run : polaris.e3sm.analysis.runs.E3smRun
        The model's run

    stream_name : str
        The stream

    Returns
    -------
    interval : str or None
        The interval, or None if the stream gives none
    """
    stream = get_stream(run.case.read_streams(run.model), stream_name)
    return stream.attrib.get('filename_interval')


def file_span(filename, interval):
    """
    Get the times a file of a stream holds from the date in its name, at
    which its stream opened it, and the stream's ``filename_interval``

    Parameters
    ----------
    filename : str
        The file, whose name ends in ``.$Y-$M-$D.nc`` or ``.$Y-$M-$D_$S.nc``

    interval : str or None
        The stream's ``filename_interval``

    Returns
    -------
    start, end : float
        The times, in days since 0001-01-01, from ``start`` up to but not
        including ``end``, which is infinite if the interval isn't one of
        years, months, days and time
    """
    match = _NAME_DATE.search(os.path.basename(filename))
    if match is None:
        raise ValueError(f'The name of {filename} ends in no date.')
    year, month, day = (int(group) for group in match.groups()[:3])
    seconds = int(match.group(4) or 0)
    start = month_start_days(year, month) + day - 1 + seconds / 86400.0
    parts = _interval_parts(interval)
    if parts is None:
        return start, np.inf
    years, months, days, interval_seconds = parts
    months = month - 1 + months
    end = (
        month_start_days(year + years + months // 12, months % 12 + 1)
        + day
        - 1
        + days
        + (seconds + interval_seconds) / 86400.0
    )
    return start, end


def _may_hold(filename, interval, start, end):
    """Whether a file's name and interval allow it records in a range"""
    file_start, file_end = file_span(filename, interval)
    return (
        file_start < end - _DAY_TOLERANCE and file_end > start + _DAY_TOLERANCE
    )


def select_records(filenames, interval, jobs):
    """
    Select the records of a stream's files to analyze, each time once

    The name of each file and its stream's ``filename_interval`` give the
    times it holds.  The times of its records are read only if those of
    another file overlap them or they cross the start of a year.  If two
    records have the same time, the one kept is from a file that the job
    that last ran up to that time wrote: one last changed after that job
    started, before the next started and within
    :py:data:`JOB_END_GRACE` of the coupler's last stamp.

    Parameters
    ----------
    filenames : list of str
        The stream's files

    interval : str or None
        The stream's ``filename_interval``

    jobs : list of polaris.e3sm.analysis.jobs.Job
        The run's jobs, in the order they ran

    Returns
    -------
    records : list of StreamRecords
        The records of each file, in order of their files' times

    resolved : int
        The number of times more than one record had

    Raises
    ------
    ValueError
        If a file holds a record outside the times its name gives, or if no
        file the job that ran up to a time wrote holds that time, or more
        than one does with different values
    """
    records = sorted(
        (
            StreamRecords(filename, *file_span(filename, interval))
            for filename in filenames
        ),
        key=lambda record: (record.start, record.path),
    )
    # in order of their starts, a file overlaps another if it ends after
    # the next starts or starts before an earlier one ends
    earlier_end = -np.inf
    for index, record in enumerate(records):
        later = records[index + 1] if index + 1 < len(records) else None
        overlaps = record.start < earlier_end - _DAY_TOLERANCE or (
            later is not None and _overlap(record, later)
        )
        earlier_end = max(earlier_end, record.end)
        if overlaps or _crosses_year(record):
            _read_days(record, interval)
    copies: dict = dict()
    for index, record in enumerate(records):
        if record.days is None:
            continue
        for position, day in enumerate(record.days):
            key = int(np.round(day * 86400.0))
            copies.setdefault(key, []).append((index, position))
    resolved = 0
    for key, found in copies.items():
        if len(found) < 2:
            continue
        chosen = _resolve_copies(key / 86400.0, found, records, jobs)
        for index, position in found:
            if (index, position) != chosen:
                kept = records[index].kept
                assert kept is not None
                records[index].kept = kept[kept != position]
        resolved += 1
    return records, resolved


def records_between(records, start, end):
    """
    Get the files with records kept in a time range, and which records

    Parameters
    ----------
    records : list of StreamRecords
        The records of a stream's files, from :py:func:`select_records`

    start, end : float
        The range, in days since 0001-01-01, from ``start`` up to but not
        including ``end``

    Returns
    -------
    selected : list of tuple
        The path to each file and the indices of its records in the range,
        or None for all of them, in order of time
    """
    selected = []
    for record in records:
        if record.days is None:
            if record.start < end - _DAY_TOLERANCE and (
                record.end > start + _DAY_TOLERANCE
            ):
                selected.append((record.start, record.path, None))
            continue
        assert record.kept is not None
        days = record.days[record.kept]
        inside = (days >= start - _DAY_TOLERANCE) & (
            days < end - _DAY_TOLERANCE
        )
        if not np.any(inside):
            continue
        indices = record.kept[inside]
        if len(indices) == len(record.days):
            selected.append((float(days[inside][0]), record.path, None))
        else:
            selected.append((float(days[inside][0]), record.path, indices))
    selected.sort(key=lambda item: item[0])
    return [(path, indices) for _, path, indices in selected]


def subset_files(selected, subset_dir):
    """
    Get a file for each file of selected records, writing a file with only
    those records where not all of a file's are selected

    A subset is named for its source's path, size and time last changed
    and the records selected, so it is written once and reused.

    Parameters
    ----------
    selected : list of tuple
        The files and the records selected, from :py:func:`records_between`

    subset_dir : str
        The directory for the subsets

    Returns
    -------
    filenames : list of str
        The files, the subsets taking the place of their sources
    """
    filenames = []
    for path, indices in selected:
        if indices is None:
            filenames.append(path)
            continue
        status = os.stat(path)
        identity = [
            os.path.realpath(path),
            status.st_size,
            status.st_mtime_ns,
            [int(index) for index in indices],
        ]
        key = hashlib.sha256(repr(identity).encode()).hexdigest()[:16]
        filename = os.path.join(subset_dir, key, os.path.basename(path))
        if not os.path.exists(filename):
            os.makedirs(os.path.dirname(filename), exist_ok=True)
            partial = f'{filename}.{os.getpid()}.partial'
            with xr.open_dataset(
                path, decode_times=False, decode_timedelta=False
            ) as ds:
                ds.isel(Time=indices).load().to_netcdf(partial)
            os.replace(partial, filename)
        filenames.append(filename)
    return filenames


def read_records(selected, names):
    """
    Read fields of selected records of files, in order

    Parameters
    ----------
    selected : list of str or tuple
        The files, each a path for all of its records or a path and the
        indices of its records selected, or None for all of them

    names : list of str
        The fields

    Returns
    -------
    datasets : list of xarray.Dataset
        The fields of each file's records, loaded
    """
    datasets = []
    for item in selected:
        path, indices = (item, None) if isinstance(item, str) else item
        with xr.open_dataset(
            path, decode_times=False, decode_timedelta=False
        ) as ds:
            ds = ds[names]
            if indices is not None:
                ds = ds.isel(Time=indices)
            datasets.append(ds.load())
    return datasets


def _interval_parts(interval):
    """The years, months, days and seconds of an MPAS interval such as
    ``0000-01-00_00:00:00``, or None if it isn't one"""
    if interval is None:
        return None
    text = interval.strip()
    date, _, time = text.rpartition('_')
    if not date and ':' not in time:
        date, time = time, ''
    try:
        date_parts = [int(part) for part in date.split('-')] if date else []
        time_parts = [int(part) for part in time.split(':')] if time else []
    except ValueError:
        return None
    if len(date_parts) > 3 or len(time_parts) > 3:
        return None
    years, months, days = ([0, 0, 0] + date_parts)[-3:]
    hours, minutes, seconds = ([0, 0, 0] + time_parts)[-3:]
    if years == months == days == hours == minutes == seconds == 0:
        return None
    return years, months, days, 3600 * hours + 60 * minutes + seconds


def _crosses_year(record):
    """Whether the start of a year lies inside a file's times"""
    year_start = 365.0 * np.floor(record.start / 365.0 + _DAY_TOLERANCE)
    return record.end > year_start + 365.0 + _DAY_TOLERANCE


def _overlap(first, second):
    """Whether two files' times overlap"""
    return (
        first.start < second.end - _DAY_TOLERANCE
        and second.start < first.end - _DAY_TOLERANCE
    )


def _read_days(record, interval):
    """Read the times of a file's records, which must be the times its
    name gives"""
    with xr.open_dataset(record.path, decode_times=False) as ds:
        xtime = ds.xtime.values
    days = np.atleast_1d(xtime_to_days(xtime))
    outside = np.flatnonzero(
        (days < record.start - _DAY_TOLERANCE)
        | (days >= record.end - _DAY_TOLERANCE)
    )
    if len(outside) > 0:
        raise ValueError(
            f'{record.path} holds a record at '
            f'{_days_to_xtime(days[outside[0]])}, outside the times its '
            f'name and filename_interval {interval!r} give, from '
            f'{_days_to_xtime(record.start)} up to '
            f'{_days_to_xtime(record.end)}.'
        )
    record.days = days
    record.kept = np.arange(len(days))


def _resolve_copies(day, found, records, jobs):
    """The record to keep of those with the same time: from a file the job
    that last ran up to the time wrote"""
    paths = sorted({records[index].path for index, _ in found})
    job = job_reaching(jobs, day)
    if job is None:
        raise ValueError(
            f'No job ran up to {_days_to_xtime(day)}, the time of records in '
            f'{", ".join(paths)}, so which to keep is unknown.'
        )
    latest = []
    if job.wall_end is not None:
        latest.append(job.wall_end + JOB_END_GRACE)
    later = jobs[jobs.index(job) + 1 :]
    if later:
        latest.append(later[0].wall_start)
    qualifying = []
    for index, position in found:
        changed = datetime.fromtimestamp(
            os.stat(records[index].path).st_mtime
        ).astimezone()
        if changed >= job.wall_start and all(
            changed <= bound for bound in latest
        ):
            qualifying.append((index, position))
    if not qualifying:
        raise ValueError(
            f'None of the files with records at {_days_to_xtime(day)}, '
            f'{", ".join(paths)}, was last changed while job {job.job_id}, '
            f'which last ran up to it, ran.'
        )
    first = _record_values(records, qualifying[0])
    for other in qualifying[1:]:
        if not _same_values(first, _record_values(records, other)):
            raise ValueError(
                f'Files that job {job.job_id} wrote, '
                f'{", ".join(paths)}, hold records at '
                f'{_days_to_xtime(day)} with different values.'
            )
    return qualifying[0]


def _record_values(records, copy):
    """The values of a record"""
    index, position = copy
    with xr.open_dataset(
        records[index].path, decode_times=False, decode_timedelta=False
    ) as ds:
        names = [name for name in ds.data_vars if 'Time' in ds[name].dims]
        return ds[names].isel(Time=position).load()


def _same_values(first, second):
    """Whether two records have the same fields and values"""
    if sorted(first.data_vars) != sorted(second.data_vars):
        return False
    for name in first.data_vars:
        values, others = first[name].values, second[name].values
        if values.dtype.kind in 'fc':
            if not np.array_equal(values, others, equal_nan=True):
                return False
        elif not np.array_equal(values, others):
            return False
    return True


def _days_to_xtime(days):
    """A time in days since 0001-01-01 as an MPAS xtime"""
    if not np.isfinite(days):
        return 'the end of the run'
    seconds = int(np.round((days - np.floor(days + _DAY_TOLERANCE)) * 86400))
    seconds = max(seconds, 0)
    return (
        f'{days_to_date(days)}_{seconds // 3600:02d}:'
        f'{seconds // 60 % 60:02d}:{seconds % 60:02d}'
    )


def _concat_years(reduced, name):
    """One reduced dataset of each year, concatenated along Time"""
    return xr.concat(
        [datasets[name] for datasets in reduced if name in datasets],
        dim='Time',
        data_vars='minimal',
        coords='minimal',
        compat='override',
        combine_attrs='override',
    )


def _assemble_daily_volume(reduced):
    """The daily volume budget of every year, each day once"""
    ds_volume = _concat_years(reduced, 'daily_volume')
    _, unique = np.unique(ds_volume.dayEnd.values, return_index=True)
    return ds_volume.isel(Time=unique)


def _edge_speed(ds_stats):
    """The largest normal velocity on any edge at each of the global
    statistics' records"""
    ds = xr.Dataset()
    ds['recordTime'] = ('nRecords', xtime_to_days(ds_stats.xtime.values))
    ds.recordTime.attrs = dict(
        long_name='time of the record', units='days since 0001-01-01'
    )
    ds['maxEdgeSpeed'] = (
        'nRecords',
        np.maximum(
            ds_stats.normalVelocityMax.values,
            -ds_stats.normalVelocityMin.values,
        ),
    )
    ds.maxEdgeSpeed.attrs = dict(
        long_name='largest normal velocity on any edge', units='m s-1'
    )
    return ds


def _cell_speed(ds_custom):
    """The speed of the largest kinetic energy at any cell center each day,
    from the daily maxima"""
    kinetic_energy = ds_custom.timeCustom_max_kineticEnergyCell
    peak = kinetic_energy.max(dim=['nCells', 'nVertLevels']).values
    ds = xr.Dataset()
    ds['dayStart'] = ('nDays', _day_starts(ds_custom))
    ds.dayStart.attrs = dict(
        long_name='start of the day', units='days since 0001-01-01'
    )
    ds['maxCellSpeed'] = ('nDays', np.sqrt(2.0 * peak))
    ds.maxCellSpeed.attrs = dict(
        long_name='speed of the largest kinetic energy at any cell center',
        units='m s-1',
    )
    return ds


def _check_daily_maxima(ds_custom):
    """
    Make sure each record of the daily maxima covers at most a day, since
    each is labeled with the day it starts on
    """
    starts = xtime_to_days(ds_custom.xtime_startCustom.values)
    ends = xtime_to_days(ds_custom.xtime_endCustom.values)
    spans = np.asarray(ends) - np.asarray(starts)
    # a second's leeway
    long = np.nonzero(spans > 1.0 + 1.0 / 86400.0)[0]
    if len(long) > 0:
        index = long[0]
        raise ValueError(
            f'{len(long)} record(s) of the daily maxima '
            f'(timeSeriesStatsCustom) cover more than a day, so they '
            f"can't be labeled with the day they start on.  The first runs "
            f'from {days_to_date(starts[index])} '
            f'{_hours(starts[index]):.2f} h to {days_to_date(ends[index])} '
            f'{_hours(ends[index]):.2f} h.'
        )


def _hours(days):
    """The hours past midnight of a time in days"""
    return 24.0 * (days - np.floor(days))


def _day_starts(ds_custom):
    """The start of each day of the daily maxima, in days since
    0001-01-01"""
    return np.floor(xtime_to_days(ds_custom.xtime_startCustom.values))


def _assemble_peak_speed(reduced):
    """The peak speed over every year, each day and record once"""
    ds_speed = xr.Dataset()
    for name, dim, time in [
        ('cell_speed', 'nDays', 'dayStart'),
        ('edge_speed', 'nRecords', 'recordTime'),
    ]:
        years = [datasets[name] for datasets in reduced if name in datasets]
        if not years:
            continue
        ds = xr.concat(years, dim=dim)
        _, unique = np.unique(ds[time].values, return_index=True)
        ds_speed = xr.merge([ds_speed, ds.isel({dim: unique})])
    return ds_speed


def get_centerline_transect(ds_init, layer_thickness, y):
    """
    Get the ocean's transect along a line of constant y in the protocol's
    coordinates, across the whole domain

    Parameters
    ----------
    ds_init : xarray.Dataset
        The initial condition and mesh

    layer_thickness : xarray.DataArray
        The layer thickness, on every cell

    y : float
        The line's y (m) in the protocol's coordinates

    Returns
    -------
    ds_transect : xarray.Dataset
        The transect from ``mpas_tools.ocean.viz.transect.compute_transect``
    """
    ds_mesh = isomip_mesh(ds_init)
    x_start = float(ds_mesh.xCell.min())
    x_end = float(ds_mesh.xCell.max())
    return compute_transect(
        x=xr.DataArray([x_start, x_end], dims=('nPoints',)),
        y=xr.DataArray([y, y], dims=('nPoints',)),
        ds_horiz_mesh=ds_mesh,
        layer_thickness=layer_thickness,
        bottom_depth=ds_init.bottomDepth,
        min_level_cell=ds_init.minLevelCell - 1,
        max_level_cell=ds_init.maxLevelCell - 1,
        spherical=False,
    )


def get_centerline_cells(ds_init, y):
    """
    Get the cells a transect along a line of constant y reads: the cells it
    crosses and those it interpolates from

    Parameters
    ----------
    ds_init : xarray.Dataset
        The initial condition and mesh

    y : float
        The line's y (m) in the protocol's coordinates

    Returns
    -------
    cells : numpy.ndarray
        The cells' indices, in order
    """
    ds_transect = get_centerline_transect(ds_init, ds_init.layerThickness, y)
    indices = [
        ds_transect[name].values.ravel()
        for name in ds_transect.variables
        if str(name).endswith('CellIndices')
    ]
    cells = np.unique(np.concatenate(indices))
    return cells[cells >= 0]


def get_landice_row(init_filename, y):
    """
    Get MALI's cells on a line of constant y, in order of x

    Parameters
    ----------
    init_filename : str
        MALI's initial condition, with its mesh

    y : float
        The line's y (m)

    Returns
    -------
    row : numpy.ndarray
        The cells' indices, in order of x
    """
    return get_landice_row_from_mesh(_open_without_time(init_filename), y)


def get_landice_row_from_mesh(ds_mesh, y):
    """
    Get MALI's cells on a line of constant y, in order of x

    Parameters
    ----------
    ds_mesh : xarray.Dataset
        MALI's mesh

    y : float
        The line's y (m)

    Returns
    -------
    row : numpy.ndarray
        The cells' indices, in order of x
    """
    spacing = float(ds_mesh.dcEdge.min())
    on_row = np.abs(ds_mesh.yCell.values - y) < 0.6 * spacing
    cells = np.flatnonzero(on_row)
    return cells[np.argsort(ds_mesh.xCell.values[cells])]


def _centerline(ds, cells):
    """The ocean's state and melt each month on the cells of the transect
    along the centerline"""
    ds_out = xr.Dataset()
    for name in [
        'layerThickness',
        'temperature',
        'salinity',
        'landIceFreshwaterFlux',
    ]:
        ds_out[name] = (
            ds[name].isel(nCells=cells).rename(nCells='nTransectCells')
        )
    ds_out['transectCell'] = ('nTransectCells', cells)
    ds_out['monthEnd'] = ('Time', xtime_to_days(ds.xtime_endMonthly.values))
    ds_out.monthEnd.attrs = dict(
        long_name='end of the month', units='days since 0001-01-01'
    )
    return ds_out


def _landice_centerline(ds, row):
    """MALI's thickness and the elevation of its base at each record on
    the row of cells along the centerline"""
    ds_out = xr.Dataset()
    for name in ['thickness', 'lowerSurface']:
        ds_out[name] = (
            ('nLandiceRecords', 'nRowCells'),
            ds[name].isel(nCells=row).values,
        )
        ds_out[name].attrs = ds[name].attrs
    ds_out['rowCell'] = ('nRowCells', row)
    ds_out['recordTime'] = (
        'nLandiceRecords',
        xtime_to_days(ds.xtime.values),
    )
    ds_out.recordTime.attrs = dict(
        long_name='time of the record', units='days since 0001-01-01'
    )
    return ds_out


def _landice_applied(filenames, row):
    """The melt + frazil MALI applies on the row of cells along the
    centerline, averaged over each file's month, positive for melt"""
    melt = []
    month_end = []
    for filename in filenames:
        with xr.open_dataset(filename, decode_times=False) as ds:
            applied = ds.floatingBasalMassBalApplied.isel(nCells=row).values
            melt.append(-applied.mean(axis=0))
            month_end.append(np.max(xtime_to_days(ds.xtime.values)))
    ds_out = xr.Dataset()
    ds_out['appliedMelt'] = (('nAppliedMonths', 'nRowCells'), np.array(melt))
    ds_out.appliedMelt.attrs = dict(
        long_name='melt + frazil MALI applies, averaged over the month',
        units='kg m-2 s-1',
    )
    ds_out['appliedMonthEnd'] = ('nAppliedMonths', np.array(month_end))
    ds_out.appliedMonthEnd.attrs = dict(
        long_name="the end of MALI's last day in the month",
        units='days since 0001-01-01',
    )
    return ds_out


def _year_states(inputs, ds_init, paths):
    """
    The ocean's state at the start of the year, from the initial condition
    in the first year and the restarts after, and at its end for the last
    year
    """
    states = []
    if inputs.year == 1:
        state = ds_init[[name for name in STATE_FIELDS if name in ds_init]]
        if 'xtime' not in state:
            state['xtime'] = xr.DataArray(
                np.array('0001-01-01_00:00:00', dtype='S64')
            )
        states.append(state)
    for filename in paths(inputs.restarts):
        with xr.open_dataset(filename, decode_times=False) as ds:
            states.append(ds[STATE_FIELDS].isel(Time=0).load())
    return [
        state
        for state in states
        if _file_days(state) >= 365.0 * (inputs.year - 1)
    ]


def _snapshots(inputs, ds_init, states, cells, paths):
    """
    The ocean at the start of the year, and at its end for the last year:
    the thermal driving at the top cell, the temperature and layer thickness
    on the centerline's cells, and the melt and the melt plus the frazil
    under the ice over the day that ends then
    """
    options = inputs.options
    ds_melt = None
    names = inputs.daily_means_context + inputs.daily_means
    if names:
        ds_melt = read_time_series(
            paths(names),
            ['landIceFreshwaterFlux', 'frazilIceFreshwaterFlux'],
            prefix=DAILY_MEANS_PREFIX,
        )
    snapshots = []
    for state in states:
        day = _file_days(state)
        ds_out = xr.Dataset()
        ds_out['snapshotTime'] = day
        ds_out['thermalDriving'] = _top_thermal_driving(
            state, ds_init, options['freezing_coefficients']
        )
        ds_out['temperatureSection'] = state.temperature.isel(
            nCells=cells
        ).rename(nCells='nTransectCells')
        ds_out['layerThicknessSection'] = state.layerThickness.isel(
            nCells=cells
        ).rename(nCells='nTransectCells')
        floating = ds_init.landIceFloatingFraction
        if 'landIceFloatingFraction' in state:
            floating = state.landIceFloatingFraction
        ds_out['landIceFloatingFraction'] = floating
        if ds_melt is not None and 'landIceFreshwaterFlux' in ds_melt:
            ds_out['meltDayFlux'] = _on_day(
                ds_melt, 'landIceFreshwaterFlux', day
            )
            mask = _land_ice_mask([state])
            if 'frazilIceFreshwaterFlux' in ds_melt and mask is not None:
                ds_out['meltFrazilDayFlux'] = _melt_and_frazil_on_day(
                    ds_melt, mask, day
                )
        snapshots.append(ds_out)
    if not snapshots:
        return xr.Dataset()
    ds = xr.concat(snapshots, dim='nSnapshots', data_vars='all')
    ds['transectCell'] = ('nTransectCells', cells)
    ds.snapshotTime.attrs = dict(
        long_name='time of the snapshot', units='days since 0001-01-01'
    )
    return ds


def _dry_cells(states, ds_init, options):
    """The census of dry columns of each state"""
    censuses = []
    for state in states:
        if 'landIcePressure' not in state:
            continue
        ds = compute_dry_cells(
            state,
            ds_init,
            options['min_thickness'],
            options['land_ice_ocean_density'],
        )
        ds['dryTime'] = _file_days(state)
        censuses.append(ds)
    if not censuses:
        return xr.Dataset()
    ds = xr.concat(
        censuses, dim='nDryStates', coords='minimal', compat='override'
    )
    ds.dryTime.attrs = dict(
        long_name='time of the state', units='days since 0001-01-01'
    )
    return ds


def _file_days(state):
    """The time of a state, in days since 0001-01-01"""
    return float(xtime_to_days(np.atleast_1d(state.xtime.values))[0])


def _top_thermal_driving(state, ds_init, coefficients):
    """The temperature of the top cell less the freezing temperature at its
    salinity and the land-ice pressure, where the ice floats"""
    top = ds_init.minLevelCell - 1
    temperature = state.temperature.isel(nVertLevels=top)
    salinity = state.salinity.isel(nVertLevels=top)
    pressure = state.landIcePressure
    if coefficients is None:
        return xr.full_like(temperature, np.nan)
    c0, cs, cp, cps = coefficients
    freezing = c0 + cs * salinity + cp * pressure + cps * pressure * salinity
    driving = temperature - freezing
    driving.attrs = dict(
        long_name='thermal driving at the top cell', units='degC'
    )
    return driving


def _on_day(ds_melt, name, day):
    """A daily mean over the day that ends at a time, or over the first
    day if none does"""
    day_end = xtime_to_days(ds_melt.xtime_endDaily.values)
    matches = np.flatnonzero(np.abs(day_end - day) < 1e-6)
    index = int(matches[0]) if len(matches) else 0
    return (
        ds_melt[name]
        .isel(Time=index)
        .drop_vars(list(ds_melt.coords), errors='ignore')
    )


def _melt_and_frazil_on_day(ds_melt, land_ice_mask, day):
    """The melt flux plus the frazil flux under the land ice, where the
    land-ice mask is 1 as in the ocean's frazil, the net flux out of the
    ice's base the ocean computes, over the day that ends at a time"""
    under_ice = xr.DataArray(land_ice_mask == 1, dims='nCells')
    frazil = _on_day(ds_melt, 'frazilIceFreshwaterFlux', day)
    flux = _on_day(ds_melt, 'landIceFreshwaterFlux', day) + frazil.where(
        under_ice, 0.0
    )
    flux.attrs = dict(
        long_name=(
            'daily-mean land-ice freshwater flux plus the frazil freshwater '
            'flux under the land ice, positive out of the ice'
        ),
        units='kg m-2 s-1',
    )
    return flux


def _landice_states(ds_history, restart_filenames, init_filename, densities):
    """
    MALI's thickness and the elevation of its base at each record of its
    history and at each restart; a restart has no base, so it is the bed
    or the base of floating ice, whichever is higher
    """
    names = ['xtime', 'thickness', 'lowerSurface']
    states = [ds_history[[name for name in names if name in ds_history]]]
    if restart_filenames:
        ds_restarts = read_time_series(
            restart_filenames, ['xtime', 'thickness']
        )
        bed = _open_without_time(init_filename).bedTopography
        ice_density, ocean_density = densities
        floating_base = -ice_density / ocean_density * ds_restarts.thickness
        ds_restarts['lowerSurface'] = np.maximum(bed, floating_base)
        states.append(ds_restarts)
    ds = xr.concat(states, dim='Time', data_vars='minimal', coords='minimal')
    # in order of time, each time once, the history's where both have it
    _, unique = np.unique(xtime_to_days(ds.xtime.values), return_index=True)
    return ds.isel(Time=unique)


def _landice_snapshots(ds, daily_filenames):
    """
    MALI's thickness at the records at the start of a year and, where MALI
    writes its daily output, the basal mass balance it applies to its
    floating ice from its daily record at the same time, if it wrote one
    """
    days = xtime_to_days(ds.xtime.values)
    at_start = np.flatnonzero(
        np.abs(days / 365.0 - np.round(days / 365.0)) < 1e-6
    )
    ds_out = xr.Dataset()
    ds_out['thickness'] = (
        ('nLandiceSnapshots', 'nLandiceCells'),
        ds.thickness.isel(Time=at_start).values,
    )
    if daily_filenames:
        ds_out['appliedBasalMassBal'] = (
            ('nLandiceSnapshots', 'nLandiceCells'),
            _applied_on_days(
                daily_filenames, days[at_start], ds.sizes['nCells']
            ),
        )
        ds_out.appliedBasalMassBal.attrs = dict(
            long_name=(
                'basal mass balance MALI applies to its floating ice, from '
                'its daily record at the snapshot, negative for melt, NaN '
                'where it wrote none'
            ),
            units='kg m-2 s-1',
        )
    ds_out['landiceSnapshotTime'] = ('nLandiceSnapshots', days[at_start])
    ds_out.landiceSnapshotTime.attrs = dict(
        long_name='time of the record', units='days since 0001-01-01'
    )
    return ds_out


def _applied_on_days(filenames, days, n_cells):
    """
    MALI's applied basal mass balance on its floating ice from its daily
    record at each time; NaN where there is none, as at a job's start, which
    writes no record then.  A record at another time doesn't stand in for
    it.
    """
    applied = np.full((len(days), n_cells), np.nan)
    for filename in filenames:
        with xr.open_dataset(filename, decode_times=False) as ds:
            if 'floatingBasalMassBalApplied' not in ds:
                continue
            record_days = xtime_to_days(ds.xtime.values)
            for index, day in enumerate(days):
                records = np.flatnonzero(np.abs(record_days - day) < 1e-6)
                if len(records) > 0:
                    applied[index] = ds.floatingBasalMassBalApplied.isel(
                        Time=records[0]
                    ).values
    return applied


def _daily_melt(ds_means, ds_init):
    """The ocean's daily-mean melt flux on the cells under land ice in the
    initial condition"""
    cells = np.flatnonzero(ds_init.landIceFraction.values > 0.0)
    ds_out = xr.Dataset()
    ds_out['meltFlux'] = (
        ('nDays', 'nIceCells'),
        ds_means.landIceFreshwaterFlux.isel(nCells=cells).values,
    )
    ds_out.meltFlux.attrs = dict(
        long_name='daily-mean land-ice freshwater flux', units='kg m-2 s-1'
    )
    ds_out['iceCell'] = ('nIceCells', cells)
    ds_out['dayEnd'] = (
        'nDays',
        xtime_to_days(ds_means.xtime_endDaily.values),
    )
    ds_out.dayEnd.attrs = dict(
        long_name='end of the day', units='days since 0001-01-01'
    )
    return ds_out


def _landice_grounding_lines(ds, init_filename, densities):
    """MALI's grounding-line points at each of its states, padded with NaN
    to the most points"""
    ds_mesh = _open_without_time(init_filename)
    ice_density, ocean_density = densities
    points = []
    for index in range(ds.sizes['Time']):
        haf = thickness_above_flotation(
            ds.thickness.isel(Time=index),
            ds_mesh.bedTopography,
            ice_density,
            ocean_density,
        )
        points.append(grounding_line_points(haf, ds_mesh))
    count = max(len(x) for x, _ in points)
    x_gl = np.full((len(points), count), np.nan)
    y_gl = np.full((len(points), count), np.nan)
    for index, (x, y) in enumerate(points):
        x_gl[index, : len(x)] = x
        y_gl[index, : len(y)] = y
    ds_out = xr.Dataset()
    ds_out['xGroundingLinePoints'] = (('nGlStates', 'nGlPoints'), x_gl)
    ds_out['yGroundingLinePoints'] = (('nGlStates', 'nGlPoints'), y_gl)
    ds_out['glStateTime'] = ('nGlStates', xtime_to_days(ds.xtime.values))
    ds_out.glStateTime.attrs = dict(
        long_name="time of MALI's state", units='days since 0001-01-01'
    )
    return ds_out


def _assemble_daily_melt(reduced):
    """The ocean's daily melt over every year, each day once, and MALI's
    grounding lines over every year, each state once"""
    datasets = []
    for name, dim, time in [
        ('daily_melt', 'nDays', 'dayEnd'),
        ('landice_gl', 'nGlStates', 'glStateTime'),
    ]:
        years = [each[name] for each in reduced if name in each]
        if not years:
            continue
        if name == 'landice_gl':
            # pad every year to the most points
            count = max(ds.sizes['nGlPoints'] for ds in years)
            years = [
                ds.pad(nGlPoints=(0, count - ds.sizes['nGlPoints']))
                for ds in years
            ]
        ds = xr.concat(
            years,
            dim=dim,
            data_vars='minimal',
            coords='minimal',
            compat='override',
        )
        _, unique = np.unique(ds[time].values, return_index=True)
        datasets.append(ds.isel({dim: unique}))
    if not datasets:
        return xr.Dataset()
    return xr.merge(datasets, compat='override')


def _assemble_snapshots(reduced):
    """The ocean and MALI at the start of every year and the end of the
    last, each time once"""
    datasets = []
    for name, dim, time in [
        ('snapshots', 'nSnapshots', 'snapshotTime'),
        ('landice_snapshots', 'nLandiceSnapshots', 'landiceSnapshotTime'),
    ]:
        years = [
            each[name]
            for each in reduced
            if name in each and dim in each[name].dims
        ]
        if not years:
            continue
        ds = xr.concat(
            years,
            dim=dim,
            data_vars='minimal',
            coords='minimal',
            compat='override',
        )
        _, unique = np.unique(ds[time].values, return_index=True)
        datasets.append(ds.isel({dim: unique}))
    if not datasets:
        return xr.Dataset()
    return xr.merge(datasets, compat='override')


def _assemble_run_health(reduced):
    """The checks of the run's health over every year: the fast cells each
    day, the salt above the source maximum each month and the census of dry
    columns at each state, once"""
    datasets = []
    spikes = [each['spikes'] for each in reduced if 'spikes' in each]
    if spikes:
        ds_spikes = xr.concat(spikes, dim='nSpikes')
        # a dimension of size zero would be a second unlimited one
        if ds_spikes.sizes['nSpikes'] > 0:
            datasets.append(ds_spikes)
    datasets.append(_concat_years(reduced, 'salt_excess'))
    dry = [
        each['dry_cells']
        for each in reduced
        if 'nDryStates' in each.get('dry_cells', xr.Dataset()).dims
    ]
    if dry:
        ds = xr.concat(
            dry, dim='nDryStates', coords='minimal', compat='override'
        )
        _, unique = np.unique(ds.dryTime.values, return_index=True)
        datasets.append(ds.isel(nDryStates=unique))
    return xr.merge(datasets, compat='override')


def _assemble_centerline(reduced):
    """The ocean along the centerline in every month, with MALI there in
    every record and its applied melt in every month, where it ran"""
    ds_ocean = _concat_years(reduced, 'centerline')
    datasets = [ds_ocean]
    for name, dim in [
        ('landice_centerline', 'nLandiceRecords'),
        ('landice_applied', 'nAppliedMonths'),
    ]:
        years = [each[name] for each in reduced if name in each]
        if years:
            datasets.append(
                xr.concat(
                    years,
                    dim=dim,
                    data_vars='minimal',
                    coords='minimal',
                    compat='override',
                )
            )
    return xr.merge(datasets, compat='override')


def _assemble_landice(reduced):
    """
    The ice sheet in every record, with the grounding line of the first
    record and of the last
    """
    years = [
        datasets['landice'] for datasets in reduced if 'landice' in datasets
    ]
    first_names = ['xGroundingLineFirst', 'yGroundingLineFirst']
    last_names = ['xGroundingLineLast', 'yGroundingLineLast']
    ds_landice = xr.concat(
        [ds.drop_vars(first_names + last_names) for ds in years],
        dim='Time',
        data_vars='minimal',
        coords='minimal',
        compat='override',
        combine_attrs='override',
    )
    for name in first_names:
        ds_landice[name] = years[0][name]
    for name in last_names:
        ds_landice[name] = years[-1][name]
    return ds_landice


def compute_daily_volume_budget(
    ds_means,
    ds_stats,
    ds_init,
    ref_density,
    snapshot_days=None,
    snapshot_volumes=None,
    interior=None,
    restoring=None,
    land_ice_mask=None,
):
    """
    Compute the ocean's daily volume budget

    The volume changes by the melt under the ice, by frazil and by the
    volume the tidal forcing adds in the cells whose thickness it sets.
    Each term is a daily mean of a column-summed field, sampled every time
    step: ``landIceFreshwaterFlux`` over the reference density,
    ``frazilColumnThicknessTendency`` and
    ``tidalDirectColumnThicknessTendency``.  A day whose means lack one of
    them has no value for that term.  Given the cells outside the tidally
    forced ones and the land-ice mask, frazil is split into the same
    regions as in :py:func:`compute_monthly_volume_budget`.

    Parameters
    ----------
    ds_means : xarray.Dataset
        The ocean's daily means, renamed without their prefix, with
        ``xtime_startDaily`` and ``xtime_endDaily`` and any of
        ``landIceFreshwaterFlux``, ``frazilColumnThicknessTendency`` and
        ``tidalDirectColumnThicknessTendency``

    ds_stats : xarray.Dataset
        The global statistics, with ``xtime`` and ``volumeCellGlobal`` at the
        end of each day

    ds_init : xarray.Dataset
        The initial condition and mesh, with ``areaCell``

    ref_density : float
        The reference density (kg m-3) by which the ocean converts its
        freshwater fluxes to thickness

    snapshot_days : numpy.ndarray, optional
        The days (since 0001-01-01) of the initial condition and the
        snapshots of layer thickness, which give the volume where the
        statistics have none, as at the start of each segment of a run

    snapshot_volumes : numpy.ndarray, optional
        The ocean's volume (m3) at each of ``snapshot_days``

    interior : numpy.ndarray, optional
        Whether each cell is outside the tidally forced cells

    restoring : numpy.ndarray, optional
        Whether each cell's tracers are restored in the interior, for a run
        that restores them

    land_ice_mask : numpy.ndarray, optional
        The ocean's ``landIceMask``, fixed during a run.  Without it or
        ``interior``, frazil is not split by region.

    Returns
    -------
    ds_volume : xarray.Dataset
        The terms of the budget (m3) over each day
    """
    day_end = xtime_to_days(ds_means.xtime_endDaily.values)
    _, unique = np.unique(day_end, return_index=True)
    ds_means = ds_means.isel(Time=unique)
    day_end = day_end[unique]
    # the day starts at midnight, though on the first day of a job the
    # means start a time step later
    day_start = np.floor(xtime_to_days(ds_means.xtime_startDaily.values))
    seconds = _record_seconds(ds_means, 'Daily')

    # the statistics are instantaneous, so a day's change needs them at
    # both of its ends; a segment writes none at its start, where the
    # snapshot of layer thickness at the start of the month, which gives
    # the same volume, fills in
    stats_seconds = np.round(86400.0 * xtime_to_days(ds_stats.xtime.values))
    volumes = dict(
        zip(stats_seconds, ds_stats.volumeCellGlobal.values, strict=True)
    )
    from_snapshots = {}
    if snapshot_days is not None:
        from_snapshots = {
            second: volume
            for second, volume in zip(
                np.round(86400.0 * np.asarray(snapshot_days)),
                snapshot_volumes,
                strict=True,
            )
            if second not in volumes
        }

    def volume_at(days):
        seconds = np.round(86400 * days)
        values = np.array(
            [
                volumes.get(second, from_snapshots.get(second, np.nan))
                for second in seconds
            ]
        )
        snapshot = np.array([second in from_snapshots for second in seconds])
        return values, snapshot

    ds_volume = xr.Dataset()
    ds_volume['dayStart'] = ('Time', day_start)
    ds_volume['dayEnd'] = ('Time', day_end)
    for name in ['dayStart', 'dayEnd']:
        ds_volume[name].attrs = dict(
            long_name=f'{name[3:].lower()} of the day',
            units='days since 0001-01-01',
        )
    end_volume, end_snapshot = volume_at(day_end)
    start_volume, start_snapshot = volume_at(day_start)
    ds_volume['volumeChange'] = ('Time', end_volume - start_volume)
    ds_volume.volumeChange.attrs = dict(
        long_name="change in the ocean's volume", units='m3'
    )
    ds_volume['volumeEndsFromSnapshots'] = (
        'Time',
        end_snapshot.astype(np.int8) + start_snapshot.astype(np.int8),
    )
    ds_volume.volumeEndsFromSnapshots.attrs = dict(
        long_name=(
            "how many of the day's ends have the volume from a snapshot of "
            'layer thickness, not the global statistics'
        )
    )

    area = ds_init.areaCell
    if 'landIceFreshwaterFlux' in ds_means:
        ds_volume['meltVolume'] = (
            'Time',
            seconds
            * _column_rate(ds_means.landIceFreshwaterFlux, area)
            / ref_density,
        )
        ds_volume.meltVolume.attrs = dict(
            long_name='volume added by melt under the ice', units='m3'
        )

    if 'frazilColumnThicknessTendency' in ds_means:
        if interior is None or land_ice_mask is None:
            parts = [('frazilVolume', xr.DataArray(True), '')]
        else:
            parts = _frazil_regions(interior, restoring, land_ice_mask)
        for name, cells, where in parts:
            ds_volume[name] = (
                'Time',
                seconds
                * _column_rate(
                    ds_means.frazilColumnThicknessTendency,
                    area.where(cells, 0.0),
                ),
            )
            ds_volume[name].attrs = dict(
                long_name=f'volume added by frazil {where}'.strip(),
                units='m3',
            )

    if 'tidalDirectColumnThicknessTendency' in ds_means:
        ds_volume['tidalForcingVolume'] = (
            'Time',
            seconds
            * _column_rate(ds_means.tidalDirectColumnThicknessTendency, area),
        )
        ds_volume.tidalForcingVolume.attrs = dict(
            long_name='volume added by the tidal forcing', units='m3'
        )
    return ds_volume


def compute_monthly_volume_budget(
    ds_means,
    snapshot_days,
    interior_volumes,
    forced_volumes,
    ds_mesh,
    interior,
    ref_density,
    restoring=None,
    land_ice_mask=None,
):
    """
    Compute each month's volume budget of the tidally forced cells and of
    the cells outside them, the interior

    The interior's volume changes by the melt and frazil in it and by the
    transport out across the edges it shares with the forced cells, the
    monthly mean of ``normalLayerThicknessFlux``, the thickness flux the
    ocean's continuity equation applies, sampled every time step.  The
    forced cells' volume changes by their melt and frazil, the transport in
    from the interior and the tidal forcing, the monthly mean of
    ``tidalDirectLayerThicknessTendency`` where the means have it.  Frazil
    is its thickness tendency, which includes frazil formed in fully wet
    columns.  Given the land-ice mask, frazil is split into the forced
    cells and, outside them, the restoring strip, the cells whose tracers
    the interior restoring acts on, under land ice, where the mask is 1 as
    in the ocean's frazil, and the rest, the fully wet interior.

    Parameters
    ----------
    ds_means : xarray.Dataset
        The ocean's monthly means, renamed without their prefix, with
        ``xtime_startMonthly`` and any of ``normalLayerThicknessFlux``,
        ``landIceFreshwaterFlux``, ``frazilLayerThicknessTendency`` and
        ``tidalDirectLayerThicknessTendency``

    snapshot_days : numpy.ndarray
        The times (days since 0001-01-01) of the volumes

    interior_volumes : numpy.ndarray
        The interior's volume (m3) at those times

    forced_volumes : numpy.ndarray
        The forced cells' volume (m3) at those times

    ds_mesh : xarray.Dataset
        The mesh, with ``areaCell``, ``cellsOnEdge`` and ``dvEdge``

    interior : numpy.ndarray
        Whether each cell is outside the tidally forced cells

    ref_density : float
        The reference density (kg m-3) by which the ocean converts its
        freshwater fluxes to thickness

    restoring : numpy.ndarray, optional
        Whether each cell's tracers are restored in the interior, for a run
        that restores them

    land_ice_mask : numpy.ndarray, optional
        The ocean's ``landIceMask``, fixed during a run, without which
        frazil is not split by region

    Returns
    -------
    ds_volume : xarray.Dataset
        The terms of each region's budget (m3) over each month: the volume
        change, which needs the volume at both ends of the month, the volume
        melt and frazil add, the transport out of the interior to the forced
        cells and, where the means have it, the volume the tidal forcing adds
    """
    months = [
        tuple(int(part) for part in _start_date(ds_means, t_index).split('-'))
        for t_index in range(ds_means.sizes['Time'])
    ]
    month_start = np.array(
        [month_start_days(year, month) for year, month in months]
    )
    month_end = np.array(
        [month_start_days(year, month + 1) for year, month in months]
    )
    # the time each record's means cover, a time step short of the month
    # in the first month of a job
    seconds = _record_seconds(ds_means, 'Monthly')

    snapshot_seconds = np.round(86400.0 * snapshot_days)

    def change(volumes):
        at = dict(zip(snapshot_seconds, volumes, strict=True))
        return np.array(
            [at.get(second, np.nan) for second in np.round(86400 * month_end)]
        ) - np.array(
            [
                at.get(second, np.nan)
                for second in np.round(86400 * month_start)
            ]
        )

    ds_volume = xr.Dataset()
    ds_volume['monthStart'] = ('Time', month_start)
    ds_volume['monthEnd'] = ('Time', month_end)
    for name in ['monthStart', 'monthEnd']:
        ds_volume[name].attrs = dict(
            long_name=f'{name[5:].lower()} of the month',
            units='days since 0001-01-01',
        )
    regions = dict(
        interior=('interior', 'outside the tidally forced cells'),
        forced=('forced', 'in the tidally forced cells'),
    )
    ds_volume['interiorVolumeChange'] = ('Time', change(interior_volumes))
    ds_volume['forcedVolumeChange'] = ('Time', change(forced_volumes))
    for prefix, where in regions.values():
        ds_volume[f'{prefix}VolumeChange'].attrs = dict(
            long_name=f'change in the volume {where}', units='m3'
        )

    area = ds_mesh.areaCell
    in_interior = xr.DataArray(interior, dims='nCells')
    if 'landIceFreshwaterFlux' in ds_means:
        for prefix, where in regions.values():
            cells = in_interior if prefix == 'interior' else ~in_interior
            ds_volume[f'{prefix}MeltVolume'] = (
                'Time',
                seconds
                * _melt_rate(ds_means, area.where(cells, 0.0), ref_density),
            )
            ds_volume[f'{prefix}MeltVolume'].attrs = dict(
                long_name=f'volume added by melt {where}', units='m3'
            )

    if (
        'frazilLayerThicknessTendency' in ds_means
        and land_ice_mask is not None
    ):
        parts = _frazil_regions(interior, restoring, land_ice_mask)
        for name, cells, where in parts:
            ds_volume[name] = (
                'Time',
                seconds * _frazil_rate(ds_means, area.where(cells, 0.0)),
            )
            ds_volume[name].attrs = dict(
                long_name=f'volume added by frazil {where}', units='m3'
            )

    if 'normalLayerThicknessFlux' in ds_means:
        cells_on_edge = ds_mesh.cellsOnEdge.values - 1
        both = np.all(cells_on_edge >= 0, axis=1)
        first = np.where(both, cells_on_edge[:, 0], 0)
        second = np.where(both, cells_on_edge[:, 1], 0)
        edges = np.flatnonzero(
            np.logical_and(both, interior[first] != interior[second])
        )
        # the normal points from the edge's first cell to its second, so
        # the flux is out of the interior where the first cell is in it
        sign = np.where(interior[first[edges]], 1.0, -1.0)
        flux = _without_fill(ds_means.normalLayerThicknessFlux).isel(
            nEdges=edges
        )
        rate = (
            flux.sum(dim='nVertLevels')
            * xr.DataArray(sign * ds_mesh.dvEdge.values[edges], dims='nEdges')
        ).sum(dim='nEdges')
        ds_volume['outflow'] = ('Time', seconds * rate.values)
        ds_volume.outflow.attrs = dict(
            long_name='transport out of the interior to the tidally forced '
            'cells',
            units='m3',
        )

    if 'tidalDirectLayerThicknessTendency' in ds_means:
        # NaN in a month without it, as before the run wrote it
        ds_volume['tidalForcingVolume'] = (
            'Time',
            seconds
            * _tendency_rate(ds_means.tidalDirectLayerThicknessTendency, area),
        )
        ds_volume.tidalForcingVolume.attrs = dict(
            long_name='volume added by the tidal forcing', units='m3'
        )
    return ds_volume


def _region_volumes(layer_thickness, area, interior):
    """The volume (m3) of the cells outside the tidally forced ones and of
    the forced ones"""
    column = _without_fill(layer_thickness).sum(dim='nVertLevels').values
    volume = column * area
    return float(np.sum(volume[interior])), float(np.sum(volume[~interior]))


def _frazil_regions(interior, restoring, land_ice_mask):
    """
    The regions frazil is split into, each cell in one: the forced cells
    and, outside them, the rest of the restoring strip, under land ice,
    where the mask is 1 as in the ocean's frazil, and the fully wet
    interior, each with the name of its term, its cells and where it is
    """
    in_interior = xr.DataArray(interior, dims='nCells')
    under_ice = xr.DataArray(land_ice_mask == 1, dims='nCells')
    in_strip = xr.zeros_like(in_interior)
    parts = []
    if restoring is not None:
        in_strip = xr.DataArray(restoring, dims='nCells')
        parts.append(
            (
                'interiorStripFrazilVolume',
                in_interior & in_strip,
                'in the restoring strip, outside the tidally forced cells',
            )
        )
    parts.extend(
        [
            (
                'interiorIceFrazilVolume',
                in_interior & ~in_strip & under_ice,
                'outside the tidally forced cells and the restoring '
                'strip, under land ice',
            ),
            (
                'interiorWetFrazilVolume',
                in_interior & ~in_strip & ~under_ice,
                'in the fully wet interior, outside the tidally forced '
                'cells, the restoring strip and land ice',
            ),
            (
                'forcedFrazilVolume',
                ~in_interior,
                'in the tidally forced cells',
            ),
        ]
    )
    return parts


def _melt_rate(ds_means, area, ref_density):
    """
    The volume (m3 s-1) melt adds over the cells with area, in each record:
    its freshwater flux over the reference density, as in MPAS-Ocean
    """
    return (ds_means.landIceFreshwaterFlux * area).sum(
        dim='nCells'
    ).values / ref_density


def _frazil_rate(ds_means, area):
    """
    The volume (m3 s-1) frazil adds over the cells with area, in each
    record, from its thickness tendency, which includes frazil formed in the
    open ocean; NaN in a record without the tendency, as before a run wrote
    it
    """
    return _tendency_rate(ds_means.frazilLayerThicknessTendency, area)


def _column_rate(field, area):
    """
    The volume (m3 s-1) a column-summed thickness tendency, or a freshwater
    flux, adds over the cells with area, in each record; NaN in a record
    without the field, as before a run wrote it
    """
    present = field.notnull().any(dim='nCells').values
    rate = (_without_fill(field) * area).sum(dim='nCells').values
    return np.where(present, rate, np.nan)


def _tendency_rate(tendency, area):
    """
    The volume (m3 s-1) a thickness tendency adds over the cells with area,
    in each record; NaN in a record without the tendency
    """
    present = tendency.notnull().any(dim=['nCells', 'nVertLevels']).values
    rate = (
        (_without_fill(tendency) * area)
        .sum(dim=['nCells', 'nVertLevels'])
        .values
    )
    return np.where(present, rate, np.nan)


def _leave_out_startup_records(ds_stats, startup_days, messages):
    """
    Leave out every field but the ocean's state from the records of the
    daily global statistics at the job starts that wrote them wrong, which
    the analysis then treats as missing
    """
    if not startup_days:
        return ds_stats
    seconds = np.round(86400.0 * xtime_to_days(ds_stats.xtime.values))
    starts = np.round(86400.0 * np.asarray(startup_days))
    at_start = np.isin(seconds, starts)
    if not np.any(at_start):
        return ds_stats
    ds_stats = ds_stats.copy()
    for name in list(ds_stats.data_vars):
        if name in STARTUP_STATE_FIELDS:
            continue
        values = ds_stats[name].values.astype(float)
        values[at_start] = np.nan
        ds_stats[name] = (ds_stats[name].dims, values, ds_stats[name].attrs)
    messages.append(
        'The fluxes in the global statistics at the start of each job that '
        'wrote them on startup are left out as missing.'
    )
    return ds_stats


def _restores_tracers(run):
    """Whether a run's namelist turns on the interior restoring of its
    active tracers"""
    # E3SM writes the namelist's options in lower case
    for option in [
        'config_use_activeTracers_interior_restoring',
        'config_use_activetracers_interior_restoring',
    ]:
        try:
            value = run.namelist_option(option)
        except KeyError:
            continue
        return value.strip().strip('\'"').lower() in ('.true.', 'true', 't')
    return False


def _standalone_option(run, option):
    """A density from a standalone run's namelist, which must have it"""
    try:
        return fortran_float(run.namelist_option(option))
    except KeyError as error:
        raise ValueError(
            f'The standalone run in {run.work_dir} has no {option} in its '
            f'namelist.  Standalone runs on code that takes it from the '
            f"Physical Constants Dictionary instead aren't supported yet."
        ) from error


def _has_tidal_forcing(run):
    """Whether a run's namelist turns on tidal forcing"""
    try:
        value = run.namelist_option('config_use_tidal_forcing')
    except KeyError:
        return False
    return value.strip().strip('\'"').lower() in ('.true.', 'true', 't')


def read_initial_condition(prefix=''):
    """
    Read a run's initial condition and mesh, which hold its geometry and
    mesh, without a ``Time`` dimension

    Parameters
    ----------
    prefix : str, optional
        A prefix on the local names ``init.nc`` and ``mesh.nc``

    Returns
    -------
    ds_init : xarray.Dataset
        The initial condition with the mesh's variables it lacks
    """
    ds_init = _open_without_time(f'{prefix}{INIT_FILENAME}')
    ds_mesh = _open_without_time(f'{prefix}{MESH_FILENAME}')
    for name, variable in ds_mesh.data_vars.items():
        if name not in ds_init:
            ds_init[name] = variable
    return ds_init


def below_seafloor_check(ds_init):
    """
    A check, for :py:func:`polaris.mpas.read_time_series`, that each field
    in :py:data:`ZERO_BELOW_SEAFLOOR_FIELDS` is zero below the seafloor

    Below the seafloor are the layers below ``maxLevelCell`` in a cell and
    below the shallower of its two cells on an edge, and every layer on an
    edge of the mesh's boundary, as in MPAS-Ocean's ``maxLevelEdgeTop``.
    These fields have no fill value there, so a value that is not zero
    would be summed over layers as if it were in the ocean.

    Parameters
    ----------
    ds_init : xarray.Dataset
        The initial condition and mesh, with ``maxLevelCell`` and
        ``cellsOnEdge``

    Returns
    -------
    check : callable
        A function of a file's fields and the file's name that raises a
        ``ValueError`` naming the field, the file and the number of values
        below the seafloor that are not zero
    """
    max_level_cell = ds_init.maxLevelCell.values
    cells_on_edge = ds_init.cellsOnEdge.values - 1
    on_both = np.all(cells_on_edge >= 0, axis=1)
    cell_levels = max_level_cell[
        np.where(on_both[:, np.newaxis], cells_on_edge, 0)
    ]
    max_level = dict(
        nCells=max_level_cell,
        nEdges=np.where(on_both, cell_levels.min(axis=1), 0),
    )

    def check(ds, filename):
        for name in ZERO_BELOW_SEAFLOOR_FIELDS:
            if name not in ds:
                continue
            field = ds[name]
            location = 'nCells' if 'nCells' in field.dims else 'nEdges'
            levels = np.arange(field.sizes['nVertLevels'])
            below = xr.DataArray(
                levels[np.newaxis, :] >= max_level[location][:, np.newaxis],
                dims=(location, 'nVertLevels'),
            )
            values = field.where(below, 0.0)
            count = int((values != 0.0).sum())
            if count > 0:
                largest = float(np.abs(values).max())
                raise ValueError(
                    f'{name} in {os.path.realpath(filename)} holds {count} '
                    f'value(s) below the seafloor that are not zero, the '
                    f'largest {largest:.3g} in magnitude.  MPAS-Ocean '
                    f'writes no fill value there, so they would be summed '
                    f'as if they were in the ocean.'
                )

    return check


def add_geometry_inputs(step, diagnostics, prefix=''):
    """
    Link the initial condition and mesh of a diagnostics step's run into
    another step

    Parameters
    ----------
    step : polaris.Step
        The step reading them with :py:func:`read_initial_condition`

    diagnostics : RunDiagnostics
        The diagnostics step of the run

    prefix : str, optional
        A prefix on the local names
    """
    for filename in [INIT_FILENAME, MESH_FILENAME]:
        step.add_input_file(
            filename=f'{prefix}{filename}',
            work_dir_target=f'{diagnostics.path}/{filename}',
        )


def isomip_mesh(ds_init):
    """
    Get a copy of the mesh whose cell and vertex coordinates are the
    protocol's, for plotting and for lines of constant x

    Parameters
    ----------
    ds_init : xarray.Dataset
        A dataset with the mesh and ``xIsomipCell``, ``yIsomipCell``,
        ``xIsomipVertex`` and ``yIsomipVertex``

    Returns
    -------
    ds_mesh : xarray.Dataset
        The mesh with ``xCell``, ``yCell``, ``xVertex`` and ``yVertex`` in
        the protocol's coordinates, in m
    """
    ds_mesh = ds_init.copy()
    for location in ['Cell', 'Vertex']:
        for coord in ['x', 'y']:
            ds_mesh[f'{coord}{location}'] = ds_init[f'{coord}Isomip{location}']
        ds_mesh[f'z{location}'] = xr.zeros_like(ds_mesh[f'x{location}'])
    ds_mesh.attrs['on_a_sphere'] = 'NO'
    ds_mesh.attrs['is_periodic'] = 'NO'
    return ds_mesh


def compute_time_means(ds):
    """
    Compute the means of monthly fields over several months

    The ocean's state, each field in :py:data:`WET_MEAN_WEIGHTS`, is
    averaged over the months its column is wet, weighted by the thickness
    of its layer for a field on layers.  A column that is wet in no month
    holds only the thin film and keeps its plain mean.  Other fields, such
    as fluxes and transports, are averaged over all months.

    Parameters
    ----------
    ds : xarray.Dataset
        Monthly fields with a ``Time`` dimension and ``wetColumn``, whether
        each column is wet in each month

    Returns
    -------
    ds_mean : xarray.Dataset
        The means, with ``filmColumn``, the columns wet in no month, and
        ``partlyWetColumn``, those wet in only some months
    """
    wet = ds.wetColumn > 0
    ds_mean = ds.drop_vars('wetColumn').mean(dim='Time')
    for name, weight in WET_MEAN_WEIGHTS.items():
        if name in ds:
            ds_mean[name] = compute_wet_time_mean(
                ds[name], wet, None if weight is None else ds[weight]
            )
    count = wet.sum(dim='Time')
    ds_mean['filmColumn'] = (count == 0).astype(np.int8)
    ds_mean.filmColumn.attrs = dict(
        long_name=(
            'columns under grounded ice, or thinner than twice the minimum '
            'thickness of each of their active layers, in every month'
        )
    )
    ds_mean['partlyWetColumn'] = np.logical_and(
        count > 0, count < ds.sizes['Time']
    ).astype(np.int8)
    ds_mean.partlyWetColumn.attrs = dict(
        long_name='columns wet in only some months, whose means take those'
    )
    return ds_mean


def _open_without_time(filename):
    """Open a file, dropping a Time dimension of length one"""
    ds = xr.open_dataset(filename, decode_times=False)
    if 'Time' in ds.dims:
        ds = ds.isel(Time=0)
    return ds


def _geometry(ds, ds_init):
    """
    The land-ice geometry: from the monthly means where the geometry moves,
    otherwise from the initial condition
    """
    geometry = dict()
    for name, init_name in [
        ('landIceFraction', 'landIceFraction'),
        ('landIceFloatingFraction', 'landIceFloatingFraction'),
        ('landIceDraftForSsh', 'landIceDraft'),
    ]:
        if name in ds:
            geometry[init_name] = ds[name]
        else:
            geometry[init_name] = ds_init[init_name]
    return geometry


def _add_bottom_values(ds, ds_init):
    """Add the temperature, salinity and thickness of each column's bottom
    layer"""
    bottom = ds_init.maxLevelCell - 1
    for name in ['temperature', 'salinity', 'layerThickness']:
        ds[f'{name}Bottom'] = ds[name].isel(nVertLevels=bottom)
    return ds


def _add_wet_columns(ds, ds_init, geometry, min_thickness):
    """Add whether each column is wet, rather than holding only the thin
    film, in each month"""
    level_count = ds_init.maxLevelCell - ds_init.minLevelCell + 1
    film = get_film_columns(
        ds.ssh,
        ds_init.bottomDepth,
        level_count,
        geometry['landIceFraction'],
        geometry['landIceFloatingFraction'],
        min_thickness,
    )
    ds['wetColumn'] = np.logical_not(film).astype(np.int8)
    ds.wetColumn.attrs = dict(
        long_name='whether the column is wet, rather than holding only the '
        'thin film'
    )
    return ds


def _time_series(
    ds,
    ds_init,
    geometry,
    deep_draft,
    min_thickness,
    min_floating_fraction,
    restoring_x,
    ref_density,
):
    """Compute the monthly time series"""
    area = ds_init.areaCell
    ds_series = compute_melt_diagnostics(
        area,
        ds,
        geometry['landIceFloatingFraction'],
        draft=geometry['landIceDraft'],
        deep_draft=deep_draft,
    )
    thickness = ds.layerThickness
    volume = (thickness * area).sum(dim=['nCells', 'nVertLevels'])
    ds_series['oceanVolume'] = volume
    ds_series.oceanVolume.attrs = dict(long_name='ocean volume', units='m3')
    for name, units in [('temperature', 'degC'), ('salinity', 'PSU')]:
        total = (ds[name] * thickness * area).sum(
            dim=['nCells', 'nVertLevels']
        )
        ds_series[f'mean{name.capitalize()}'] = total / volume
        ds_series[f'mean{name.capitalize()}'].attrs = dict(
            long_name=f'mean {name}', units=units
        )
    level_count = ds_init.maxLevelCell - ds_init.minLevelCell + 1
    ds_film = compute_thin_film_diagnostics(
        area,
        ds.ssh,
        ds_init.bottomDepth,
        level_count,
        geometry['landIceFraction'],
        geometry['landIceFloatingFraction'],
        min_thickness,
    )
    ds_ssh = compute_open_ocean_ssh_diagnostics(
        area,
        ds_init.xIsomipCell,
        ds.ssh,
        ds.density,
        thickness,
        ds_init.minLevelCell,
        ds_init.maxLevelCell,
        geometry['landIceFraction'],
        restoring_x,
        ref_density,
    )
    datasets = [ds_series, ds_film, ds_ssh]
    if 'landIceGlcFloatingFraction' in ds:
        # only a coupled run has the land-ice model's floating fraction
        datasets.append(
            compute_grounding_line_band_diagnostics(
                area,
                ds_init.xCell,
                ds_init.yCell,
                ds.landIceFreshwaterFlux,
                geometry['landIceFloatingFraction'],
                ds.landIceGlcFloatingFraction,
                min_floating_fraction,
            )
        )
        datasets.append(
            compute_flux_sent_to_land_ice(
                area,
                ds,
                geometry['landIceFraction'],
                ds.landIceGlcFloatingFraction,
                min_floating_fraction,
            )
        )
    return xr.merge(datasets)


def _streamfunction_strengths(
    ds, ds_init, geometry, dx, dz, restoring_x, bottom_slab
):
    """
    The range under the ice of the barotropic and overturning
    streamfunctions in each month, the barotropic streamfunction's
    extremum in the open ocean, and the open ocean's mean geostrophic
    height of the flow in a slab above the seafloor
    """
    floating = geometry['landIceFloatingFraction'] > 0.0
    land_ice_fraction = geometry['landIceFraction']
    open_ocean = get_open_ocean_mask(
        ds_init.xIsomipCell, land_ice_fraction, restoring_x
    )
    restoring = np.logical_and(
        land_ice_fraction == 0.0, ds_init.xIsomipCell >= restoring_x
    )
    seafloor = -float(
        ds_init.bottomDepth.where(np.logical_or(open_ocean, restoring)).max()
    )
    bsf_range = []
    osf_range = []
    gyre = []
    gyre_max = []
    gyre_min = []
    bottom_height = []
    # the overturning of all the months at once, each month's elevations
    # ending at its own top, as when computed alone
    osf_months = _overturning(ds, ds_init, dx, dz)
    for t_index in range(ds.sizes['Time']):
        ds_month = ds.isel(Time=slice(t_index, t_index + 1))
        floating_month = floating
        if 'Time' in floating.dims:
            floating_month = floating.isel(Time=t_index)
        open_month = open_ocean
        restoring_month = restoring
        if 'Time' in open_ocean.dims:
            open_month = open_ocean.isel(Time=t_index)
            restoring_month = restoring.isel(Time=t_index)
        bsf_cell = _cell_mean_of_vertices(
            ds_init, _barotropic_streamfunction(ds_init, ds_month.isel(Time=0))
        )
        bsf_range.append(_range_where(bsf_cell, floating_month))
        gyre.append(_extremum_where(bsf_cell, open_month))
        gyre_max.append(float(bsf_cell.where(open_month).max()))
        gyre_min.append(float(bsf_cell.where(open_month).min()))
        height = _bottom_geostrophic_height(
            ds_init, ds_month.isel(Time=0), seafloor, bottom_slab
        )
        bottom_height.append(
            _area_mean_where(height, ds_init.areaCell, open_month)
            - _area_mean_where(height, ds_init.areaCell, restoring_month)
        )
        osf = osf_months.isel(Time=t_index)
        under_ice = osf.x <= _ice_front_x(ds_init, floating_month)
        osf_range.append(_range_where(osf, under_ice))
    ds_strength = xr.Dataset()
    ds_strength['barotropicStrength'] = ('Time', np.array(bsf_range))
    ds_strength['overturningStrength'] = ('Time', np.array(osf_range))
    ds_strength['openOceanGyreStrength'] = ('Time', np.array(gyre))
    ds_strength['openOceanGyreMax'] = ('Time', np.array(gyre_max))
    ds_strength['openOceanGyreMin'] = ('Time', np.array(gyre_min))
    ds_strength['openOceanBottomGeostrophicSsh'] = (
        'Time',
        np.array(bottom_height),
    )
    ds_strength.barotropicStrength.attrs = dict(
        long_name='range of the barotropic streamfunction under the ice',
        units='Sv',
    )
    ds_strength.overturningStrength.attrs = dict(
        long_name='range of the overturning streamfunction under the ice',
        units='Sv',
        method=(
            'normalLayerThicknessFlux'
            if 'normalLayerThicknessFlux' in ds
            else 'monthly means of velocity and thickness'
        ),
    )
    ds_strength.openOceanGyreStrength.attrs = dict(
        long_name=(
            'the barotropic streamfunction of largest magnitude in the open '
            'ocean'
        ),
        units='Sv',
    )
    ds_strength.openOceanGyreMax.attrs = dict(
        long_name='the largest barotropic streamfunction in the open ocean',
        units='Sv',
    )
    ds_strength.openOceanGyreMin.attrs = dict(
        long_name='the smallest barotropic streamfunction in the open ocean',
        units='Sv',
    )
    ds_strength.openOceanBottomGeostrophicSsh.attrs = dict(
        long_name=(
            "the open ocean's mean geostrophic height of the flow above the "
            "seafloor, relative to the restoring region's"
        ),
        units='m',
    )
    return ds_strength


def _time_mean(ds, ds_init, geometry, draft_bin_width, dx, dz):
    """
    Compute the time means of maps and sections over the given months: the
    ocean's state over the months each column is wet, the fluxes and
    transports over all months
    """
    # the plain means, for the transports
    ds_all = ds.mean(dim='Time')
    ds_mean = compute_time_means(ds)
    floating_fraction = geometry['landIceFloatingFraction']
    if 'Time' in floating_fraction.dims:
        floating_fraction = floating_fraction.mean(dim='Time')
    land_ice_fraction = geometry['landIceFraction']
    if 'Time' in land_ice_fraction.dims:
        land_ice_fraction = land_ice_fraction.mean(dim='Time')
    draft = geometry['landIceDraft']
    if 'Time' in draft.dims:
        draft = draft.mean(dim='Time')

    ds_out = xr.Dataset()
    ds_out['meltRate'] = compute_melt_rate(ds_mean.landIceFreshwaterFlux)
    ds_out['thermalDriving'] = compute_thermal_driving(ds_mean)
    ds_out['halineDriving'] = compute_haline_driving(ds_mean)
    for name in [
        'landIceFrictionVelocity',
        'ssh',
        'temperatureBottom',
        'salinityBottom',
        'temperature',
        'salinity',
        'layerThickness',
    ]:
        ds_out[name] = ds_mean[name]
    ds_out['landIceFloatingFraction'] = floating_fraction
    ds_out['landIceFraction'] = land_ice_fraction
    ds_out['filmColumn'] = ds_mean.filmColumn
    ds_out['partlyWetColumn'] = ds_mean.partlyWetColumn
    top = ds_init.minLevelCell - 1
    for name, velocity in [
        ('uBoundaryLayer', 'velocityZonal'),
        ('vBoundaryLayer', 'velocityMeridional'),
    ]:
        ds_out[name] = ds_mean[velocity].isel(nVertLevels=top)
        ds_out[name].attrs = dict(
            long_name=f'{velocity} in the top layer', units='m s-1'
        )
    ds_out['iceDraft'] = draft
    ds_out.iceDraft.attrs = dict(long_name='ice draft', units='m')
    ds_out['bathymetry'] = -ds_init.bottomDepth
    ds_out.bathymetry.attrs = dict(
        long_name='elevation of the seafloor', units='m'
    )
    ds_out['barotropicStreamfunction'] = _barotropic_streamfunction(
        ds_init, ds_all
    )
    ds_out['overturningStreamfunction'] = _overturning(
        ds_all.expand_dims('Time'), ds_init, dx, dz
    ).isel(Time=0)

    ds_bins = compute_melt_rate_by_draft(
        ds_init.areaCell,
        ds_mean.landIceFreshwaterFlux,
        floating_fraction,
        draft,
        bin_width=draft_bin_width,
    )
    ds_out['meltRateByDraft'] = ds_bins.meanMeltRate
    ds_out['floatingAreaByDraft'] = ds_bins.floatingArea
    return ds_out


def _monthly_maps(ds):
    """The fields compared map by map between runs, in each month"""
    ds_maps = xr.Dataset()
    ds_maps['meltRate'] = compute_melt_rate(ds.landIceFreshwaterFlux)
    ds_maps['thermalDriving'] = compute_thermal_driving(ds)
    for name in [
        'landIceFrictionVelocity',
        'ssh',
        'temperatureBottom',
        'salinityBottom',
        'layerThicknessBottom',
    ]:
        ds_maps[name] = ds[name]
    ds_maps = ds_maps.astype('float32')
    # whether each column is wet, for means over several months
    ds_maps['wetColumn'] = ds.wetColumn
    return ds_maps


def _barotropic_streamfunction(ds_init, ds_month):
    """The barotropic streamfunction (Sv) on vertices, zero on the outer
    boundary"""
    return compute_barotropic_streamfunction(
        ds_init, ds_month, prefix='', quiet=True
    ).rename('barotropicStreamfunction')


def _bottom_geostrophic_height(ds_init, ds_month, seafloor, slab):
    """
    The geostrophic height (m) of the mean flow in a slab of the given
    thickness (m) above the seafloor at the given elevation (m), on cells
    """
    # mpas_tools keeps the layers whose middle is at or below min_depth
    # and at or above max_depth
    psi = compute_barotropic_streamfunction(
        ds_init,
        ds_month,
        prefix='',
        quiet=True,
        min_depth=seafloor + slab,
        max_depth=seafloor,
    )
    psi_cell = _cell_mean_of_vertices(ds_init, psi)
    gravity = get_constant('standard_acceleration_of_gravity')
    return ds_init.fCell * 1e6 * psi_cell / (gravity * slab)


def _area_mean_where(field, area_cell, mask):
    """The area-weighted mean of a field where a mask is true"""
    weights = area_cell.where(mask, 0.0)
    return float((field * weights).sum() / weights.sum())


def _cell_mean_of_vertices(ds_init, field_vertex):
    """Average a field on vertices to the cells"""
    vertices = ds_init.verticesOnCell - 1
    valid = vertices >= 0
    values = field_vertex.isel(nVertices=vertices.where(valid, 0))
    return values.where(valid).mean(dim='maxEdges')


def _overturning(ds, ds_init, dx, dz):
    """
    The overturning streamfunction (Sv) across lines of constant x, in the
    protocol's coordinates, at elevations shared by every line, integrated
    up from the seafloor: from the mean layer thickness flux across each
    edge where the means hold it, and otherwise from the means of velocity
    and thickness
    """
    top = dz * np.ceil(max(float(ds.ssh.max()), 0.0) / dz)
    bottom = -dz * np.ceil(float(ds_init.bottomDepth.max()) / dz)
    z = top - dz * np.arange(int(round((top - bottom) / dz)) + 1)
    thickness = _with_nan(ds.layerThickness)
    has_flux = 'normalLayerThicknessFlux' in ds
    if has_flux:
        layer_flux = _without_fill(ds.normalLayerThicknessFlux)

    columns = []
    for x_line, line in _overturning_lines(ds_init, dx):
        if has_flux:
            transport = (
                layer_flux.isel(nEdges=line.edgeIndex)
                * line.sign
                * line.dvEdge
            )
        else:
            transport = compute_line_transport(
                line, ds.normalVelocity, thickness.fillna(0.0)
            )
        z_top, z_bottom = compute_line_interfaces(line, ds.ssh, thickness)
        osf = compute_overturning_from_edge_transport(
            transport, z_top, z_bottom, z
        )
        # elevations above the water or below it on this line are not ocean
        wet = z_top > z_bottom
        water_top = z_top.where(wet).max(dim=['nLineEdges', 'nVertLevels'])
        water_bottom = z_bottom.where(wet).min(
            dim=['nLineEdges', 'nVertLevels']
        )
        in_water = np.logical_and(
            osf.zInterface <= water_top + dz,
            osf.zInterface >= water_bottom - dz,
        )
        osf = osf.where(in_water)
        columns.append(osf.expand_dims(x=[1e-3 * x_line]))
    overturning = 1e-6 * xr.concat(columns, dim='x')
    overturning = overturning.transpose('Time', 'nZInterfaces', 'x')
    # each month's elevations end at the top it would have alone
    ssh_max = ds.ssh.max(
        dim=[dim for dim in ds.ssh.dims if dim != 'Time']
    ).astype(float)
    month_top = dz * np.ceil(np.maximum(ssh_max, 0.0) / dz)
    overturning = overturning.where(overturning.zInterface <= month_top)
    overturning.attrs = dict(
        long_name=(
            'overturning streamfunction, minus the transport toward '
            'increasing x below each elevation'
        ),
        units='Sv',
        method=(
            'normalLayerThicknessFlux'
            if has_flux
            else 'monthly means of velocity and thickness'
        ),
    )
    overturning.x.attrs = dict(long_name='x', units='km')
    overturning.zInterface.attrs = dict(long_name='elevation', units='m')
    return overturning.rename('overturningStreamfunction')


def _overturning_lines(ds_init, dx):
    """
    The lines of constant x, in the protocol's coordinates, across which
    the overturning is computed, each with the edges it crosses
    """
    ds_mesh = isomip_mesh(ds_init)
    x_min = float(ds_mesh.xCell.min())
    x_max = float(ds_mesh.xCell.max())
    x_lines = dx * np.arange(np.floor(x_min / dx) + 1, np.ceil(x_max / dx))
    lines = []
    for x_line in x_lines:
        line = get_line_edges(ds_mesh, 'x', x_line)
        if line.sizes['nLineEdges'] > 0:
            lines.append((x_line, line))
    return lines


def _ice_front_x(ds_init, floating):
    """The largest x (km) of any floating cell"""
    x_cell = 1e-3 * ds_init.xIsomipCell
    return float(x_cell.where(floating).max())


def _range_where(field, mask):
    """The range of a field where a mask is true"""
    values = field.where(mask)
    return float(values.max() - values.min())


def _extremum_where(field, mask):
    """The value of largest magnitude of a field where a mask is true"""
    values = field.where(mask, 0.0)
    return float(values.isel(nCells=int(np.abs(values.values).argmax())))


def _start_date(ds, t_index):
    """The start of a month of monthly means, as YYYY-MM"""
    xtime = ds.xtime_startMonthly.isel(Time=t_index).values.item()
    if isinstance(xtime, bytes):
        xtime = xtime.decode()
    return xtime.strip()[:7]


def _add_time(ds_out, ds):
    """Add the middle of each month, in model years"""
    years = []
    for t_index in range(ds.sizes['Time']):
        date = _start_date(ds, t_index)
        year, month = int(date[:4]), int(date[5:7])
        years.append(year + (month - 0.5) / 12.0)
    ds_out = ds_out.assign_coords(time=('Time', np.array(years)))
    ds_out.time.attrs = dict(
        long_name='model year at the middle of the month', units='years'
    )
    return ds_out


def _without_fill(field):
    """A monthly mean with the fill value of invalid layers set to zero"""
    return field.where(np.abs(field) < 1e30, 0.0)


def _with_nan(field):
    """A monthly mean with the fill value of invalid layers set to NaN"""
    return field.where(np.abs(field) < 1e30)
