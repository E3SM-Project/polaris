from typing import NamedTuple, Optional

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
    days_to_date,
    days_to_model_year,
    month_start_days,
)
from polaris.e3sm.analysis.case import log_name, resolve_logs
from polaris.e3sm.analysis.performance import select_segment_logs
from polaris.tasks.e3sm.analysis.misomip.diagnostics import (
    DAILY_VOLUME_FILENAME,
    MONTHLY_VOLUME_FILENAME,
    TIME_SERIES_FILENAME,
)
from polaris.tasks.e3sm.analysis.misomip.runs import add_frazil_caption
from polaris.viz.time_series import Series, plot_time_series

#: The exchanges checked: the budget, its row, the file's stem, the title,
#: the y label, the units in captions and the scale from the budget's total
EXCHANGES = [
    (
        'WATER',
        'wpolar',
        'melt_exchange',
        'Ice-shelf water exchange',
        'water flux (Gt yr$^{-1}$)',
        'Gt/yr',
        365.0 * 86400.0 * 1e-12,
    ),
    (
        'HEAT',
        'hpolar',
        'heat_exchange',
        'Ice-shelf heat exchange',
        'heat flux (GW)',
        'GW',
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

#: The ocean's series beside the coupler's budgets that show its frazil
#: under the ice, whose products are captioned where a run overstates it
FRAZIL_LINES = {'totalFrazilFlux', 'meltPlusFrazil'}

#: The color of each term of the volume budgets, the same in every plot
TERM_COLORS = dict(
    change='C0',
    melt='C1',
    forced_frazil='C2',
    strip_frazil='C3',
    ice_frazil='C4',
    wet_frazil='C5',
    tidal='C6',
    transport='C9',
)

#: The monthly frazil outside the tidally forced cells, by region, the
#: legend's label for each and its color
INTERIOR_FRAZIL = [
    (
        'interiorStripFrazilVolume',
        'frazil in the rest of the restoring strip',
        TERM_COLORS['strip_frazil'],
    ),
    (
        'interiorIceFrazilVolume',
        'frazil under land ice',
        TERM_COLORS['ice_frazil'],
    ),
    (
        'interiorWetFrazilVolume',
        'frazil in the fully wet interior',
        TERM_COLORS['wet_frazil'],
    ),
]


class Term(NamedTuple):
    """
    One term of a volume budget's plot

    Attributes
    ----------
    label : str
        The label in the legend

    values : numpy.ndarray
        The volume (m3) over each month

    color : str, optional
        The line's color, from the style's cycle by default
    """

    label: str
    values: np.ndarray
    color: Optional[str] = None


#: For the volume budgets of each period: the names of the times at the
#: start and end of each, the period's name, the characters of the date
#: that name it, the number of them in a year and whether the residual is
#: plotted each period in m3, rather than summed in km3
BUDGET_PERIODS = dict(
    monthly=('monthStart', 'monthEnd', 'month', 7, 12, False),
    daily=('dayStart', 'dayEnd', 'day', 10, 365, True),
)

#: The residual (m3) within which a daily budget's residual panel is
#: linear, and logarithmic beyond
RESIDUAL_LINTHRESH = 1.0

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
    log_dirs : list of str
        The directories that hold the case's logs

    log_names : list of str
        The names of the coupler's logs, in the order they were written,
        found in ``log_dirs`` when the step runs, since a job's logs are
        compressed when it ends

    has_ocean_series : bool
        Whether the ocean's monthly melt and frazil, from the run's
        diagnostics, are plotted beside the monthly water budget

    frazil_overstated : str or None
        When the run stopped overstating the ocean's frazil under the ice
        (``YYYY-MM-DD`` or ``never``), if it does in the months analyzed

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
        self.log_dirs = case.log_dirs
        self.log_names = []
        logs = case.find_logs('cpl')
        if period is not None:
            # a segment that starts before the period may run into it
            logs = select_segment_logs(logs, -np.inf, period[1])
        for path in logs:
            self.log_names.append(log_name(path))
        self.has_ocean_series = diagnostics is not None
        self.frazil_overstated = None
        if diagnostics is not None:
            self.frazil_overstated = diagnostics.frazil_overstated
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
        log_paths = resolve_logs(self.log_dirs, self.log_names)
        tables = read_budget_tables(log_paths)
        if self.period is not None:
            # a segment's log holds budgets past the period's end
            tables = [
                table
                for table in tables
                if _ends_in_period(table, *self.period)
            ]
        start = read_initial_start(log_paths)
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
        for budget, row, stem, title, ylabel, units, scale in EXCHANGES:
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
                        units,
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
        self,
        ds,
        row,
        stem,
        title,
        ylabel,
        units,
        scale,
        period,
        start,
        ds_ocean,
    ):
        """Plot the ocean's and glc's columns of one row, their sum, the
        residual, below, and the ocean's own monthly melt and frazil if
        given"""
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
            for component, label in [('ocn', 'ocean'), ('glc', 'glc')]
        ]
        residual = [
            Series(
                time,
                values.sel(component='*SUM*').values,
                'sum (residual)',
                color='black',
                marker=marker,
            )
        ]
        ds_data = xr.Dataset()
        ds_data[row] = values
        product_title = f'{title}, {period}'
        initial = _index_with_start(dates, start, period)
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
            if FRAZIL_LINES.intersection(ocean):
                product_title = add_frazil_caption(
                    product_title, [('ocean', self.frazil_overstated)]
                )
            self._log_ocean_series(dates, values, ocean)
        product_title = (
            f'{product_title.rstrip(".")}. '
            f'{_exchange_residual_caption(values, dates, initial, units)}'
        )
        plot = f'{stem}.png'
        data = f'{stem}.nc'
        plot_time_series(
            lines,
            plot,
            ylabel=ylabel,
            xlabel=MODEL_YEAR_LABEL,
            title=f'{title}, {period}',
            legend_outside=True,
            residual=residual,
            residual_ylabel=f'residual{ylabel[ylabel.index(" (") :]}',
        )
        ds_data.coords['date'] = ds.date
        write_netcdf(ds_data, data)
        self.add_product(
            plot=plot,
            data=data,
            group='conservation',
            gallery='coupler_budgets',
            title=product_title,
        )
        budget = str(ds.budget.attrs['long_name']).split()[0].upper()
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
    A step that plots the ocean's monthly and daily volume budgets where
    every term is measured, each with its residual below

    Outside the tidally forced cells, the volume changes by the melt under
    the ice, by frazil and by the transport out to the forced cells, each
    month.  Over the whole ocean, it changes by the melt, by frazil, split
    into the forced cells, the rest of the restoring strip, under land ice
    and the fully wet interior, and by the volume the tidal forcing adds in
    the forced cells, each month from the first whose means have that
    forcing's thickness tendency and each day whose means have the
    column sums of frazil and the tidal forcing.  No term is inferred from
    the others: the residual, the volume change less the sum of the other
    terms, checks that the budget closes.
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
        self.filenames = []
        if diagnostics.has_monthly_volume:
            self.filenames.append(MONTHLY_VOLUME_FILENAME)
        if diagnostics.has_daily_volume:
            self.filenames.append(DAILY_VOLUME_FILENAME)
        for filename in self.filenames:
            self.add_input_file(
                filename=filename,
                work_dir_target=f'{diagnostics.path}/{filename}',
            )
        self.add_dependency(diagnostics)

    def run(self):
        """
        Plot the monthly budgets of the cells outside the tidally forced
        ones and of the whole ocean, and the daily budget of the whole
        ocean, each summed over the months or days with every term
        """
        if MONTHLY_VOLUME_FILENAME in self.filenames:
            ds = xr.open_dataset(MONTHLY_VOLUME_FILENAME, decode_times=False)
            self._plot_interior(ds)
            self._plot_whole_ocean(ds)
        if DAILY_VOLUME_FILENAME in self.filenames:
            ds = xr.open_dataset(DAILY_VOLUME_FILENAME, decode_times=False)
            self._plot_daily(ds)

    def _plot_interior(self, ds):
        """
        Plot the monthly budget of the cells outside the tidally forced ones,
        summed from the start
        """
        names = [
            'interiorVolumeChange',
            'interiorMeltVolume',
            'interiorIceFrazilVolume',
            'interiorWetFrazilVolume',
            'outflow',
        ]
        missing = [name for name in names if name not in ds]
        if missing:
            self.logger.info(
                f'The monthly volume budget outside the tidally forced '
                f'cells lacks {", ".join(missing)}, so it is not plotted.'
            )
            return
        if 'interiorStripFrazilVolume' in ds:
            names.append('interiorStripFrazilVolume')
        terms = [
            Term('melt', ds.interiorMeltVolume.values, TERM_COLORS['melt'])
        ]
        terms.extend(_interior_frazil(ds))
        terms.append(
            Term(
                'transport in from the forced cells',
                -ds.outflow.values,
                TERM_COLORS['transport'],
            )
        )
        self._plot_budget(
            ds,
            ds.interiorVolumeChange.values,
            terms,
            np.ones(ds.sizes['Time'], dtype=bool),
            'interior_volume_budget_total',
            'Volume budget outside the tidally forced cells, summed from '
            'the start',
            names,
        )

    def _plot_whole_ocean(self, ds):
        """
        Plot the monthly budget of the whole ocean, with frazil by region
        and the tidal forcing, summed from the first month whose means have
        the tidal forcing
        """
        names = [
            'interiorVolumeChange',
            'forcedVolumeChange',
            'interiorMeltVolume',
            'forcedMeltVolume',
            'forcedFrazilVolume',
            'interiorIceFrazilVolume',
            'interiorWetFrazilVolume',
            'tidalForcingVolume',
        ]
        missing = [name for name in names if name not in ds]
        if missing:
            self.logger.info(
                f'The monthly volume budget of the whole ocean lacks '
                f'{", ".join(missing)}, so it is not plotted.'
            )
            return
        if 'interiorStripFrazilVolume' in ds:
            names.append('interiorStripFrazilVolume')
        tidal = ds.tidalForcingVolume.values
        measured = np.nonzero(np.isfinite(tidal))[0]
        if len(measured) == 0:
            self.logger.info(
                'No month has the tidal forcing measured, so the budget of '
                'the whole ocean is not plotted.'
            )
            return
        first = int(measured[0])
        in_period = np.arange(len(tidal)) >= first
        terms = [
            Term(
                'melt',
                ds.interiorMeltVolume.values + ds.forcedMeltVolume.values,
                TERM_COLORS['melt'],
            ),
            Term(
                'frazil in the tidally forced cells',
                ds.forcedFrazilVolume.values,
                TERM_COLORS['forced_frazil'],
            ),
        ]
        terms.extend(_interior_frazil(ds))
        terms.append(Term('tidal forcing', tidal, TERM_COLORS['tidal']))
        start = days_to_date(ds.monthStart.values[first])[:7]
        self._plot_budget(
            ds,
            ds.interiorVolumeChange.values + ds.forcedVolumeChange.values,
            terms,
            in_period,
            'volume_budget_total',
            f'Ocean volume budget, summed from {start}',
            names,
        )

    def _plot_daily(self, ds):
        """
        Plot the daily budget of the whole ocean, with frazil by region and
        the tidal forcing, summed over the days with every term
        """
        names = ['volumeChange', 'meltVolume', 'tidalForcingVolume']
        missing = [name for name in names if name not in ds]
        if 'frazilVolume' in ds:
            frazil = ['frazilVolume']
        else:
            frazil = ['forcedFrazilVolume'] + [
                name for name, _, _ in INTERIOR_FRAZIL if name in ds
            ]
            missing.extend(name for name in frazil if name not in ds)
        if missing:
            self.logger.info(
                f'The daily volume budget of the whole ocean lacks '
                f'{", ".join(missing)}, so it is not plotted.'
            )
            return
        terms = [Term('melt', ds.meltVolume.values, TERM_COLORS['melt'])]
        if 'frazilVolume' in ds:
            terms.append(Term('frazil', ds.frazilVolume.values))
        else:
            terms.append(
                Term(
                    'frazil in the tidally forced cells',
                    ds.forcedFrazilVolume.values,
                    TERM_COLORS['forced_frazil'],
                )
            )
            terms.extend(_interior_frazil(ds))
        terms.append(
            Term(
                'tidal forcing',
                ds.tidalForcingVolume.values,
                TERM_COLORS['tidal'],
            )
        )
        lines = [Term('volume change', ds.volumeChange.values)] + terms
        valid = _all_finite(lines)
        if not np.any(valid):
            self.logger.info(
                'No day has every term of the daily volume budget, so it is '
                'not plotted.'
            )
            return
        # the sum starts at the first day with every term; days before it,
        # as before the run wrote the column sums, are not left out of it
        first = int(np.nonzero(valid)[0][0])
        in_period = np.arange(ds.sizes['Time']) >= first
        start = days_to_date(ds.dayStart.values[first])
        self._plot_budget(
            ds,
            ds.volumeChange.values,
            terms,
            in_period,
            'daily_volume_budget_total',
            f'Ocean volume budget, daily, summed from {start}',
            names + frazil,
            period='daily',
        )

    def _plot_budget(
        self,
        ds,
        change,
        terms,
        in_period,
        stem,
        title,
        names,
        period='monthly',
    ):
        """
        Plot the volume change and the other terms of a monthly or daily
        budget, summed over the months or days in the period that have them
        all, with the residual, the change less the sum of the other terms,
        below
        """
        start_name, end_name, unit, date_length, _, each = BUDGET_PERIODS[
            period
        ]
        residual = change - sum(term.values for term in terms)
        lines = [Term('volume change', change, TERM_COLORS['change'])] + terms
        valid = in_period & _all_finite(lines)
        if not np.any(valid):
            self.logger.info(
                f'{title}: no {unit} has every term, so it is not plotted.'
            )
            return
        time = days_to_model_year(ds[end_name].values)[valid]
        summed = [
            _series(time, np.cumsum(term.values[valid]), term)
            for term in lines
        ]
        title = _with_left_out(title, valid[in_period], f'{unit}s')
        # the largest residual of a month or day, beside the largest term
        # then
        index = int(np.nanargmax(np.where(valid, np.abs(residual), np.nan)))
        largest = max(abs(term.values[index]) for term in lines)
        date = days_to_date(ds[start_name].values[index])[:date_length]
        when = 'on' if period == 'daily' else 'in'
        if each:
            # a residual of a few m3 a day is lost in its sum, and on a
            # linear scale beside a job's first day
            residual_series = Series(
                time,
                residual[valid],
                'residual',
                color='black',
                linewidth=0.5,
                marker='.',
            )
            residual_ylabel = f'{period} residual (m$^3$)'
            linthresh = RESIDUAL_LINTHRESH
            largest_residual = f'{_cubic_meters(residual[index])} m³'
        else:
            residual_series = _series(
                time,
                np.cumsum(residual[valid]),
                Term('residual', residual, 'black'),
            )
            residual_ylabel = 'residual (km$^3$)'
            linthresh = None
            largest_residual = f'{VOLUME_SCALE * residual[index]:.2g} km³'
        relative = abs(residual[index]) / largest if largest > 0 else np.nan
        caption = (
            f'{title}. Below, the residual: the volume change less the sum '
            f'of the other terms. Its largest in a {unit} is '
            f'{largest_residual}, {when} {date}, '
            f'{relative:.2g} of the largest term that {unit}.'
        )
        totals = ', '.join(
            f'{term.label} {VOLUME_SCALE * term.values[valid].sum():.6g}'
            for term in lines
        )
        self.logger.info(
            f'{title}, over the {np.count_nonzero(valid)} {unit}s with every '
            f'term (km3): {totals}, residual '
            f'{VOLUME_SCALE * residual[valid].sum():.3g}.  The largest '
            f'{period} residual is {VOLUME_SCALE * residual[index]:.3g} km3 '
            f'{when} {date}, {relative:.3g} of the largest term that {unit}.'
        )
        self._log_years(ds, lines, residual, valid, period)
        plot = f'{stem}.png'
        data = f'{stem}.nc'
        plot_time_series(
            summed,
            plot,
            ylabel='volume (km$^3$)',
            xlabel=MODEL_YEAR_LABEL,
            title=title,
            legend_outside=True,
            residual=[residual_series],
            residual_ylabel=residual_ylabel,
            residual_linthresh=linthresh,
        )
        ds_data = ds[[start_name, end_name] + names]
        ds_data['residual'] = ('Time', residual)
        ds_data.residual.attrs = dict(
            long_name='the volume change less the sum of the other terms',
            units='m3',
        )
        write_netcdf(ds_data, data)
        self.add_product(
            plot=plot,
            data=data,
            group='conservation',
            gallery='ocean_volume',
            title=caption,
        )

    def _log_years(self, ds, lines, residual, valid, period):
        """Log a budget in the first and last years with every month or
        day, in km3 per year"""
        start_name, _, _, _, per_year, _ = BUDGET_PERIODS[period]
        years = np.floor(days_to_model_year(ds[start_name].values)).astype(int)
        complete = [
            year
            for year in np.unique(years)
            if np.count_nonzero(valid & (years == year)) == per_year
        ]
        if not complete:
            return
        for year in sorted({complete[0], complete[-1]}):
            in_year = valid & (years == year)
            values = ', '.join(
                f'{term.label} {VOLUME_SCALE * term.values[in_year].sum():.4g}'
                for term in lines
            )
            self.logger.info(
                f'Volume budget in year {year} (km3): {values}, residual '
                f'{VOLUME_SCALE * residual[in_year].sum():.3g}.'
            )


def _interior_frazil(ds):
    """The frazil outside the tidally forced cells, by region: a run
    without a restoring strip has no frazil in one"""
    return [
        Term(label, ds[name].values, color)
        for name, label, color in INTERIOR_FRAZIL
        if name in ds
    ]


def _cubic_meters(value):
    """A volume in m3 for a caption: whole m3 from 100 m3, two significant
    figures below"""
    if abs(value) >= 100.0:
        return f'{value:,.0f}'
    return f'{value:.2g}'


def _all_finite(terms):
    """Whether every term is finite, for each month"""
    return np.all([np.isfinite(term.values) for term in terms], axis=0)


def _series(time, values, term):
    """A term's line, in km3"""
    return Series(time, VOLUME_SCALE * values, term.label, color=term.color)


def _with_left_out(title, valid, unit):
    """A sum's title, saying how many of the months without every term it
    leaves out"""
    left_out = np.count_nonzero(~valid)
    if left_out == 0:
        return title
    return f'{title} ({left_out} of {len(valid)} {unit} left out)'


def _exchange_residual_caption(values, dates, initial, units):
    """
    The caption on an exchange's residual: its largest, apart from the
    budget with the run's initial start, which books the ocean's initial
    export that glc never receives, beside the larger column then
    """
    residual = values.sel(component='*SUM*').values
    ocn = np.abs(values.sel(component='ocn').values)
    glc = np.abs(values.sel(component='glc').values)
    checked = np.isfinite(residual)
    if initial is not None:
        checked[initial] = False
    caption = "Below, the residual: the sum of the ocean's and glc's columns."
    if not np.any(checked):
        return caption
    index = int(np.nanargmax(np.where(checked, np.abs(residual), np.nan)))
    if residual[index] == 0.0:
        caption = (
            f'{caption} It is zero in every budget, to the precision the '
            f'coupler prints'
        )
    else:
        largest = max(ocn[index], glc[index])
        relative = abs(residual[index]) / largest if largest > 0 else np.nan
        caption = (
            f'{caption} Its largest is {residual[index]:.2g} {units}, in the '
            f'budget ending {dates[index][:10]}, {relative:.2g} of the larger '
            f'column then'
        )
    if initial is not None:
        caption = (
            f"{caption}, apart from the budget with the run's start, which "
            f"books the ocean's initial export that glc never receives"
        )
    return f'{caption}.'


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


def _index_with_start(dates, start, period):
    """The index of the budget whose period contains the start, or None if
    none does, as when the budgets begin after the run's start"""
    if start is None:
        return None
    start_days = _date_days(start)
    for index, date in enumerate(dates):
        end = _date_days(date)
        if end - _period_length(date, period) <= start_days < end:
            return index
    return None


def _date_days(date):
    """A coupler date, ``YYYY-MM-DD_SSSSS``, in days since 0001-01-01"""
    year, month, day = int(date[:4]), int(date[5:7]), int(date[8:10])
    seconds = int(date[11:16])
    return month_start_days(year, month) + day - 1 + seconds / 86400.0


def _period_length(date, period):
    """The length in days of the period a budget dated at its end covers"""
    if period == 'daily':
        return 1.0
    if period == 'monthly':
        # the month before the one the budget is dated in
        return float(DAYS_IN_MONTH[(int(date[5:7]) - 2) % 12])
    return 365.0
