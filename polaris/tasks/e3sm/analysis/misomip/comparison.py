import numpy as np
import xarray as xr
from mpas_tools.io import write_netcdf

from polaris.analysis.product_step import ProductStep
from polaris.e3sm.analysis.calendar import (
    MODEL_YEAR_LABEL,
    days_to_model_year,
)
from polaris.tasks.e3sm.analysis.misomip.colors import get_signed_colors
from polaris.tasks.e3sm.analysis.misomip.diagnostics import (
    DAILY_EXCHANGE_FILENAME,
    DAILY_FILENAME,
    MONTHLY_MAPS_FILENAME,
    SECONDS_PER_YEAR,
    TIME_SERIES_FILENAME,
    add_geometry_inputs,
    compute_time_means,
    isomip_mesh,
    read_initial_condition,
)
from polaris.tasks.e3sm.analysis.misomip.plots import (
    FILM_IN_RANGE,
    MAPS,
    SIGNED_MAPS,
    TIME_SERIES,
    get_color_norm,
    get_color_range,
    get_map_caption,
    get_map_mask,
    get_range_mask,
    scale_with_units,
    shows_frazil,
)
from polaris.tasks.e3sm.analysis.misomip.runs import add_frazil_caption
from polaris.viz.planar import plot_horiz_comparison
from polaris.viz.time_series import Series, plot_time_series

#: The runs compared, in the order they are drawn
KINDS = ['standalone', 'e3sm']

#: Labels of the runs
LABELS = {'standalone': 'standalone', 'e3sm': 'E3SM'}

#: The daily melt compared, from each run's daily means of
#: landIceFreshwaterFlux: the file's stem, the title, the y label and the
#: scale
DAILY_MELT = (
    'daily_melt_flux',
    'Total melt flux, daily',
    'melt flux (Gt yr$^{-1}$)',
    SECONDS_PER_YEAR * 1e-12,
)

#: The daily global statistics compared: the variable, the file's stem,
#: the title, the y label and the scale
DAILY = [
    (
        'temperatureAvg',
        'daily_mean_temperature',
        'Mean temperature, daily',
        r'temperature ($^\circ$C)',
        1.0,
    ),
    (
        'salinityAvg',
        'daily_mean_salinity',
        'Mean salinity, daily',
        'salinity (PSU)',
        1.0,
    ),
    (
        'kineticEnergyCellAvg',
        'daily_mean_kinetic_energy',
        'Mean kinetic energy, daily',
        'kinetic energy (m$^2$ s$^{-2}$)',
        1.0,
    ),
]


class RunComparison(ProductStep):
    """
    A step that compares E3SM's run of a MISOMIP experiment with the
    standalone run on the same inputs
    """

    def __init__(self, component, subdir, diagnostics):
        """
        Create the step

        Parameters
        ----------
        component : polaris.Component
            The component the step belongs to

        subdir : str
            The subdirectory for the step

        diagnostics : dict of str to RunDiagnostics
            The diagnostics steps of the E3SM and standalone runs
        """
        super().__init__(
            component=component,
            name='comparison',
            subdir=subdir,
            ntasks=1,
            cpus_per_task=1,
        )
        for kind in KINDS:
            step = diagnostics[kind]
            for filename in [
                TIME_SERIES_FILENAME,
                MONTHLY_MAPS_FILENAME,
                DAILY_FILENAME,
            ]:
                self.add_input_file(
                    filename=f'{kind}_{filename}',
                    work_dir_target=f'{step.path}/{filename}',
                )
            if step.daily_mean_filenames:
                self.add_input_file(
                    filename=f'{kind}_{DAILY_EXCHANGE_FILENAME}',
                    work_dir_target=f'{step.path}/{DAILY_EXCHANGE_FILENAME}',
                )
            self.add_dependency(step, name=f'{kind}_diagnostics')
        self.daily_means = {
            kind: bool(diagnostics[kind].daily_mean_filenames)
            for kind in KINDS
        }
        add_geometry_inputs(self, diagnostics['e3sm'])
        self.frazil_overstated = {
            kind: diagnostics[kind].frazil_overstated for kind in KINDS
        }

    def run(self):
        """
        Compare the runs
        """
        series = {
            kind: xr.open_dataset(f'{kind}_{TIME_SERIES_FILENAME}')
            for kind in KINDS
        }
        for _gallery, stem, title, ylabel, variables in TIME_SERIES:
            self._compare_series(series, stem, title, ylabel, variables)

        daily = {
            kind: xr.open_dataset(f'{kind}_{DAILY_FILENAME}') for kind in KINDS
        }
        for name, stem, title, ylabel, scale in DAILY:
            if all(name in daily[kind] for kind in KINDS):
                self._compare_daily(daily, name, stem, title, ylabel, scale)

        self._compare_daily_melt()

        self._compare_maps()

    def _compare_series(self, series, stem, title, ylabel, variables):
        """Overlay a monthly time series of both runs"""
        lines = []
        ds_data = xr.Dataset()
        for kind in KINDS:
            for name, scale, label in variables:
                if name not in series[kind]:
                    continue
                values = scale_with_units(series[kind][name], scale, ylabel)
                ds_data[f'{kind}_{name}'] = values.rename(
                    {'Time': f'{kind}_Time'}
                )
                full_label = LABELS[kind]
                if label is not None:
                    full_label = f'{full_label}, {label}'
                lines.append(
                    Series(
                        time=series[kind].time.values,
                        values=values.values,
                        label=full_label,
                        linestyle='-' if kind == 'e3sm' else '--',
                    )
                )
        if not lines:
            return
        plot = f'{stem}.png'
        data = f'{stem}.nc'
        plot_time_series(
            lines, plot, ylabel=ylabel, xlabel=MODEL_YEAR_LABEL, title=title
        )
        write_netcdf(ds_data, data)
        title = add_frazil_caption(
            title,
            [
                (
                    LABELS[kind],
                    self.frazil_overstated[kind]
                    if shows_frazil(series[kind], variables)
                    else None,
                )
                for kind in KINDS
            ],
        )
        self.add_product(
            plot=plot,
            data=data,
            group='comparison',
            gallery='time_series',
            title=title,
        )

    def _compare_daily(self, daily, name, stem, title, ylabel, scale):
        """Overlay a daily global statistic of both runs"""
        lines = []
        ds_data = xr.Dataset()
        for kind in KINDS:
            ds = daily[kind]
            values = scale_with_units(ds[name], scale, ylabel)
            ds_data[f'{kind}_{name}'] = values.rename({'Time': f'{kind}_Time'})
            lines.append(
                Series(
                    # both runs start at 0001-01-01
                    time=days_to_model_year(ds.daysSinceStartOfSim.values),
                    values=values.values,
                    label=LABELS[kind],
                    linestyle='-' if kind == 'e3sm' else '--',
                )
            )
        plot = f'{stem}.png'
        data = f'{stem}.nc'
        plot_time_series(
            lines, plot, ylabel=ylabel, xlabel=MODEL_YEAR_LABEL, title=title
        )
        write_netcdf(ds_data, data)
        self.add_product(
            plot=plot,
            data=data,
            group='comparison',
            gallery='daily',
            title=title,
        )

    def _compare_daily_melt(self):
        """Overlay the daily melt of both runs from their daily means"""
        exchange = dict()
        for kind in KINDS:
            if self.daily_means[kind]:
                exchange[kind] = xr.open_dataset(
                    f'{kind}_{DAILY_EXCHANGE_FILENAME}', decode_times=False
                )
        reason = daily_melt_missing(exchange)
        if reason is not None:
            self.logger.info(reason)
            return
        stem, title, ylabel, scale = DAILY_MELT
        lines = []
        ds_data = xr.Dataset()
        for kind in KINDS:
            times, values = daily_melt(exchange[kind])
            values = scale_with_units(values, scale, ylabel)
            ds_data[f'{kind}_totalMeltFlux'] = values.rename(
                {'Time': f'{kind}_Time'}
            )
            lines.append(
                Series(
                    time=times,
                    values=values.values,
                    label=LABELS[kind],
                    linestyle='-' if kind == 'e3sm' else '--',
                )
            )
        plot = f'{stem}.png'
        data = f'{stem}.nc'
        plot_time_series(
            lines, plot, ylabel=ylabel, xlabel=MODEL_YEAR_LABEL, title=title
        )
        write_netcdf(ds_data, data)
        self.add_product(
            plot=plot,
            data=data,
            group='comparison',
            gallery='daily',
            title=title,
        )

    def _compare_maps(self):
        """Map each field's mean over the months both runs have, and its
        difference"""
        maps = {
            kind: xr.open_dataset(f'{kind}_{MONTHLY_MAPS_FILENAME}')
            for kind in KINDS
        }
        common = np.intersect1d(
            np.round(maps['e3sm'].time.values, 6),
            np.round(maps['standalone'].time.values, 6),
        )
        if len(common) == 0:
            self.logger.info('The runs share no months, so no maps.')
            return
        means = dict()
        for kind in KINDS:
            times = np.round(maps[kind].time.values, 6)
            indices = np.nonzero(np.isin(times, common))[0]
            means[kind] = compute_time_means(maps[kind].isel(Time=indices))
        months = f'{len(common)} month{"s" if len(common) > 1 else ""}'

        ds_init = read_initial_condition()
        ds_mesh = isomip_mesh(ds_init)
        area = ds_init.areaCell
        floating = ds_init.landIceFloatingFraction > 0.0
        rows = []
        for _gallery, name, title, scale, units, cmap, where in MAPS:
            if name not in means['e3sm']:
                continue
            fields = [
                scale_with_units(means[kind][name], scale, units)
                for kind in KINDS
            ]
            mask = None
            counted = None
            if 'nCells' in fields[0].dims:
                mask = get_map_mask(ds_init, where)
                counted = get_range_mask(
                    ds_init, mask, include_film=name in FILM_IN_RANGE
                )
            ranges = [
                get_color_range(self.config, name, field, counted)
                for field in fields
            ]
            vmin = min(low for low, _ in ranges)
            vmax = max(high for _, high in ranges)
            norm, ticks = get_color_norm(self.config, name, cmap)
            if name in SIGNED_MAPS:
                cmap, norm, ticks = get_signed_colors(
                    SIGNED_MAPS[name], vmin, vmax
                )
            stem = f'{name}_comparison'
            plot = f'{stem}.png'
            data = f'{stem}.nc'
            plot_horiz_comparison(
                [ds_mesh, ds_mesh],
                fields,
                [LABELS[kind] for kind in KINDS],
                plot,
                cmap=cmap,
                cmap_title=units,
                vmin=vmin,
                vmax=vmax,
                norm=norm,
                cbar_ticks=ticks,
                field_masks=None if mask is None else [mask, mask],
                boundaries=[floating],
                suptitle=f'{title}, mean of {months}',
            )
            difference = fields[1] - fields[0]
            difference.attrs = dict(fields[0].attrs)
            weights = area if mask is None else area.where(mask, 0.0)
            rms = float(
                np.sqrt((weights * difference**2).sum() / weights.sum())
            )
            valid = difference if mask is None else difference.where(mask)
            largest = float(np.abs(valid).max())
            rows.append((name, units, rms, largest))
            ds_data = xr.Dataset()
            for kind, field in zip(KINDS, fields, strict=True):
                ds_data[kind] = field
            ds_data['difference'] = difference
            write_netcdf(ds_data, data)
            self.add_product(
                plot=plot,
                data=data,
                group='comparison',
                gallery='maps',
                title=get_map_caption(f'{title}, E3SM and standalone', where),
            )
        self._write_table(rows, months)

    def _write_table(self, rows, months):
        """Write the area-weighted RMS and largest difference of each map"""
        filename = 'map_differences.csv'
        with open(filename, 'w') as table:
            table.write(f'# E3SM minus standalone, mean of {months}\n')
            table.write('field,units,rms_difference,max_abs_difference\n')
            for name, units, rms, largest in rows:
                table.write(f'{name},"{units}",{rms:.6g},{largest:.6g}\n')
        for name, units, rms, largest in rows:
            self.logger.info(
                f'{name}: RMS difference {rms:.3g}, largest {largest:.3g} '
                f'({units})'
            )


def daily_melt_missing(exchange):
    """
    Why the daily melt of the runs can't be compared, if it can't: a run
    without daily means of the ocean's landIceFreshwaterFlux has none

    Parameters
    ----------
    exchange : dict of str to xarray.Dataset
        The daily exchange of each run that wrote daily means, by its kind

    Returns
    -------
    reason : str or None
        Why not, or None if both runs have it
    """
    missing = [
        LABELS[kind]
        for kind in KINDS
        if kind not in exchange or 'totalMeltFlux' not in exchange[kind]
    ]
    if not missing:
        return None
    runs = ' and '.join(missing)
    return (
        f'The daily melt is not compared: the {runs} '
        f'run{"s" if len(missing) > 1 else ""} wrote no daily means of '
        f"the ocean's landIceFreshwaterFlux."
    )


def daily_melt(ds_exchange):
    """
    A run's daily melt from its daily means, each day once

    Parameters
    ----------
    ds_exchange : xarray.Dataset
        The run's daily exchange, with ``totalMeltFlux`` and the start and
        end of each day

    Returns
    -------
    times : numpy.ndarray
        The middle of each day, in model years

    values : xarray.DataArray
        The area-integrated melt flux of each day (kg s-1)
    """
    _, unique = np.unique(ds_exchange.dayEnd.values, return_index=True)
    ds = ds_exchange.isel(Time=unique)
    middle = 0.5 * (ds.dayStart.values + ds.dayEnd.values)
    return days_to_model_year(middle), ds.totalMeltFlux
