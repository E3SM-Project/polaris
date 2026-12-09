import os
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
    load='C7',
    frazil='C8',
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
        The volume (m3) over each day or month

    linestyle : str, optional
        The line's style

    color : str, optional
        The line's color, from the style's cycle by default

    shown : numpy.ndarray, optional
        Where the term applies and its line is drawn, everywhere by default;
        elsewhere its values are zero, so that it adds nothing

    summed_with : numpy.ndarray, optional
        The values of another term, measured or inferred, that this one
        continues where it does not apply, so that summed from the start
        the two are one line, joined where one gives way to the other
    """

    label: str
    values: np.ndarray
    linestyle: str = '-'
    color: Optional[str] = None
    shown: Optional[np.ndarray] = None
    summed_with: Optional[np.ndarray] = None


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
        product_title = f'{title}, {period}'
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
            title=product_title,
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
    has the snapshots, the monthly budgets of the tidally forced cells and
    of the cells outside them

    The ocean's volume changes by the melt under the ice, by frazil, and by
    the volume the tidal forcing adds in the cells of the restoring strip
    whose sea-surface height it holds.  Each month, frazil is split into the
    tidally forced cells, the rest of the restoring strip, under land ice
    and the fully wet interior.  As the land ice on the ocean grows heavier,
    the water it displaces leaves through the forced cells, so that volume
    follows the change in the land-ice load.  The cells outside the forced
    ones change by their melt and frazil and by the transport out to the
    forced cells, a budget that closes to round-off, and the forced cells by
    their frazil, that transport and the tidal forcing.  Each month, the
    tidal forcing is measured where the monthly means have it, and otherwise
    inferred as what is left of the forced cells' budget.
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
        Plot the monthly budgets of the whole ocean and of the cells outside
        the tidally forced ones, summed from the start, the daily budget
        summed from the start for a run without them, and the volume beside
        the land-ice load, each day and summed from the start
        """
        ds_monthly = None
        monthly_total = False
        if os.path.exists(MONTHLY_VOLUME_FILENAME):
            ds_monthly = xr.open_dataset(
                MONTHLY_VOLUME_FILENAME, decode_times=False
            )
            self._plot_interior(ds_monthly)
            monthly_total = self._plot_by_region(ds_monthly)
        if not os.path.exists(DAILY_VOLUME_FILENAME):
            return
        ds = xr.open_dataset(DAILY_VOLUME_FILENAME, decode_times=False)
        time = days_to_model_year(ds.dayEnd.values)
        change = ds.volumeChange.values
        zeros = np.zeros(len(change))
        terms = [Term('volume change', change, color=TERM_COLORS['change'])]
        melt = zeros
        if 'meltVolume' in ds:
            melt = ds.meltVolume.values
            terms.append(Term('melt', melt, color=TERM_COLORS['melt']))
        has_frazil = 'frazilVolume' in ds
        frazil = zeros
        if has_frazil:
            frazil = ds.frazilVolume.values
            terms.append(
                Term(
                    _frazil_label(ds, change),
                    frazil,
                    color=TERM_COLORS['frazil'],
                )
            )
            self._log_frazil_samples(ds)
        surface = melt + frazil
        tidal_forcing = ds.attrs.get('tidal_forcing_type', 'none') != 'none'
        if 'tidalForcingInflow' in ds:
            inflow = ds.tidalForcingInflow.values
            rest = change - surface - inflow
            label = ds.tidalForcingInflow.attrs['long_name']
            terms.append(Term(label, inflow, color=TERM_COLORS['tidal']))
            rest_label = 'the rest' if has_frazil else 'the rest (with frazil)'
            terms.append(_rest_term(rest_label, rest))
        else:
            # forcing that sets the thickness directly gives no daily term,
            # but nothing else adds volume: the monthly budget outside the
            # forced cells closes to round-off
            rest = change - surface
            if not has_frazil:
                rest_label = 'the rest (with frazil)'
                terms.append(_rest_term(rest_label, rest))
            elif tidal_forcing:
                rest_label = 'tidal forcing, inferred (the rest of the budget)'
                terms.append(
                    Term(rest_label, rest, '--', TERM_COLORS['tidal'])
                )
            else:
                rest_label = 'the rest'
                terms.append(_rest_term(rest_label, rest))
        self._log_daily(ds, change, melt, frazil, rest, rest_label)
        if ds_monthly is not None and has_frazil:
            self._compare_with_monthly(ds, rest, ds_monthly)
        names = [
            'volumeChange',
            'meltVolume',
            'frazilVolume',
            'tidalForcingInflow',
        ]
        # a few days, as when the ice shelf calves, add far more volume
        # than the others, so the daily plot zooms in on the rest; the
        # monthly budget, which closes, is the one summed from the start
        self._plot_terms(
            time,
            terms,
            'volume_budget',
            'Ocean volume budget',
            ds,
            names,
            total=not monthly_total,
        )

        if 'landIceLoadChange' in ds:
            label = (
                'volume change less melt and frazil'
                if has_frazil
                else 'volume change less melt'
            )
            terms = [
                Term(label, change - surface, color=TERM_COLORS['change']),
                Term(
                    r'$-\Delta$(land-ice load)$/(\rho_0 g)$',
                    -ds.landIceLoadChange.values,
                    '--',
                    TERM_COLORS['load'],
                ),
            ]
            names = [
                'volumeChange',
                'meltVolume',
                'frazilVolume',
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

    def _plot_interior(self, ds):
        """
        Plot the monthly budget of the cells outside the tidally forced ones,
        summed from the start
        """
        if not all(name in ds for name in ['interiorVolumeChange', 'outflow']):
            self.logger.info(
                'The monthly volume budget lacks a term, so it is not plotted.'
            )
            return
        change = ds.interiorVolumeChange.values
        inflow = -ds.outflow.values
        terms = [Term('volume change', change, color=TERM_COLORS['change'])]
        rest = change - inflow
        names = ['interiorVolumeChange', 'outflow']
        parts = [
            ('interiorMeltVolume', 'melt', TERM_COLORS['melt'])
        ] + INTERIOR_FRAZIL
        for name, label, color in parts:
            if name in ds:
                terms.append(Term(label, ds[name].values, color=color))
                rest = rest - ds[name].values
                names.append(name)
        terms.append(
            Term(
                'transport in from the forced cells',
                inflow,
                color=TERM_COLORS['transport'],
            )
        )
        has_frazil = 'interiorWetFrazilVolume' in ds
        terms.append(
            _rest_term(
                'the rest' if has_frazil else 'the rest (with frazil)', rest
            )
        )
        valid = _all_finite(terms)
        if not np.any(valid):
            self.logger.info('No month has the volume at both of its ends.')
            return
        self._plot_summed_months(
            ds,
            terms,
            valid,
            'interior_volume_budget_total',
            'Volume budget outside the tidally forced cells, summed from '
            'the start',
            names,
        )
        index = int(np.nanargmax(np.where(valid, np.abs(rest), np.nan)))
        totals = ', '.join(
            f'{term.label} {term.values[valid].sum():.4g} m3' for term in terms
        )
        self.logger.info(
            f'Outside the tidally forced cells, over the '
            f'{np.count_nonzero(valid)} months with the volume at both '
            f'ends: {totals}.  The largest rest is {rest[index]:.4g} m3 in '
            f'the month ending {ds.monthEnd.values[index]:g} (days since '
            f'0001-01-01).'
        )

    def _plot_by_region(self, ds):
        """
        Plot the monthly budget of the whole ocean, with frazil by region,
        the tidal forcing, measured in the months whose means have it and
        otherwise inferred as what is left of the forced cells' budget, and
        the rest, summed from the start, and return whether it is plotted
        """
        needed = [
            'interiorVolumeChange',
            'forcedVolumeChange',
            'interiorMeltVolume',
            'forcedMeltVolume',
            'interiorIceFrazilVolume',
            'interiorWetFrazilVolume',
            'forcedFrazilVolume',
            'outflow',
        ]
        if not all(name in ds for name in needed):
            self.logger.info(
                'The monthly volume budget lacks melt, frazil or the '
                'transport, so the budget by region is not plotted.'
            )
            return False
        forced_frazil = ds.forcedFrazilVolume.values
        # the forced cells gain what the interior loses across their edges
        tidal = (
            ds.forcedVolumeChange.values
            - ds.forcedMeltVolume.values
            - forced_frazil
            - ds.outflow.values
        )
        change = ds.interiorVolumeChange.values + ds.forcedVolumeChange.values
        terms = [
            Term('volume change', change, color=TERM_COLORS['change']),
            Term(
                'melt',
                ds.interiorMeltVolume.values + ds.forcedMeltVolume.values,
                color=TERM_COLORS['melt'],
            ),
            Term(
                'frazil in the tidally forced cells',
                forced_frazil,
                color=TERM_COLORS['forced_frazil'],
            ),
        ]
        names = list(needed)
        for name, label, color in INTERIOR_FRAZIL:
            if name in ds:
                terms.append(Term(label, ds[name].values, color=color))
                if name not in names:
                    names.append(name)
        measured = np.zeros(len(tidal), dtype=bool)
        measured_part = np.zeros(len(tidal))
        if 'tidalForcingVolume' in ds:
            measured_volume = ds.tidalForcingVolume.values
            measured = np.isfinite(measured_volume)
            measured_part = np.where(measured, measured_volume, 0.0)
        inferred_part = np.where(measured, 0.0, tidal)
        if np.any(measured):
            # the rest then checks the forced cells' budget too
            terms.append(
                Term(
                    'tidal forcing, measured',
                    measured_part,
                    color=TERM_COLORS['tidal'],
                    shown=measured,
                    summed_with=inferred_part,
                )
            )
            names.append('tidalForcingVolume')
        if not np.all(measured):
            terms.append(
                Term(
                    "tidal forcing, inferred (the forced cells' residual)",
                    inferred_part,
                    '--',
                    TERM_COLORS['tidal'],
                    shown=~measured,
                    summed_with=measured_part,
                )
            )
        rest = change - sum(term.values for term in terms[1:])
        terms.append(_rest_term('the rest', rest))
        valid = _all_finite(terms)
        if not np.any(valid):
            self.logger.info('No month has the volume at both of its ends.')
            return False
        ds = ds.copy()
        ds['tidalForcingRemainder'] = ('Time', tidal)
        ds.tidalForcingRemainder.attrs = dict(
            long_name=(
                "the tidal forcing, inferred: the forced cells' volume change "
                'less their melt and frazil and the transport in from the '
                'interior'
            ),
            units='m3',
        )
        self._plot_summed_months(
            ds,
            terms,
            valid,
            'volume_budget_total',
            'Ocean volume budget, summed from the start',
            names + ['tidalForcingRemainder'],
        )
        self._log_years(ds, terms, valid)
        return True

    def _plot_summed_months(self, ds, terms, valid, stem, title, names):
        """Plot monthly terms summed from the start over the valid months"""
        time = days_to_model_year(ds.monthEnd.values)
        title = _with_left_out(title, valid, 'months')
        total = [_summed_series(time, valid, term) for term in terms]
        self._plot(
            total,
            stem,
            title,
            'volume (km$^3$)',
            ds,
            names,
            bounds=['monthStart', 'monthEnd'],
            xlabel=MODEL_YEAR_LABEL,
        )

    def _log_years(self, ds, terms, valid):
        """Log the budget by region of the first and last years with every
        month, in km3 per year"""
        years = np.floor(days_to_model_year(ds.monthStart.values)).astype(int)
        complete = [
            year
            for year in np.unique(years)
            if np.count_nonzero(valid & (years == year)) == 12
        ]
        if not complete:
            return
        for year in sorted({complete[0], complete[-1]}):
            in_year = valid & (years == year)
            values = ', '.join(
                f'{term.label} {VOLUME_SCALE * term.values[in_year].sum():.4g}'
                for term in terms
            )
            self.logger.info(
                f'Volume budget by region in year {year} (km3): {values}.'
            )

    def _log_frazil_samples(self, ds):
        """Log how far the daily frazil from samples of the global
        statistics is from the exact daily means, where a run has them"""
        if 'frazilVolumeFromMeans' not in ds:
            return
        samples = ds.frazilVolume.values
        means = ds.frazilVolumeFromMeans.values
        both = np.isfinite(samples) & np.isfinite(means) & (means != 0.0)
        if not np.any(both):
            return
        relative = np.abs(samples[both] / means[both] - 1.0)
        self.logger.info(
            f'Frazil from samples of the global statistics against the '
            f'daily means of its thickness tendency, over the '
            f'{np.count_nonzero(both)} days with both: relative difference '
            f'median {np.median(relative):.2e}, largest '
            f'{relative.max():.2e}.'
        )

    def _log_daily(self, ds, change, melt, frazil, rest, rest_label):
        """Log the daily budget's totals and its largest rest"""
        has_change = np.isfinite(change)
        if not np.any(has_change):
            self.logger.info('No day has the volume at both of its ends.')
            return
        valid = has_change & np.isfinite(frazil) & np.isfinite(rest)
        if 'volumeEndsFromSnapshots' in ds:
            filled = np.count_nonzero(ds.volumeEndsFromSnapshots.values > 0)
            if filled:
                self.logger.info(
                    f'{filled} days have the volume at an end from a '
                    f'snapshot of layer thickness, where the global '
                    f'statistics have none, as at the start of a segment.'
                )
        no_change = np.count_nonzero(~has_change)
        if no_change:
            self.logger.info(
                f'{no_change} days have no volume at an end and are left '
                f'out of the sums.'
            )
        without = np.count_nonzero(has_change & ~np.isfinite(frazil))
        if without:
            self.logger.info(
                f'{without} days with the volume at both ends have no '
                f'samples of frazil and are left out of the sums.'
            )
        if not np.any(valid):
            return
        self.logger.info(
            f'Over the {np.count_nonzero(valid)} days with every term: '
            f'volume change {change[valid].sum():.4g} m3, melt '
            f'{melt[valid].sum():.4g} m3, frazil {frazil[valid].sum():.4g} '
            f'm3, {rest_label} {rest[valid].sum():.4g} m3.'
        )
        index = int(np.nanargmax(np.where(valid, np.abs(rest), np.nan)))
        self.logger.info(
            f'The largest daily {rest_label} is {rest[index]:.4g} m3 on the '
            f'day ending {ds.dayEnd.values[index]:g} (days since '
            f'0001-01-01), when the volume changed by {change[index]:.4g} m3.'
        )

    def _compare_with_monthly(self, ds, rest, ds_monthly):
        """
        Log how far each month's sum of the daily frazil, from samples, is
        from the exact monthly frazil, and the daily rest from the forced
        cells' monthly remainder
        """
        names = [
            'forcedFrazilVolume',
            'interiorIceFrazilVolume',
            'interiorWetFrazilVolume',
        ]
        if not all(name in ds_monthly for name in names):
            return
        if 'interiorStripFrazilVolume' in ds_monthly:
            names.append('interiorStripFrazilVolume')
        monthly_frazil = sum(ds_monthly[name].values for name in names)
        day_start = ds.dayStart.values
        frazil = ds.frazilVolume.values
        relative = []
        rest_relative = []
        has_tidal = 'forcedVolumeChange' in ds_monthly and (
            'outflow' in ds_monthly
        )
        tidal = None
        if has_tidal and 'forcedMeltVolume' in ds_monthly:
            tidal = (
                ds_monthly.forcedVolumeChange.values
                - ds_monthly.forcedMeltVolume.values
                - ds_monthly.forcedFrazilVolume.values
                - ds_monthly.outflow.values
            )
        for index, (start, end) in enumerate(
            zip(
                ds_monthly.monthStart.values,
                ds_monthly.monthEnd.values,
                strict=True,
            )
        ):
            days = (day_start >= start) & (day_start < end)
            if np.count_nonzero(days) != int(round(end - start)):
                continue
            if (
                np.all(np.isfinite(frazil[days]))
                and monthly_frazil[index] != 0.0
            ):
                relative.append(
                    abs(frazil[days].sum() / monthly_frazil[index] - 1.0)
                )
            if (
                tidal is not None
                and np.isfinite(tidal[index])
                and tidal[index] != 0.0
                and np.all(np.isfinite(rest[days]))
            ):
                rest_relative.append(
                    abs(rest[days].sum() / tidal[index] - 1.0)
                )
        if relative:
            self.logger.info(
                f'Each month, the daily frazil from samples against the '
                f'monthly means of its thickness tendency, over '
                f'{len(relative)} months: relative difference median '
                f'{np.median(relative):.2e}, largest {max(relative):.2e}.'
            )
        if rest_relative:
            self.logger.info(
                f"Each month, the daily budget's rest against the forced "
                f"cells' monthly remainder, over {len(rest_relative)} "
                f'months: relative difference median '
                f'{np.median(rest_relative):.2e}, largest '
                f'{max(rest_relative):.2e}.'
            )

    def _plot_terms(
        self, time, terms, stem, title, ds, names, daily=True, total=True
    ):
        """
        Plot terms each day and summed from the start, as asked, the sum
        over the days that have them all, since a large day hides the others
        """
        valid = _all_finite(terms)
        if daily:
            self._plot(
                [_rate_series(time, term) for term in terms],
                f'{stem}_daily',
                f'{title}, daily',
                'volume (km$^3$ day$^{-1}$)',
                ds,
                names,
                zoom=True,
            )
        if not total:
            return
        summed = [_summed_series(time, valid, term) for term in terms]
        self._plot(
            summed,
            f'{stem}_total',
            _with_left_out(f'{title}, summed from the start', valid, 'days'),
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
        zoom=False,
    ):
        """
        Plot series and write the terms they come from, with a panel
        zoomed in on most of the values if asked and a few are far out
        """
        plot = f'{stem}.png'
        data = f'{stem}.nc'
        zoomed = plot_time_series(
            lines,
            plot,
            ylabel=ylabel,
            xlabel=xlabel,
            title=title,
            legend_outside=True,
            zoom=zoom,
        )
        names = list(bounds) + [name for name in names if name in ds]
        write_netcdf(ds[names], data)
        caption = title
        if zoomed:
            caption = (
                f'{title}. The lower panel zooms in on most of the days; '
                f'triangles at its edges mark the days off its scale.'
            )
        self.add_product(
            plot=plot,
            data=data,
            group='conservation',
            gallery='ocean_volume',
            title=caption,
        )


def _all_finite(terms):
    """Whether every term is finite, for each time"""
    return np.all([np.isfinite(term.values) for term in terms], axis=0)


def _rest_term(label, values):
    """The rest of a budget, dotted and in black, drawn last so that it is
    on top of the terms near zero"""
    return Term(label, values, ':', 'black')


def _rate_series(time, term):
    """A term's line each day or month, drawn only where it applies"""
    values = term.values
    if term.shown is not None:
        values = np.where(term.shown, values, np.nan)
    return _series(time, values, term)


def _summed_series(time, valid, term):
    """
    A term's line summed from the start over the valid days or months,
    with the term it continues, drawn only where it applies and joined to
    the line before it
    """
    values = term.values[valid]
    if term.summed_with is not None:
        values = values + term.summed_with[valid]
    total = np.cumsum(values)
    if term.shown is not None:
        shown = term.shown[valid].copy()
        if term.summed_with is not None:
            # from the last point of the other term's line
            shown[:-1] |= shown[1:] & ~shown[:-1]
        total = np.where(shown, total, np.nan)
    return _series(time[valid], total, term)


def _series(time, values, term):
    """A term's line, in km3 or km3 a day"""
    return Series(
        time,
        VOLUME_SCALE * values,
        term.label,
        color=term.color,
        linestyle=term.linestyle,
    )


def _with_left_out(title, valid, unit):
    """A sum's title, saying how many of the days or months without every
    term it leaves out"""
    left_out = np.count_nonzero(~valid)
    if left_out == 0:
        return title
    return f'{title} ({left_out} of {len(valid)} {unit} left out)'


def _frazil_label(ds, change):
    """The legend's label for frazil from samples of the global statistics:
    how often they are sampled, and how many days with a volume change have
    none"""
    samples = ds.frazilSamples.values
    sampled = samples[samples > 0]
    per_day = int(np.median(sampled)) if len(sampled) else 0
    label = (
        'frazil (from hourly samples)'
        if per_day == 24
        else f'frazil (from {per_day} samples a day)'
    )
    missing = np.count_nonzero(np.isfinite(change) & (samples == 0))
    if missing:
        label = f'{label}; {missing} days without'
    return label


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
