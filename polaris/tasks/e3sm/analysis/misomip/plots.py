import os
import re

import matplotlib
import numpy as np
import xarray as xr
from matplotlib.collections import PolyCollection, QuadMesh
from matplotlib.colors import BoundaryNorm
from matplotlib.figure import Figure
from matplotlib.patches import Patch
from mpas_tools.io import write_netcdf
from mpas_tools.ocean.viz.transect import compute_transect, plot_transect

from polaris.analysis.product_step import ProductStep
from polaris.e3sm.analysis.calendar import (
    MODEL_YEAR_LABEL,
    days_to_model_year,
)
from polaris.e3sm.analysis.runs import E3smRun
from polaris.tasks.e3sm.analysis.misomip.centerline import (
    MOSTLY_ICE_FRACTION,
    MOSTLY_ICE_LABEL,
    SectionColors,
    plot_centerline_movie,
    plot_centerline_sections,
    plot_melt_movie,
    plot_snapshots,
)
from polaris.tasks.e3sm.analysis.misomip.colors import get_signed_colors
from polaris.tasks.e3sm.analysis.misomip.diagnostics import (
    CENTERLINE_FILENAME,
    DAILY_MELT_FILENAME,
    LANDICE_FILENAME,
    LANDICE_INIT_FILENAME,
    PEAK_SPEED_FILENAME,
    RESTART_STREAM,
    SECONDS_PER_YEAR,
    SNAPSHOTS_FILENAME,
    TIME_MEAN_FILENAME,
    TIME_SERIES_FILENAME,
    WET_MEAN_WEIGHTS,
    add_geometry_inputs,
    isomip_mesh,
    read_initial_condition,
)
from polaris.tasks.e3sm.analysis.misomip.grounding_line import (
    ocean_grounding_line,
    plot_bottom_hovmoller,
    plot_gl_plan_view,
    plot_gl_zoom,
)
from polaris.tasks.e3sm.analysis.misomip.runs import add_frazil_caption
from polaris.tasks.e3sm.analysis.misomip.wet_dry import (
    find_wet_dry_inputs,
    get_wet_dry_caption,
    read_wet_dry_states,
)
from polaris.viz import mplstyle_context, plot_horiz_field
from polaris.viz.planar import plot_mask_boundary
from polaris.viz.time_series import Series, plot_time_series

#: The series of the ocean's frazil under the ice, whose products are
#: captioned where a run overstates it
FRAZIL_SERIES = {'totalFrazilFlux'}

#: The time series plotted for each run: the gallery, the file's stem, the
#: title, the y label, and each variable with its scale and label.  A
#: variable a run lacks, such as one only a coupled run has, is left out.
TIME_SERIES: list[tuple[str, str, str, str, list[tuple]]] = [
    (
        'melt',
        'total_melt_flux',
        'Total melt flux and frazil under the ice',
        'freshwater flux (Gt yr$^{-1}$)',
        [
            ('totalMeltFlux', SECONDS_PER_YEAR * 1e-12, 'melt'),
            (
                'totalFrazilFlux',
                SECONDS_PER_YEAR * 1e-12,
                'frazil under the ice',
            ),
        ],
    ),
    (
        'melt',
        'mean_melt_rate',
        'Mean melt rate over the ice base (no frazil)',
        'melt rate, water equivalent (m yr$^{-1}$)',
        [
            ('meanMeltRate', SECONDS_PER_YEAR, 'all of the ice base'),
            ('meanMeltRateDeep', SECONDS_PER_YEAR, 'draft below 300 m'),
        ],
    ),
    (
        'melt',
        'mean_thermal_driving',
        'Mean thermal driving',
        r'thermal driving ($^\circ$C)',
        [('meanThermalDriving', 1.0, None)],
    ),
    (
        'melt',
        'mean_friction_velocity',
        'Mean friction velocity',
        'friction velocity (m s$^{-1}$)',
        [('meanFrictionVelocity', 1.0, None)],
    ),
    (
        'circulation',
        'streamfunction_strengths',
        'Range of the streamfunctions under the ice',
        'range (Sv)',
        [
            ('barotropicStrength', 1.0, 'barotropic'),
            ('overturningStrength', 1.0, 'overturning'),
        ],
    ),
    (
        'sea_surface_height',
        'open_ocean_ssh_residual',
        'SSH of the open ocean above the restoring region',
        'height (cm)',
        [
            ('openOceanSshAboveRestoring', 100.0, 'SSH'),
            ('openOceanDensityImpliedSsh', 100.0, 'implied by density'),
            ('openOceanSshResidual', 100.0, 'residual'),
        ],
    ),
    (
        'sea_surface_height',
        'open_ocean_ssh_offset',
        'Residual SSH of the open ocean: gyres and offset',
        'height (cm)',
        [
            ('openOceanSshResidual', 100.0, 'residual'),
            (
                'openOceanBottomGeostrophicSsh',
                100.0,
                'geostrophic height of the bottom flow',
            ),
            ('openOceanSshOffset', 100.0, 'offset'),
        ],
    ),
    (
        'circulation',
        'open_ocean_gyre_strength',
        'Gyres in the open ocean',
        'barotropic streamfunction (Sv)',
        [
            ('openOceanGyreMax', 1.0, 'largest'),
            ('openOceanGyreMin', 1.0, 'smallest'),
        ],
    ),
    (
        'water_masses',
        'mean_temperature',
        'Mean temperature',
        r'temperature ($^\circ$C)',
        [('meanTemperature', 1.0, None)],
    ),
    (
        'water_masses',
        'mean_salinity',
        'Mean salinity',
        'salinity (PSU)',
        [('meanSalinity', 1.0, None)],
    ),
    (
        'water_masses',
        'ocean_volume',
        'Ocean volume',
        'volume (km$^3$)',
        [('oceanVolume', 1e-9, None)],
    ),
    (
        'thin_film',
        'dry_area',
        'Area of dry columns under grounded ice',
        'area (km$^2$)',
        [('dryAreaUnderGroundedIce', 1e-6, None)],
    ),
    (
        'sea_surface_height',
        'open_ocean_ssh',
        'Mean sea-surface height of the open ocean',
        'SSH (m)',
        [('openOceanMeanSsh', 1.0, None)],
    ),
    (
        'thin_film',
        'grounding_line_band',
        'Floating ice the ocean treats as grounded',
        'fraction (%)',
        [
            (
                'bandFloatingAreaFraction',
                100.0,
                "of the land-ice model's floating area",
            ),
            ('bandMissedMeltFraction', 100.0, 'of the melt (estimate)'),
        ],
    ),
]

#: MALI's restart at the start of a run that continues from another
#: experiment's, which its thickness changes are from
LANDICE_START_FILENAME = 'landice_start.nc'

#: The maps whose sign matters, and the kind of colors each takes, which
#: replace the colormap in ``MAPS``
SIGNED_MAPS = {'meltRate': 'melt', 'thermalDriving': 'thermal_driving'}

#: The maps of time means plotted for each run: the gallery, the variable,
#: the title, the scale, the color bar's label, the colormap, and where the
#: field is shown: ``floating`` under floating ice, ``ice`` under the ice,
#: the thin film included, ``mostly_ice`` where ice covers at least
#: ``MOSTLY_ICE_FRACTION`` of the cell, ``open`` where there is no land ice
#: or ``all``
MAPS = [
    (
        'melt',
        'meltRate',
        'Melt rate, water equivalent (no frazil)',
        SECONDS_PER_YEAR,
        'm yr$^{-1}$',
        'cmo.amp',
        'ice',
    ),
    (
        'melt',
        'thermalDriving',
        'Thermal driving',
        1.0,
        r'$^\circ$C',
        'cmo.thermal',
        'mostly_ice',
    ),
    (
        'melt',
        'halineDriving',
        'Haline driving',
        1.0,
        'PSU',
        'cmo.haline',
        'floating',
    ),
    (
        'melt',
        'landIceFrictionVelocity',
        'Friction velocity',
        1.0,
        'm s$^{-1}$',
        'cmo.speed',
        'floating',
    ),
    (
        'circulation',
        'uBoundaryLayer',
        'Velocity in x in the top layer under the ice',
        1.0,
        'm s$^{-1}$',
        'cmo.balance',
        'floating',
    ),
    (
        'circulation',
        'vBoundaryLayer',
        'Velocity in y in the top layer under the ice',
        1.0,
        'm s$^{-1}$',
        'cmo.balance',
        'floating',
    ),
    (
        'circulation',
        'barotropicStreamfunction',
        'Barotropic streamfunction',
        1.0,
        'Sv',
        'cmo.curl',
        'all',
    ),
    (
        'water_masses',
        'temperatureBottom',
        'Bottom temperature',
        1.0,
        r'$^\circ$C',
        'cmo.thermal',
        'all',
    ),
    (
        'water_masses',
        'salinityBottom',
        'Bottom salinity',
        1.0,
        'PSU',
        'cmo.haline',
        'all',
    ),
    (
        'sea_surface_height',
        'ssh',
        'Sea-surface height where there is no land ice',
        1.0,
        'm',
        'cmo.deep_r',
        'open',
    ),
    (
        'geometry',
        'iceDraft',
        'Ice draft',
        1.0,
        'm',
        'cmo.deep_r',
        'all',
    ),
    (
        'geometry',
        'bathymetry',
        'Bathymetry',
        1.0,
        'm',
        'cmo.deep_r',
        'all',
    ),
]

#: The option in ``[misomip_analysis_color_ranges]`` for each field plotted
#: in maps and sections
#: The maps whose color range from the data includes the thin film, so its
#: water below freezing shows in the range's colors
FILM_IN_RANGE = {'thermalDriving'}

RANGE_OPTIONS = {
    'meltRate': 'melt_rate',
    'thermalDriving': 'thermal_driving',
    'halineDriving': 'haline_driving',
    'landIceFrictionVelocity': 'friction_velocity',
    'uBoundaryLayer': 'boundary_layer_velocity',
    'vBoundaryLayer': 'boundary_layer_velocity',
    'barotropicStreamfunction': 'barotropic_streamfunction',
    'overturningStreamfunction': 'overturning_streamfunction',
    'temperature': 'temperature',
    'temperatureBottom': 'temperature',
    'salinity': 'salinity',
    'salinityBottom': 'salinity',
    'ssh': 'ssh',
    'iceDraft': 'ice_draft',
    'bathymetry': 'bathymetry',
}

#: The fields whose color range, when it comes from the data, is centered
#: on zero
SYMMETRIC_FIELDS = {
    'uBoundaryLayer',
    'vBoundaryLayer',
    'overturningStreamfunction',
}

#: The time series of the ice sheet: the variable, the file's stem, the
#: title, the y label and the scale
LANDICE_SERIES = [
    ('iceVolume', 'ice_volume', 'Ice volume', 'volume (km$^3$)', 1e-9),
    (
        'iceVAF',
        'volume_above_flotation',
        'Volume above flotation',
        'volume (km$^3$)',
        1e-9,
    ),
    (
        'groundedArea',
        'grounded_area',
        'Grounded area',
        'area (km$^2$)',
        1e-6,
    ),
    (
        'xGL',
        'grounding_line_position',
        'Grounding line along the section',
        'x (km)',
        1e-3,
    ),
]

#: The maps and sections of the ocean's state, whose time means take only
#: the months each column is wet
WET_MEAN_FIELDS = set(WET_MEAN_WEIGHTS) | {'uBoundaryLayer', 'vBoundaryLayer'}

#: The legend entry and caption of the columns wet in only some months
HATCH_LABEL = 'hatched: wet in only some months'

#: The hatching of the columns wet in only some months, dense and outlined
#: so that a single small cell shows it
HATCH = '//////'
HATCH_COLOR = 'black'
HATCH_LINEWIDTH = 0.8

#: The sections plotted: the variable, the title, the color bar's label and
#: the colormap
SECTION_FIELDS = [
    ('temperature', 'Temperature', r'$^\circ$C', 'cmo.thermal'),
    ('salinity', 'Salinity', 'PSU', 'cmo.haline'),
]


class RunPlots(ProductStep):
    """
    A step that plots the diagnostics of one run of a MISOMIP experiment

    Attributes
    ----------
    kind : str
        The kind of run, ``e3sm`` or ``standalone``, which is the products'
        group

    label : str
        A short description of the run for plot titles

    has_peak_speed : bool
        Whether the run's peak speed is plotted

    has_daily_melt : bool
        Whether the movie of the daily melt is made

    landice_densities : tuple of float
        MALI's ice and ocean densities (kg m-3), where MALI ran

    has_landice : bool
        Whether the run has MALI output to plot

    frazil_overstated : str or None
        When the run stopped overstating the ocean's frazil under the ice
        (``YYYY-MM-DD`` or ``never``), if it does in the months analyzed

    continued_case_dir : str or None
        The case directory of a run that continues from another
        experiment's, whose MALI starts from its restart at the case's
        start, where MALI ran

    landice_start_date : str or None
        The date MALI's thickness changes are from, where it isn't the
        start of year 1: the start of a run that continues from another
        experiment's
    """

    def __init__(
        self, component, subdir, diagnostics, kind, label, configured_run
    ):
        """
        Create the step

        Parameters
        ----------
        component : polaris.Component
            The component the step belongs to

        subdir : str
            The subdirectory for the step

        diagnostics : RunDiagnostics
            The step whose diagnostics are plotted

        kind : str
            The kind of run

        label : str
            A short description of the run for plot titles

        configured_run : polaris.tasks.e3sm.analysis.misomip.runs.ConfiguredRun
            The run, for the files of its wet and dry cells
        """
        super().__init__(
            component=component,
            name=f'{kind}_plots',
            subdir=subdir,
            ntasks=1,
            cpus_per_task=1,
        )
        self.kind = kind
        self.label = label
        add_geometry_inputs(self, diagnostics)
        for filename in [TIME_SERIES_FILENAME, TIME_MEAN_FILENAME]:
            self.add_input_file(
                filename=filename,
                work_dir_target=f'{diagnostics.path}/{filename}',
            )
        self.has_peak_speed = diagnostics.has_peak_speed
        if self.has_peak_speed:
            self.add_input_file(
                filename=PEAK_SPEED_FILENAME,
                work_dir_target=f'{diagnostics.path}/{PEAK_SPEED_FILENAME}',
            )
        for filename in [CENTERLINE_FILENAME, SNAPSHOTS_FILENAME]:
            self.add_input_file(
                filename=filename,
                work_dir_target=f'{diagnostics.path}/{filename}',
            )
        self.has_daily_melt = bool(diagnostics.daily_mean_filenames)
        if self.has_daily_melt:
            self.add_input_file(
                filename=DAILY_MELT_FILENAME,
                work_dir_target=f'{diagnostics.path}/{DAILY_MELT_FILENAME}',
            )
        self.has_landice = bool(diagnostics.landice_filenames)
        self.frazil_overstated = diagnostics.frazil_overstated
        self.landice_densities = diagnostics.densities
        if self.has_landice:
            for filename in [LANDICE_FILENAME, LANDICE_INIT_FILENAME]:
                self.add_input_file(
                    filename=filename,
                    work_dir_target=f'{diagnostics.path}/{filename}',
                )
        self.continued_case_dir = None
        if self.has_landice and configured_run.continues is not None:
            self.continued_case_dir = configured_run.path
        self.landice_start_date = None
        self.wet_dry_filenames = self._add_wet_dry_inputs(configured_run)
        self.add_dependency(diagnostics)

    def setup(self):
        """
        Link MALI's restart at the start of a run that continues from
        another experiment's, its state where the experiment starts
        """
        super().setup()
        self.landice_start_date = None
        if self.continued_case_dir is None:
            return
        landice = E3smRun(self.continued_case_dir, 'mali')
        date = landice.case.start_date
        year, month, day = (int(part) for part in date.split('-'))
        try:
            stream_files = landice.find_stream_files(RESTART_STREAM)
        except ValueError:
            # MALI's streams file has no restarts
            stream_files = []
        restarts = [
            stream_file.path
            for stream_file in stream_files
            if (stream_file.year, stream_file.month, stream_file.day)
            == (year, month, day)
        ]
        if not restarts:
            raise ValueError(
                f'The run in {self.continued_case_dir} continues from '
                f'another experiment on {date}, but MALI has no restart '
                f'then, so its thickness changes since the start of the '
                f'experiment cannot be plotted.'
            )
        self.add_input_file(
            filename=LANDICE_START_FILENAME, target=restarts[0]
        )
        self.landice_start_date = date

    def _add_wet_dry_inputs(self, configured_run):
        """Link the files the run's wet and dry cells are read from"""
        monthly = configured_run.monthly
        inputs = find_wet_dry_inputs(
            configured_run.run,
            monthly,
            start_year=monthly[0].year,
            end_year=monthly[-1].year,
        )
        filenames: dict = dict()
        for kind, paths in inputs.items():
            filenames[kind] = []
            for path in paths:
                filename = os.path.join(
                    'wet_dry', kind, os.path.basename(path)
                )
                self.add_input_file(filename=filename, target=path)
                filenames[kind].append(filename)
        return filenames

    def run(self):
        """
        Plot the diagnostics
        """
        ds_series = xr.open_dataset(TIME_SERIES_FILENAME)
        ds_mean = xr.open_dataset(TIME_MEAN_FILENAME)
        ds_init = read_initial_condition()
        ds_mesh = isomip_mesh(ds_init)
        months = (
            f'{ds_mean.attrs["first_month"]} to {ds_mean.attrs["last_month"]}'
        )

        for gallery, stem, title, ylabel, variables in TIME_SERIES:
            self._plot_series(
                ds_series, gallery, stem, title, ylabel, variables
            )

        floating = ds_mean.landIceFloatingFraction > 0.0
        descriptor = None
        for gallery, name, title, scale, units, cmap, where in MAPS:
            descriptor = self._plot_map(
                ds_mesh,
                ds_mean,
                floating,
                descriptor,
                gallery,
                name,
                f'{title}, {months}',
                scale,
                units,
                cmap,
                where,
            )

        section = self.config['misomip_analysis']
        for axis, value in [
            ('y', section.getfloat('section_y')),
            ('x', section.getfloat('section_x')),
        ]:
            self._plot_sections(ds_mesh, ds_init, ds_mean, axis, value, months)
        self._plot_overturning(ds_mean, months)
        self._plot_melt_by_draft(ds_mean, months)
        if self.has_peak_speed:
            # the times are days, not dates to decode
            ds_speed = xr.open_dataset(
                PEAK_SPEED_FILENAME, decode_times=False, decode_timedelta=False
            )
            self._plot_peak_speed(ds_speed)
        self._plot_centerline_movie(ds_init)
        self._plot_snapshots(ds_init)
        self._plot_grounding_line(ds_init, ds_mean, months)
        if self.has_daily_melt:
            ds_melt = xr.open_dataset(
                DAILY_MELT_FILENAME, decode_times=False, decode_timedelta=False
            )
            if 'meltFlux' in ds_melt:
                wet_dry = read_wet_dry_states(
                    ds_init,
                    self.wet_dry_filenames['restarts'],
                    self.wet_dry_filenames['monthly'],
                    self.wet_dry_filenames['snapshots'],
                )
                plot_melt_movie(
                    ds_init,
                    ds_melt,
                    self.label,
                    'melt_movie.gif',
                    wet_dry=wet_dry,
                )
                title = 'Daily-mean melt rate'
                if wet_dry is not None:
                    title = f'{title}. {get_wet_dry_caption(wet_dry)}'
                self.add_product(
                    plot='melt_movie.gif',
                    group=self.kind,
                    gallery='melt',
                    title=title,
                )
        if self.has_landice:
            # the times are days, not dates to decode
            ds_landice = xr.open_dataset(
                LANDICE_FILENAME, decode_times=False, decode_timedelta=False
            )
            self._plot_landice_series(ds_landice)
            self._plot_grounding_lines(ds_mesh, ds_mean, ds_landice, months)

    def _plot_series(self, ds_series, gallery, stem, title, ylabel, variables):
        """Plot one time series and describe it as a product"""
        series = []
        ds_data = xr.Dataset()
        for name, scale, line_label in variables:
            if name not in ds_series:
                continue
            values = scale_with_units(ds_series[name], scale, ylabel)
            ds_data[name] = values
            series.append(
                Series(
                    time=ds_series.time.values,
                    values=values.values,
                    label=line_label or self.label,
                )
            )
        if not series:
            return
        plot = f'{stem}.png'
        data = f'{stem}.nc'
        plot_time_series(
            series,
            plot,
            ylabel=ylabel,
            xlabel=MODEL_YEAR_LABEL,
            title=f'{title}, {self.label}',
        )
        write_netcdf(ds_data, data)
        if shows_frazil(ds_series, variables):
            title = self._with_frazil_caption(title)
        self.add_product(
            plot=plot, data=data, group=self.kind, gallery=gallery, title=title
        )

    def _with_frazil_caption(self, title):
        """A product's title, with the caption on the ocean's frazil under
        the ice if the run overstates it"""
        return add_frazil_caption(
            title, [(self.label, self.frazil_overstated)]
        )

    def _plot_map(
        self,
        ds_mesh,
        ds_mean,
        floating,
        descriptor,
        gallery,
        name,
        title,
        scale,
        units,
        cmap,
        where,
    ):
        """Plot a map of a time mean and describe it as a product"""
        field = scale_with_units(ds_mean[name], scale, units)
        field.name = name
        mask = None
        counted = None
        hatched = None
        if 'nCells' in field.dims:
            mask = get_map_mask(ds_mean, where)
            counted = get_range_mask(
                ds_mean, mask, include_film=name in FILM_IN_RANGE
            )
            hatched = get_hatched_cells(ds_mean, name, mask)
        vmin, vmax = get_color_range(self.config, name, field, counted)
        norm, ticks = get_color_norm(self.config, name, cmap)
        if name in SIGNED_MAPS:
            cmap, norm, ticks = get_signed_colors(
                SIGNED_MAPS[name], vmin, vmax
            )
        plot = f'{name}_map.png'
        data = f'{name}_map.nc'
        with mplstyle_context():
            fig = Figure(figsize=(10.0, 2.6))
            ax = fig.add_subplot(111)
            descriptor = plot_horiz_field(
                ds_mesh,
                field,
                ax=ax,
                cmap=cmap,
                cmap_title=units,
                field_mask=mask,
                descriptor=descriptor,
                vmin=vmin,
                vmax=vmax,
                norm=norm,
                cbar_ticks=ticks,
            )
            plot_mask_boundary(ax, ds_mesh, floating, linewidth=0.75)
            if hatched is not None:
                _hatch_cells(ax, ds_mesh, hatched)
            ax.set_title(f'{title}, {self.label}')
            fig.savefig(plot, bbox_inches='tight', pad_inches=0.2)
        ds_data = field.to_dataset()
        title = get_map_caption(title, where)
        if hatched is not None:
            ds_data['partlyWetColumn'] = ds_mean.partlyWetColumn
            title = f'{title}; {HATCH_LABEL}'
        write_netcdf(ds_data, data)
        self.add_product(
            plot=plot, data=data, group=self.kind, gallery=gallery, title=title
        )
        return descriptor

    def _plot_sections(self, ds_mesh, ds_init, ds_mean, axis, value, months):
        """Plot temperature and salinity along a line of constant x or y"""
        if axis == 'y':
            x = [float(ds_mesh.xCell.min()), float(ds_mesh.xCell.max())]
            y = [value, value]
            where = f'y = {1e-3 * value:g} km'
            start = x[0]
            distance_label = 'x (km)'
        else:
            y = [float(ds_mesh.yCell.min()), float(ds_mesh.yCell.max())]
            x = [value, value]
            where = f'x = {1e-3 * value:g} km'
            start = y[0]
            distance_label = 'y (km)'
        ds_transect = compute_transect(
            x=xr.DataArray(x, dims=('nPoints',)),
            y=xr.DataArray(y, dims=('nPoints',)),
            ds_horiz_mesh=ds_mesh,
            layer_thickness=ds_mean.layerThickness,
            bottom_depth=ds_init.bottomDepth,
            min_level_cell=ds_init.minLevelCell - 1,
            max_level_cell=ds_init.maxLevelCell - 1,
            spherical=False,
        )
        counted = get_range_mask(ds_mean)
        for name, title, units, cmap in SECTION_FIELDS:
            stem = f'{name}_section_{axis}'
            plot = f'{stem}.png'
            data = f'{stem}.nc'
            field = ds_mean[name]
            vmin, vmax = get_color_range(self.config, name, field, counted)
            norm, ticks = get_color_norm(self.config, name, cmap)
            hatched = get_hatched_cells(ds_mean, name)
            any_hatched = plot_section(
                ds_transect,
                field,
                plot,
                title=f'{title} at {where}, {months}, {self.label}',
                units=units,
                cmap=cmap,
                vmin=vmin,
                vmax=vmax,
                start=start,
                distance_label=distance_label,
                norm=norm,
                ticks=ticks,
                hatched=hatched,
            )
            ds_data = ds_transect.copy()
            ds_data[name] = ds_mean[name]
            caption = f'{title} at {where}'
            if any_hatched:
                ds_data['partlyWetColumn'] = ds_mean.partlyWetColumn
                caption = f'{caption}; {HATCH_LABEL}'
            write_netcdf(ds_data, data)
            self.add_product(
                plot=plot,
                data=data,
                group=self.kind,
                gallery='water_masses',
                title=caption,
            )

    def _plot_overturning(self, ds_mean, months):
        """Plot the overturning streamfunction in x and z"""
        osf = ds_mean.overturningStreamfunction
        if osf.attrs.get('method') == 'normalLayerThicknessFlux':
            source = 'the layer thickness flux'
        else:
            source = 'the monthly means of velocity and thickness'
        self._plot_overturning_field(
            osf.x.values,
            osf.zInterface.values,
            osf,
            osf.to_dataset(),
            'overturning_streamfunction',
            f'Overturning streamfunction, {months}, {self.label},\n'
            f'from {source}, integrated up from the seafloor',
            'Overturning streamfunction',
        )

    def _plot_overturning_field(
        self, x, z, osf, ds_data, stem, title, product_title
    ):
        """Plot one overturning streamfunction and describe it as a
        product"""
        plot = f'{stem}.png'
        data = f'{stem}.nc'
        vmin, vmax = get_color_range(
            self.config, 'overturningStreamfunction', osf
        )
        with mplstyle_context():
            fig = Figure(figsize=(10.0, 4.0))
            ax = fig.add_subplot(111)
            mesh = ax.pcolormesh(
                x,
                z,
                osf.values,
                cmap='cmo.curl',
                vmin=vmin,
                vmax=vmax,
                shading='nearest',
            )
            ax.set_xlabel('x (km)')
            ax.set_ylabel('z (m)')
            ax.set_title(title)
            cbar = fig.colorbar(mesh, ax=ax)
            cbar.set_label('Sv')
            fig.savefig(plot, bbox_inches='tight')
        write_netcdf(ds_data, data)
        self.add_product(
            plot=plot,
            data=data,
            group=self.kind,
            gallery='circulation',
            title=product_title,
        )

    def _plot_melt_by_draft(self, ds_mean, months):
        """Plot the mean melt rate in bins of draft"""
        melt = SECONDS_PER_YEAR * ds_mean.meltRateByDraft
        plot = 'melt_rate_by_draft.png'
        data = 'melt_rate_by_draft.nc'
        with mplstyle_context():
            fig = Figure(figsize=(5.0, 5.0))
            ax = fig.add_subplot(111)
            ax.plot(melt.values, ds_mean.draft.values, 'k.-')
            ax.set_xlabel('melt rate, water equivalent (m yr$^{-1}$)')
            ax.set_ylabel('draft (m)')
            ax.set_title(
                f'Melt rate by draft (no frazil), {months},\n{self.label}'
            )
            ax.grid(True, alpha=0.3)
            fig.savefig(plot, bbox_inches='tight')
        ds_data = xr.Dataset()
        ds_data['meltRateByDraft'] = melt
        ds_data.meltRateByDraft.attrs['units'] = 'm yr-1'
        ds_data['floatingAreaByDraft'] = ds_mean.floatingAreaByDraft
        write_netcdf(ds_data, data)
        self.add_product(
            plot=plot,
            data=data,
            group=self.kind,
            gallery='melt',
            title='Melt rate by draft (no frazil)',
        )

    def _plot_grounding_line(self, ds_init, ds_mean, months):
        """Plot the ocean near the grounding line: zoomed sections, the
        bottom layer over time and a plan view"""
        y = self.config['misomip_analysis'].getfloat('section_y')
        if self.has_landice:
            ds_landice = xr.open_dataset(
                LANDICE_FILENAME, decode_times=False, decode_timedelta=False
            )
            x_gl = 1e-3 * ds_landice.xGL.values
            gl = (float(x_gl[0]), float(x_gl[-1]))
        else:
            x_gl0 = ocean_grounding_line(ds_init, y)
            gl = (x_gl0, x_gl0)
        ds_centerline = xr.open_dataset(
            CENTERLINE_FILENAME, decode_times=False, decode_timedelta=False
        )
        for plot, title, gallery_title, draw in [
            (
                'grounding_line_sections.png',
                f'{self.label}, mean of {months}',
                'Sections near the grounding line',
                lambda title, plot: plot_gl_zoom(
                    ds_init, ds_mean, gl, y, title, plot
                ),
            ),
            (
                'grounding_line_bottom_layer.png',
                self.label,
                'Bottom layer near the grounding line over time',
                lambda title, plot: plot_bottom_hovmoller(
                    ds_init, ds_centerline, gl, title, plot
                ),
            ),
            (
                'grounding_line_plan_view.png',
                f'{self.label}, mean of {months}',
                'Plan view near the grounding line',
                lambda title, plot: plot_gl_plan_view(
                    ds_init, ds_mean, gl, title, plot
                ),
            ),
        ]:
            draw(title, plot)
            self.add_product(
                plot=plot,
                group=self.kind,
                gallery='thin_film',
                title=gallery_title,
            )

    def _landice_mesh(self):
        """MALI's mesh and bed, with its thickness at the start of the
        experiment, where MALI ran: its initial condition or, for a run
        that continues from another experiment's, its restart at the
        start"""
        if not self.has_landice:
            return None
        ds_mesh = _first_record(LANDICE_INIT_FILENAME)
        if self.landice_start_date is not None:
            ds_start = _first_record(LANDICE_START_FILENAME)
            ds_mesh['thickness'] = ds_start.thickness
        return ds_mesh

    def _plot_snapshots(self, ds_init):
        """Map the melt rate, MALI's thickness change and the top-cell
        thermal driving, and plot the centerline's temperature, at a few
        times spread over the run"""
        ds_snapshots = xr.open_dataset(
            SNAPSHOTS_FILENAME, decode_times=False, decode_timedelta=False
        )
        if 'snapshotTime' not in ds_snapshots:
            return
        ds_landice_mesh = self._landice_mesh()
        y = self.config['misomip_analysis'].getfloat('section_y')
        melt_frazil_source = plot_snapshots(
            ds_init,
            ds_snapshots,
            f'Snapshots, {self.label}',
            'snapshots.png',
            ds_landice_mesh=ds_landice_mesh,
            densities=self.landice_densities,
            start_date=self.landice_start_date,
        )
        title = (
            'Melt, thickness change and thermal driving over time; '
            f'{MOSTLY_ICE_LABEL}'
        )
        # MALI's applied melt + frazil comes from the frazil mass the coupler
        # sends, which isn't overstated; the ocean's map is its own frazil
        if melt_frazil_source == 'ocean':
            title = self._with_frazil_caption(title)
        self.add_product(
            plot='snapshots.png',
            group=self.kind,
            gallery='melt',
            title=title,
        )
        plot_centerline_sections(
            ds_init,
            ds_snapshots,
            y,
            f'Potential temperature on y = {1e-3 * y:g} km, {self.label}',
            'centerline_sections.png',
            ds_landice_mesh=ds_landice_mesh,
            densities=self.landice_densities,
            temperature_range=get_section_colors(
                self.config
            ).temperature_range,
        )
        self.add_product(
            plot='centerline_sections.png',
            group=self.kind,
            gallery='water_masses',
            title='Centerline temperature over time',
        )

    def _plot_centerline_movie(self, ds_init):
        """Plot the movie along the centerline, one frame a month, and its
        last frame"""
        ds_centerline = xr.open_dataset(
            CENTERLINE_FILENAME, decode_times=False, decode_timedelta=False
        )
        ds_landice_mesh = self._landice_mesh()
        y = self.config['misomip_analysis'].getfloat('section_y')
        gif = 'centerline_transect.gif'
        png = 'centerline_transect_last_month.png'
        plot_centerline_movie(
            ds_init,
            ds_centerline,
            y,
            self.label,
            gif,
            png,
            ds_landice_mesh=ds_landice_mesh,
            densities=self.landice_densities,
            colors=get_section_colors(self.config),
            start_date=self.landice_start_date,
        )
        for plot, title in [
            (gif, 'Centerline section each month'),
            (png, 'Centerline section in the last month'),
        ]:
            self.add_product(
                plot=plot, group=self.kind, gallery='water_masses', title=title
            )

    def _plot_peak_speed(self, ds_speed):
        """Plot the ocean's peak speed: the largest normal velocity on any
        edge at each record of the global statistics, and the speed of the
        largest kinetic energy at any cell center each day"""
        lines = []
        if 'maxEdgeSpeed' in ds_speed:
            lines.append(
                Series(
                    time=days_to_model_year(ds_speed.recordTime.values),
                    values=ds_speed.maxEdgeSpeed.values,
                    label='largest normal velocity on any edge, each record',
                    color='tab:orange',
                    linestyle=':',
                    linewidth=0.8,
                )
            )
        if 'maxCellSpeed' in ds_speed:
            lines.append(
                Series(
                    # the middle of each day
                    time=days_to_model_year(ds_speed.dayStart.values + 0.5),
                    values=ds_speed.maxCellSpeed.values,
                    label=r'$\sqrt{2 KE}$, daily maximum at cell centers',
                    color='tab:blue',
                    linewidth=1.2,
                )
            )
        if not lines:
            return
        title = 'Peak ocean speed'
        plot = 'peak_speed.png'
        data = 'peak_speed.nc'
        plot_time_series(
            lines,
            plot,
            ylabel='speed (m s$^{-1}$)',
            xlabel=MODEL_YEAR_LABEL,
            title=f'{title}, {self.label}',
        )
        write_netcdf(ds_speed, data)
        self.add_product(
            plot=plot,
            data=data,
            group=self.kind,
            gallery='circulation',
            title=title,
        )

    def _plot_landice_series(self, ds_landice):
        """Plot MALI's volume, volume above flotation, grounded area and
        grounding line over time"""
        years = days_to_model_year(ds_landice.daysSince0001.values)
        for name, stem, title, ylabel, scale in LANDICE_SERIES:
            values = scale_with_units(ds_landice[name], scale, ylabel)
            plot = f'{stem}.png'
            data = f'{stem}.nc'
            plot_time_series(
                [Series(time=years, values=values.values, label=self.label)],
                plot,
                ylabel=ylabel,
                xlabel=MODEL_YEAR_LABEL,
                title=f'{title}, {self.label}',
            )
            write_netcdf(values.to_dataset(name=name), data)
            self.add_product(
                plot=plot,
                data=data,
                group=self.kind,
                gallery='ice_sheet',
                title=title,
            )

    def _plot_grounding_lines(self, ds_mesh, ds_mean, ds_landice, months):
        """Map the ocean's floating fraction with MALI's grounding line at
        the start and end of the period"""
        plot = 'grounding_lines.png'
        data = 'grounding_lines.nc'
        fraction = ds_mean.landIceFloatingFraction
        with mplstyle_context():
            fig = Figure(figsize=(10.0, 2.6))
            ax = fig.add_subplot(111)
            plot_horiz_field(
                ds_mesh,
                fraction,
                ax=ax,
                vmin=0.0,
                vmax=1.0,
                cmap='cmo.ice_r',
                cmap_title='floating fraction',
            )
            for label, color in [('First', 'tab:orange'), ('Last', 'k')]:
                ax.plot(
                    ds_landice[f'xGroundingLine{label}'].values,
                    ds_landice[f'yGroundingLine{label}'].values,
                    '.',
                    color=color,
                    markersize=2,
                    label=f'MALI, {label.lower()} record',
                )
            ax.legend(loc='upper right', fontsize='small')
            ax.set_title(
                f"Ocean's floating fraction, {months}, and MALI's grounding "
                f'line,\n{self.label}'
            )
            fig.savefig(plot, bbox_inches='tight', pad_inches=0.2)
        ds_data = ds_landice[
            [
                'xGroundingLineFirst',
                'yGroundingLineFirst',
                'xGroundingLineLast',
                'yGroundingLineLast',
            ]
        ].copy()
        ds_data['landIceFloatingFraction'] = fraction
        write_netcdf(ds_data, data)
        self.add_product(
            plot=plot,
            data=data,
            group=self.kind,
            gallery='ice_sheet',
            title="The ocean's floating fraction and MALI's grounding line",
        )


def _first_record(filename):
    """A file's first record, or the file if it has no time"""
    ds = xr.open_dataset(filename, decode_times=False)
    if 'Time' in ds.dims:
        ds = ds.isel(Time=0)
    return ds


def scale_with_units(field, scale, label):
    """
    Scale a field into the units it is plotted in, and give it those units

    Parameters
    ----------
    field : xarray.DataArray
        The field

    scale : float
        The factor from the field's units to the plot's

    label : str
        The plot's units, or an axis label ending with them in parentheses,
        such as ``'melt flux (Gt yr$^{-1}$)'``, with LaTeX exponents

    Returns
    -------
    scaled : xarray.DataArray
        The scaled field, with the plot's ``units`` if the scale is not 1
    """
    scaled = scale * field
    scaled.attrs = dict(field.attrs)
    if scale != 1.0:
        scaled.attrs['units'] = get_label_units(label)
    return scaled


def get_label_units(label):
    """
    Get the units of a plot's label, in the style of netCDF attributes

    Parameters
    ----------
    label : str
        The units, or an axis label ending with them in parentheses, such
        as ``'melt flux (Gt yr$^{-1}$)'``, with LaTeX exponents

    Returns
    -------
    units : str
        The units, such as ``'Gt yr-1'``
    """
    match = re.search(r'\(([^()]*)\)\s*$', label)
    units = match.group(1) if match else label
    units = units.replace(r'^\circ', 'deg')
    units = re.sub(r'\^\{?(-?\d+)\}?', r'\1', units)
    return units.replace('$', '').strip()


def get_map_mask(ds, where):
    """
    Get where a map shows its field

    Parameters
    ----------
    ds : xarray.Dataset
        A dataset with ``landIceFraction`` and ``landIceFloatingFraction``

    where : {'floating', 'ice', 'mostly_ice', 'open', 'all'}
        Under floating ice, under the ice with the thin film, where ice
        covers at least ``MOSTLY_ICE_FRACTION`` of the cell, where there is
        no land ice, or everywhere

    Returns
    -------
    mask : xarray.DataArray or None
        Where the field is shown, or ``None`` to show it everywhere
    """
    if where == 'all':
        return None
    if where == 'floating':
        return ds.landIceFloatingFraction > 0.0
    if where == 'ice':
        return ds.landIceFraction > 0.0
    if where == 'mostly_ice':
        return ds.landIceFraction >= MOSTLY_ICE_FRACTION
    if where == 'open':
        return ds.landIceFraction == 0.0
    raise ValueError(f'Unexpected place to show a field: {where}')


def get_map_caption(title, where):
    """
    Get a map's caption: its title, and the cells it leaves out where that
    needs saying

    Parameters
    ----------
    title : str
        The map's title

    where : str
        Where the map shows its field, as for :py:func:`get_map_mask`

    Returns
    -------
    caption : str
        The caption
    """
    if where == 'mostly_ice':
        return f'{title}; {MOSTLY_ICE_LABEL}'
    return title


def get_range_mask(ds, mask=None, include_film=False):
    """
    Get the cells whose values count toward a color range taken from the
    data: those shown, less the columns that hold only the thin film unless
    it is included

    The film keeps the initial condition's water, so its values would set
    the range of the cavity's.  It is still drawn.

    Parameters
    ----------
    ds : xarray.Dataset
        A dataset with ``landIceFraction`` and ``landIceFloatingFraction``
        and, from a time mean, ``filmColumn``.  Without ``filmColumn``, the
        film is the columns under grounded ice.

    mask : xarray.DataArray, optional
        Where the field is shown, everywhere by default

    include_film : bool, optional
        Whether the film's values count toward the range too

    Returns
    -------
    counted : xarray.DataArray
        The cells whose values set the range
    """
    if include_film:
        if mask is None:
            return xr.ones_like(ds.landIceFraction, dtype=bool)
        return mask
    if 'filmColumn' in ds:
        film = ds.filmColumn > 0
    else:
        film = np.logical_and(
            ds.landIceFraction > 0.0, ds.landIceFloatingFraction == 0.0
        )
    counted = np.logical_not(film)
    if mask is not None:
        counted = np.logical_and(counted, mask)
    return counted


def get_hatched_cells(ds, name, mask=None):
    """
    Get the cells hatched in a time mean's map or section: those wet in
    only some of its months, in a field of the ocean's state, whose mean
    takes only those months

    Parameters
    ----------
    ds : xarray.Dataset
        A time mean with ``partlyWetColumn``

    name : str
        The field

    mask : xarray.DataArray, optional
        Where the field is shown, everywhere by default

    Returns
    -------
    hatched : xarray.DataArray or None
        The cells to hatch, or ``None`` if there are none
    """
    if name not in WET_MEAN_FIELDS or 'partlyWetColumn' not in ds:
        return None
    hatched = ds.partlyWetColumn > 0
    if mask is not None:
        hatched = np.logical_and(hatched, mask)
    if not bool(hatched.any()):
        return None
    return hatched


def get_color_range(config, name, field=None, counted=None):
    """
    Get the color range of a field's map or section

    Parameters
    ----------
    config : polaris.config.PolarisConfigParser
        The config options, with ``[misomip_analysis_color_ranges]``

    name : str
        The field's variable name

    field : xarray.DataArray, optional
        The field, whose range is used when the config option is blank

    counted : xarray.DataArray, optional
        The cells whose values count toward the range, every cell by
        default

    Returns
    -------
    vmin, vmax : float or None
        The range, or ``None`` if neither the config nor a field gives one
    """
    section = 'misomip_analysis_color_ranges'
    option = RANGE_OPTIONS.get(name)
    value = ''
    if option is not None and config.has_option(section, option):
        value = config.get(section, option).strip()
    if value:
        vmin, vmax = (float(bound) for bound in value.split(','))
        return vmin, vmax
    if field is None:
        return None, None
    values = field if counted is None else field.where(counted)
    vmin = float(np.nanmin(values.values))
    vmax = float(np.nanmax(values.values))
    if name in SYMMETRIC_FIELDS:
        limit = max(abs(vmin), abs(vmax))
        limit = limit if limit > 0.0 else 1.0
        vmin, vmax = -limit, limit
    return vmin, vmax


def get_section_colors(config):
    """
    Get the colors of temperature and salinity in the sections along the
    centerline, from ``[misomip_analysis_color_ranges]``

    Parameters
    ----------
    config : polaris.config.PolarisConfigParser
        The config options

    Returns
    -------
    colors : polaris.tasks.e3sm.analysis.misomip.centerline.SectionColors
        The colors, each from the data where its options are blank
    """
    temperature_range = get_color_range(config, 'temperature')
    salinity_range = get_color_range(config, 'salinity')
    norm, ticks = get_color_norm(config, 'salinity', 'cmo.haline')
    return SectionColors(
        temperature_range=(
            None if temperature_range[0] is None else temperature_range
        ),
        salinity_range=None if salinity_range[0] is None else salinity_range,
        salinity_norm=norm,
        salinity_ticks=ticks,
    )


def get_color_norm(config, name, cmap):
    """
    Get the norm of a field whose colors are in uneven bins, as salinity's
    are, so the fresh film and the cavity both show

    Parameters
    ----------
    config : polaris.config.PolarisConfigParser
        The config options, with ``[misomip_analysis_color_ranges]``

    name : str
        The field's variable name

    cmap : str
        The colormap, whose number of colors the bins share

    Returns
    -------
    norm : matplotlib.colors.BoundaryNorm or None
        The norm, or ``None`` if the field's ``_bounds`` option is blank or
        absent

    ticks : list of float or None
        The color bar's ticks, from the ``_ticks`` option
    """
    section = 'misomip_analysis_color_ranges'
    option = RANGE_OPTIONS.get(name)
    if option is None or not _has_value(config, section, f'{option}_bounds'):
        return None, None
    bounds = config.getlist(section, f'{option}_bounds', dtype=float)
    ticks = None
    if _has_value(config, section, f'{option}_ticks'):
        ticks = config.getlist(section, f'{option}_ticks', dtype=float)
    colors = matplotlib.colormaps[cmap].N
    norm = BoundaryNorm(bounds, ncolors=colors, extend='both')
    return norm, ticks


def plot_section(
    ds_transect,
    field,
    out_filename,
    title,
    units,
    cmap,
    vmin,
    vmax,
    start,
    distance_label,
    norm=None,
    ticks=None,
    hatched=None,
):
    """
    Plot a section along a line of constant x or y, against the position
    along it

    Parameters
    ----------
    ds_transect : xarray.Dataset
        The transect from ``mpas_tools.ocean.viz.transect.compute_transect``

    field : xarray.DataArray
        The field on cells and layers

    out_filename : str
        The image file to write

    title : str
        The title

    units : str
        The color bar's label

    cmap : str
        The colormap

    vmin, vmax : float or None
        The color range, from the data if ``None``

    start : float
        The x or y (m) of the transect's start, from which ``dNode``
        measures distance

    distance_label : str
        The label of the horizontal axis

    norm : matplotlib.colors.Normalize, optional
        A norm mapping values to colors, in place of ``vmin`` and ``vmax``

    ticks : list of float, optional
        The color bar's ticks

    hatched : xarray.DataArray, optional
        The cells whose columns are hatched

    Returns
    -------
    any_hatched : bool
        Whether the section crosses any of the hatched cells
    """
    ds_plot = ds_transect.copy()
    ds_plot['dNode'] = ds_transect.dNode + start
    with mplstyle_context():
        fig = Figure(figsize=(10.0, 4.0))
        ax = fig.add_subplot(111)
        plot_transect(
            ds_transect=ds_plot,
            mpas_field=field,
            ax=ax,
            cmap=cmap,
            vmin=vmin,
            vmax=vmax,
        )
        mesh = next(
            child for child in ax.collections if isinstance(child, QuadMesh)
        )
        if norm is not None:
            mesh.set_norm(norm)
        fig.colorbar(
            mesh, ax=ax, extend='both', shrink=0.7, label=units, ticks=ticks
        )
        any_hatched = hatched is not None and _hatch_columns(
            ax, ds_plot, hatched
        )
        ax.set_xlabel(distance_label)
        ax.set_title(title)
        fig.savefig(out_filename, bbox_inches='tight', pad_inches=0.2)
    return any_hatched


def _hatch_cells(ax, ds_mesh, hatched):
    """Hatch cells on a map, with a legend entry"""
    cells = np.flatnonzero(hatched.values)
    vertices = ds_mesh.verticesOnCell.values[cells] - 1
    counts = ds_mesh.nEdgesOnCell.values[cells]
    x_vertex = ds_mesh.xVertex.values
    y_vertex = ds_mesh.yVertex.values
    polygons = [
        np.stack([x_vertex[cell[:count]], y_vertex[cell[:count]]], axis=1)
        for cell, count in zip(vertices, counts, strict=True)
    ]
    ax.add_collection(
        PolyCollection(
            polygons,
            facecolor='none',
            edgecolor=HATCH_COLOR,
            linewidth=HATCH_LINEWIDTH,
            hatch=HATCH,
        )
    )
    _add_hatch_legend(ax)


def _hatch_columns(ax, ds_transect, hatched):
    """Hatch the columns of a section's cells, with a legend entry, and
    return whether there were any"""
    cells = ds_transect.horizCellIndices.values
    # segment i runs from node i to node i + 1
    distance = 1e-3 * ds_transect.dNode.values
    flags = hatched.values
    segments = np.flatnonzero((cells >= 0) & flags[np.maximum(cells, 0)])
    for segment in segments:
        ax.axvspan(
            distance[segment],
            distance[segment + 1],
            facecolor='none',
            edgecolor=HATCH_COLOR,
            linewidth=0.0,
            hatch=HATCH,
        )
    if len(segments) == 0:
        return False
    _add_hatch_legend(ax)
    return True


def _add_hatch_legend(ax):
    """Add the legend entry of the hatched columns"""
    handle = Patch(
        facecolor='none',
        edgecolor=HATCH_COLOR,
        linewidth=HATCH_LINEWIDTH,
        hatch=HATCH,
        label=HATCH_LABEL,
    )
    ax.legend(handles=[handle], loc='lower right', fontsize='small')


def _has_value(config, section, option):
    """Whether a config option is present and not blank"""
    return (
        config.has_option(section, option)
        and config.get(section, option).strip() != ''
    )


def shows_frazil(ds_series, variables):
    """
    Whether a time series shows the ocean's frazil under the ice

    Parameters
    ----------
    ds_series : xarray.Dataset
        A run's monthly time series

    variables : list of tuple
        The variables plotted, each with its scale and label, as in
        ``TIME_SERIES``

    Returns
    -------
    shows : bool
        Whether a run's series of frazil under the ice is plotted
    """
    return any(
        name in FRAZIL_SERIES and name in ds_series for name, _, _ in variables
    )
