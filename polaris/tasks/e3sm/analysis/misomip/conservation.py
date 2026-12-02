import os

import numpy as np
import xarray as xr
from mpas_tools.io import write_netcdf

from polaris.analysis.product_step import ProductStep
from polaris.e3sm.analysis.budgets import (
    budget_time_series,
    read_budget_tables,
    read_initial_start,
)
from polaris.e3sm.analysis.calendar import (
    MODEL_YEAR_LABEL,
    days_to_model_year,
    month_start_days,
)
from polaris.e3sm.analysis.performance import select_segment_logs
from polaris.tasks.e3sm.analysis.misomip.diagnostics import (
    DAILY_VOLUME_FILENAME,
    MONTHLY_VOLUME_FILENAME,
    TIME_SERIES_FILENAME,
)
from polaris.viz.time_series import Series, plot_time_series

#: The exchanges checked: the budget, its row, the file's stem, the title,
#: the y label and the scale from the budget's total
EXCHANGES = [
    (
        'WATER',
        'wpolar',
        'melt_exchange',
        'Ice-shelf water exchange',
        'water flux (Gt yr$^{-1}$)',
        365.0 * 86400.0 * 1e-12,
    ),
    (
        'HEAT',
        'hpolar',
        'heat_exchange',
        'Ice-shelf heat exchange',
        'heat flux (GW)',
        1e-9,
    ),
]

#: The budget and period beside which the ocean's own monthly melt and
#: frazil are plotted
OCEAN_SERIES = ('WATER', 'monthly')

#: The local name of the run's monthly time series
OCEAN_SERIES_FILENAME = 'ocean_time_series.nc'

#: The scale from m3 to km3 of the volume budget's plots
VOLUME_SCALE = 1e-9

#: The days in each month of the 365-day calendar
DAYS_IN_MONTH = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]

#: The periods checked, where the case prints them: daily budgets need
#: budget_daily in user_nl_cpl, but show when within a month a residual
#: arises
PERIODS = ['daily', 'monthly', 'annual']


class CouplerConservation(ProductStep):
    """
    A step that checks that the coupler's budgets close for the water and
    heat exchanged between the ocean and MALI

    Attributes
    ----------
    log_filenames : list of str
        The local names of the coupler's logs, in the order they were written

    has_ocean_series : bool
        Whether the ocean's monthly melt and frazil, from the run's
        diagnostics, are plotted beside the monthly water budget

    period : tuple of float or None
        The period analyzed, in days since 0001-01-01, whose budgets are
        checked, or ``None`` for all of them
    """

    def __init__(self, component, subdir, case, diagnostics=None, period=None):
        """
        Create the step

        Parameters
        ----------
        component : polaris.Component
            The component the step belongs to

        subdir : str
            The subdirectory for the step

        case : polaris.e3sm.analysis.case.E3smCase
            The case whose coupler logs are read

        diagnostics : RunDiagnostics, optional
            The diagnostics step of the case's run, whose monthly melt and
            frazil are plotted beside the monthly water budget

        period : tuple of float, optional
            The period analyzed, in days since 0001-01-01; only the budgets
            that end in it are checked, from the logs of the segments that
            start before its end
        """
        super().__init__(
            component=component,
            name='conservation',
            subdir=subdir,
            ntasks=1,
            cpus_per_task=1,
        )
        self.period = period
        self.log_filenames = []
        logs = case.find_logs('cpl')
        if period is not None:
            # a segment that starts before the period may run into it
            logs = select_segment_logs(logs, -np.inf, period[1])
        for path in logs:
            filename = os.path.join('logs', os.path.basename(path))
            self.add_input_file(filename=filename, target=path)
            self.log_filenames.append(filename)
        self.has_ocean_series = diagnostics is not None
        if diagnostics is not None:
            self.add_input_file(
                filename=OCEAN_SERIES_FILENAME,
                work_dir_target=f'{diagnostics.path}/{TIME_SERIES_FILENAME}',
            )
            self.add_dependency(diagnostics)
        self.add_output_file(filename='exchange_residuals.csv')

    def run(self):
        """
        Check the budgets
        """
        tables = read_budget_tables(self.log_filenames)
        if self.period is not None:
            # a segment's log holds budgets past the period's end
            tables = [
                table
                for table in tables
                if _ends_in_period(table, *self.period)
            ]
        start = read_initial_start(self.log_filenames)
        if start is not None:
            self.logger.info(
                f'The run started at {start}.  The budgets containing the '
                f"start book the ocean's initial export, which glc never "
                f'receives, and are reported apart.'
            )
        ds_ocean = None
        if self.has_ocean_series:
            ds_ocean = xr.open_dataset(OCEAN_SERIES_FILENAME)
        rows = []
        for budget, row, stem, title, ylabel, scale in EXCHANGES:
            for period in PERIODS:
                found = [
                    table
                    for table in tables
                    if table.budget == budget and table.period == period
                ]
                if not found:
                    self.logger.info(f'No {period} {budget} budget yet.')
                    continue
                ds = budget_time_series(tables, budget, period)
                rows.extend(
                    self._plot_exchange(
                        ds,
                        row,
                        f'{stem}_{period}',
                        title,
                        ylabel,
                        scale,
                        period,
                        start,
                        ds_ocean if (budget, period) == OCEAN_SERIES else None,
                    )
                )
        largest: dict[tuple[str, str], float] = dict()
        with open('exchange_residuals.csv', 'w') as csv:
            csv.write(
                'budget,period,date,ocn,glc,sum,relative_residual,'
                'initial_start\n'
            )
            for budget, period, date, ocn, glc, total, initial in rows:
                relative = abs(total) / abs(ocn) if ocn != 0.0 else np.nan
                csv.write(
                    f'{budget},{period},{date},{ocn:.8g},{glc:.8g},'
                    f'{total:.8g},{relative:.3g},{initial}\n'
                )
                note = ', with the initial start' if initial else ''
                self.logger.info(
                    f'{budget} {period} {date}: ocn {ocn:.6g}, glc '
                    f'{glc:.6g}, sum {total:.3g} ({relative:.2g} of ocn)'
                    f'{note}'
                )
                if not initial:
                    key = (budget, period)
                    largest[key] = np.nanmax(
                        [largest.get(key, np.nan), relative]
                    )
        for (budget, period), relative in largest.items():
            self.logger.info(
                f'The largest relative residual of the other {budget} '
                f'{period} budgets is {relative:.2g}.'
            )

    def _plot_exchange(
        self, ds, row, stem, title, ylabel, scale, period, start, ds_ocean
    ):
        """Plot the ocean's and glc's columns of one row and their sum,
        and the ocean's own monthly melt and frazil if given"""
        values = scale * ds.budget.sel(row=row)
        dates = [str(date) for date in ds.date.values]
        time = _middle_years(dates, period)
        # a marker at each value shows a series of a few annual values
        marker = 'o' if period == 'annual' else None
        lines = [
            Series(
                time,
                values.sel(component=component).values,
                label,
                marker=marker,
            )
            for component, label in [
                ('ocn', 'ocean'),
                ('glc', 'glc'),
                ('*SUM*', 'sum'),
            ]
        ]
        ds_data = xr.Dataset()
        ds_data[row] = values
        if ds_ocean is not None:
            ocean = _ocean_series(ds_ocean, dates, scale)
            for name, label in [
                ('totalMeltFlux', "ocean's melt alone (no frazil)"),
                ('totalFrazilFlux', "ocean's frazil under the ice"),
                ('meltPlusFrazil', "ocean's melt + frazil under the ice"),
            ]:
                if name in ocean:
                    lines.append(
                        Series(
                            time,
                            ocean[name],
                            label,
                            linestyle='--',
                            marker='.',
                        )
                    )
                    ds_data[name] = ('Time', ocean[name])
                    ds_data[name].attrs = dict(
                        long_name=f'{label}, from its monthly means',
                        units=values.attrs.get('units', ''),
                    )
            self._log_ocean_series(dates, values, ocean)
        plot = f'{stem}.png'
        data = f'{stem}.nc'
        plot_time_series(
            lines,
            plot,
            ylabel=ylabel,
            xlabel=MODEL_YEAR_LABEL,
            title=f'{title}, {period}',
            legend_outside=True,
        )
        ds_data.coords['date'] = ds.date
        write_netcdf(ds_data, data)
        self.add_product(
            plot=plot,
            data=data,
            group='conservation',
            gallery='coupler_budgets',
            title=f'{title}, {period}',
        )
        budget = str(ds.budget.attrs['long_name']).split()[0].upper()
        initial = _index_with_start(dates, start)
        return [
            (
                budget,
                period,
                date,
                float(values.sel(component='ocn').isel(Time=index)),
                float(values.sel(component='glc').isel(Time=index)),
                float(values.sel(component='*SUM*').isel(Time=index)),
                index == initial,
            )
            for index, date in enumerate(dates)
        ]

    def _log_ocean_series(self, dates, values, ocean):
        """Log the ocean's monthly melt and frazil beside its column"""
        for index, date in enumerate(dates):
            melt = ocean['totalMeltFlux'][index]
            if np.isnan(melt):
                continue
            frazil = ocean.get('totalFrazilFlux', np.zeros(len(dates)))[index]
            column = float(values.sel(component='ocn').isel(Time=index))
            self.logger.info(
                f'WATER monthly {date}: ocean melt {melt:.6g}, frazil '
                f'{frazil:.6g}, melt + frazil {melt + frazil:.6g}, ocean '
                f'column {column:.6g}'
            )


class OceanVolumeBudget(ProductStep):
    """
    A step that plots the ocean's daily volume budget and, where the run
    has the snapshots, the monthly budget of the cells outside the tidally
    forced ones

    The ocean's volume changes by the melt and frazil under the ice and by
    the volume the tidal forcing adds in the cells of the restoring region
    whose sea-surface height it holds.  As the land ice on the ocean grows
    heavier, the water it displaces leaves through those cells, so that
    volume follows the change in the land-ice load.  The cells outside the
    forced ones change by their melt and frazil and by the transport out
    to the forced cells, a budget that closes to round-off.
    """

    def __init__(self, component, subdir, diagnostics, kind):
        """
        Create the step

        Parameters
        ----------
        component : polaris.Component
            The component the step belongs to

        subdir : str
            The subdirectory for the step

        diagnostics : RunDiagnostics
            The diagnostics step of the run, which computes the budget

        kind : {'e3sm', 'standalone'}
            The kind of run
        """
        super().__init__(
            component=component,
            name=f'{kind}_volume_budget',
            subdir=subdir,
            ntasks=1,
            cpus_per_task=1,
        )
        if diagnostics.has_daily_volume:
            self.add_input_file(
                filename=DAILY_VOLUME_FILENAME,
                work_dir_target=f'{diagnostics.path}/{DAILY_VOLUME_FILENAME}',
            )
        if diagnostics.has_monthly_volume:
            self.add_input_file(
                filename=MONTHLY_VOLUME_FILENAME,
                work_dir_target=(
                    f'{diagnostics.path}/{MONTHLY_VOLUME_FILENAME}'
                ),
            )
        self.add_dependency(diagnostics)

    def run(self):
        """
        Plot the budget and the volume beside the land-ice load, each day
        and summed over the run, and the monthly budget outside the tidally
        forced cells
        """
        if os.path.exists(MONTHLY_VOLUME_FILENAME):
            self._plot_monthly()
        if not os.path.exists(DAILY_VOLUME_FILENAME):
            return
        ds = xr.open_dataset(DAILY_VOLUME_FILENAME, decode_times=False)
        time = days_to_model_year(ds.dayEnd.values)
        change = ds.volumeChange.values
        surface = np.zeros(len(change))
        terms = [('volume change', change, '-')]
        if 'meltAndFrazilVolume' in ds:
            surface = ds.meltAndFrazilVolume.values
            source = ds.meltAndFrazilVolume.attrs.get('frazil', 'none')
            label = 'melt + frazil'
            if source in ('freshwater flux', 'mixed'):
                # frazil's freshwater flux leaves out open-ocean frazil
                label = 'melt + frazil (frazil approximate)'
            terms.append((label, surface, '-'))
        if 'tidalForcingInflow' in ds:
            inflow = ds.tidalForcingInflow.values
            rest = change - surface - inflow
            label = ds.tidalForcingInflow.attrs['long_name']
            terms.append((label, inflow, '-'))
            terms.append(('the rest', rest, ':'))
            self._log_budget(ds, change, surface, label, inflow, rest)
        else:
            # forcing that sets the thickness directly gives no daily term,
            # but nothing else adds volume: the monthly budget outside the
            # forced cells closes to round-off
            label = 'the rest'
            if ds.attrs.get('tidal_forcing_type', 'none') != 'none':
                label = 'tidal forcing, in the forced cells'
            terms.append((label, change - surface, ':'))
        names = ['volumeChange', 'meltAndFrazilVolume', 'tidalForcingInflow']
        self._plot_terms(
            time, terms, 'volume_budget', 'Ocean volume budget', ds, names
        )

        if 'landIceLoadChange' in ds:
            terms = [
                ('volume change less melt and frazil', change - surface, '-'),
                (
                    r'$-\Delta$(land-ice load)$/(\rho_0 g)$',
                    -ds.landIceLoadChange.values,
                    '--',
                ),
            ]
            names = [
                'volumeChange',
                'meltAndFrazilVolume',
                'landIceLoadChange',
            ]
            self._plot_terms(
                time,
                terms,
                'volume_and_load',
                'Ocean volume and the land-ice load',
                ds,
                names,
            )

    def _plot_monthly(self):
        """
        Plot the monthly budget of the cells outside the tidally forced ones,
        summed from the start
        """
        ds = xr.open_dataset(MONTHLY_VOLUME_FILENAME, decode_times=False)
        names = ['volumeChange', 'meltAndFrazilVolume', 'outflow']
        if not all(name in ds for name in names):
            self.logger.info(
                'The monthly volume budget lacks a term, so it is not plotted.'
            )
            return
        change = ds.volumeChange.values
        surface = ds.meltAndFrazilVolume.values
        inflow = -ds.outflow.values
        rest = change - surface - inflow
        terms = [
            ('volume change', change, '-'),
            ('melt + frazil', surface, '-'),
            ('transport in from the forced cells', inflow, '-'),
            ('the rest', rest, ':'),
        ]
        valid = np.all([np.isfinite(values) for _, values, _ in terms], axis=0)
        if not np.any(valid):
            self.logger.info('No month has the volume at both of its ends.')
            return
        time = days_to_model_year(ds.monthEnd.values)
        total = [
            Series(
                time[valid],
                VOLUME_SCALE * np.cumsum(values[valid]),
                label,
                linestyle=linestyle,
            )
            for label, values, linestyle in terms
        ]
        self._plot(
            total,
            'interior_volume_budget_total',
            'Volume budget outside the tidally forced cells, summed from '
            'the start',
            'volume (km$^3$)',
            ds,
            names,
            bounds=['monthStart', 'monthEnd'],
            xlabel=MODEL_YEAR_LABEL,
        )
        index = int(np.nanargmax(np.where(valid, np.abs(rest), np.nan)))
        self.logger.info(
            f'Over the {np.count_nonzero(valid)} months with the volume at '
            f'both ends: volume change {change[valid].sum():.4g} m3, melt + '
            f'frazil {surface[valid].sum():.4g} m3, transport in '
            f'{inflow[valid].sum():.4g} m3, the rest '
            f'{rest[valid].sum():.4g} m3.  The largest rest is '
            f'{rest[index]:.4g} m3 in the month ending '
            f'{ds.monthEnd.values[index]:g} (days since 0001-01-01), when '
            f'melt and frazil added {surface[index]:.4g} m3.'
        )

    def _plot_terms(self, time, terms, stem, title, ds, names):
        """
        Plot terms each day and summed from the start, over the days that
        have them all, since a large day hides the others
        """
        valid = np.all([np.isfinite(values) for _, values, _ in terms], axis=0)
        daily = [
            Series(time, VOLUME_SCALE * values, label, linestyle=linestyle)
            for label, values, linestyle in terms
        ]
        self._plot(
            daily,
            f'{stem}_daily',
            f'{title}, daily',
            'volume (km$^3$ day$^{-1}$)',
            ds,
            names,
        )
        total = [
            Series(
                time[valid],
                VOLUME_SCALE * np.cumsum(values[valid]),
                label,
                linestyle=linestyle,
            )
            for label, values, linestyle in terms
        ]
        self._plot(
            total,
            f'{stem}_total',
            f'{title}, summed from the start',
            'volume (km$^3$)',
            ds,
            names,
        )

    def _plot(
        self,
        lines,
        stem,
        title,
        ylabel,
        ds,
        names,
        bounds=('dayStart', 'dayEnd'),
        xlabel=MODEL_YEAR_LABEL,
    ):
        """Plot series and write the terms they come from"""
        plot = f'{stem}.png'
        data = f'{stem}.nc'
        plot_time_series(
            lines,
            plot,
            ylabel=ylabel,
            xlabel=xlabel,
            title=title,
            legend_outside=True,
        )
        names = list(bounds) + [name for name in names if name in ds]
        write_netcdf(ds[names], data)
        self.add_product(
            plot=plot,
            data=data,
            group='conservation',
            gallery='ocean_volume',
            title=title,
        )

    def _log_budget(self, ds, change, surface, label, inflow, rest):
        """Log the budget's totals and its largest rest"""
        has_change = np.isfinite(change)
        if not np.any(has_change):
            self.logger.info('No day has the volume at both of its ends.')
            return
        valid = np.logical_and(has_change, np.isfinite(inflow))
        without = np.logical_and(has_change, np.logical_not(valid))
        if np.any(without):
            self.logger.info(
                f'Over the {np.count_nonzero(without)} days with the volume '
                f'at both ends but without the {label}: volume change '
                f'{change[without].sum():.4g} m3, melt + frazil '
                f'{surface[without].sum():.4g} m3.'
            )
        if not np.any(valid):
            return
        self.logger.info(
            f'Over the {np.count_nonzero(valid)} days with the volume at '
            f'both ends and the {label}: volume change '
            f'{change[valid].sum():.4g} m3, melt + frazil '
            f'{surface[valid].sum():.4g} m3, {label} '
            f'{inflow[valid].sum():.4g} m3, the rest '
            f'{rest[valid].sum():.4g} m3.'
        )
        index = int(np.nanargmax(np.abs(rest)))
        self.logger.info(
            f'The largest rest is {rest[index]:.4g} m3 on the day ending '
            f'{ds.dayEnd.values[index]:g} (days since 0001-01-01), when the '
            f'volume changed by {change[index]:.4g} m3.'
        )


def _ocean_series(ds_ocean, dates, scale):
    """The ocean's monthly melt and frazil, scaled, at the monthly budgets
    whose months the run's diagnostics have, NaN elsewhere"""
    times = ds_ocean.time.values
    names = [
        name
        for name in ['totalMeltFlux', 'totalFrazilFlux']
        if name in ds_ocean
    ]
    ocean = {name: np.full(len(dates), np.nan) for name in names}
    for index, date in enumerate(dates):
        matches = np.nonzero(np.abs(times - _month_middle(date)) < 1e-6)[0]
        if len(matches) == 0:
            continue
        for name in names:
            ocean[name][index] = scale * float(
                ds_ocean[name].isel(Time=matches[0])
            )
    if 'totalFrazilFlux' in ocean:
        ocean['meltPlusFrazil'] = (
            ocean['totalMeltFlux'] + ocean['totalFrazilFlux']
        )
    return ocean


def _ends_in_period(table, start_day, end_day):
    """Whether a budget, dated at the end of what it covers, ends after the
    start of a period and no later than its end"""
    end = (
        month_start_days(table.year, table.month)
        + table.day
        - 1
        + table.seconds / 86400.0
    )
    return start_day < end <= end_day


def _middle_years(dates, period):
    """The middle of each budget's period, in model years: the coupler
    dates a budget at the end of its period, so year 32's annual budget,
    dated 0033-01-01, is plotted at 32.5"""
    years = []
    for date in dates:
        year, month, day = int(date[:4]), int(date[5:7]), int(date[8:10])
        seconds = int(date[11:16])
        days = sum(DAYS_IN_MONTH[: month - 1]) + day - 1 + seconds / 86400.0
        if period == 'daily':
            length = 1.0
        elif period == 'monthly':
            # the month that ended on this date
            length = DAYS_IN_MONTH[(month - 2) % 12]
        elif period == 'annual':
            length = 365.0
        else:
            raise ValueError(f'Unexpected budget period {period}')
        years.append(year + (days - 0.5 * length) / 365.0)
    return np.array(years)


def _month_middle(date):
    """The middle of the month a monthly budget covers, in model years, as
    the diagnostics' time: the budget is dated at the end of its month"""
    year, month = int(date[:4]), int(date[5:7])
    month -= 1
    if month == 0:
        year, month = year - 1, 12
    return year + (month - 0.5) / 12.0


def _index_with_start(dates, start):
    """The index of the budget whose period contains the start, the first
    to end after it, or None"""
    if start is None:
        return None
    later = [index for index, date in enumerate(dates) if date > start]
    return later[0] if later else None
