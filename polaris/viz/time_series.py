import warnings
from typing import NamedTuple

import numpy as np
from matplotlib.figure import Figure

from polaris.viz.style import mplstyle_context


class Series(NamedTuple):
    """
    One line of a time-series plot

    Attributes
    ----------
    time : numpy.ndarray
        The times

    values : numpy.ndarray
        The values at those times

    label : str
        The label in the legend

    color : str, optional
        The line's color, from the style's cycle by default

    linestyle : str, optional
        The line's style

    linewidth : float, optional
        The line's width, from the style by default

    marker : str, optional
        A marker at each value, which shows a series of a few values
    """

    time: np.ndarray
    values: np.ndarray
    label: str
    color: str | None = None
    linestyle: str = '-'
    linewidth: float | None = None
    marker: str | None = None


def plot_time_series(
    series,
    out_filename,
    ylabel,
    xlabel='time (years)',
    title=None,
    ensemble=None,
    ensemble_label='ensemble range',
    figsize=(8.0, 4.0),
    xlim=None,
    ylim=None,
    legend_outside=False,
    zoom=False,
    residual=None,
    residual_ylabel='residual',
    residual_linthresh=None,
):
    """
    Plot time series as lines, optionally over an ensemble's range

    With ``residual``, a budget's residual is drawn in a panel below, on its
    own scale, with a line at zero, so that any departure from zero shows.

    With ``zoom``, if a few values are far outside the range where the
    lines spend most of their time, the lines are drawn twice: above, at
    full scale, and below, zoomed to that range, with a triangle at the
    edge for each value off its scale.

    Parameters
    ----------
    series : list of polaris.viz.time_series.Series
        The lines, in the order they are drawn and listed in the legend

    out_filename : str
        The image file to write

    ylabel : str
        The label of the y axis, with units

    xlabel : str, optional
        The label of the x axis

    title : str, optional
        The title

    ensemble : list of polaris.viz.time_series.Series, optional
        Members of an ensemble, drawn as thin grey lines over the shaded
        range between their minimum and maximum at each time.  For the
        range, the members are interpolated to the times of the longest,
        and each counts only within its own times.

    ensemble_label : str, optional
        The legend entry for the ensemble's range

    figsize : tuple of float, optional
        The figure's width and height in inches

    xlim : tuple of float, optional
        The limits of the x axis

    ylim : tuple of float, optional
        The limits of the y axis, from the lines and the ensemble by default

    legend_outside : bool, optional
        Whether to place the legend to the right of the axes, so it hides no
        lines

    zoom : bool, optional
        Whether to add a panel zoomed to the range of all but the
        :py:data:`ZOOM_PERCENTILE` percent of the values furthest out in
        either direction, if any value is off it.  Not with ``ensemble`` or
        ``ylim``.

    residual : list of polaris.viz.time_series.Series, optional
        Lines drawn in a panel below, on their own scale, such as the
        residual of a budget whose terms are the lines above

    residual_ylabel : str, optional
        The label of the residual panel's y axis, with units

    residual_linthresh : float, optional
        If given, the residual panel's y axis is symmetric-logarithmic,
        linear within this distance of zero, so that small residuals show
        beside a few large ones

    Returns
    -------
    zoomed : bool
        Whether the plot has the zoomed panel
    """
    zoom_range = None
    if zoom:
        if ensemble or ylim is not None:
            raise ValueError('A zoomed plot has no ensemble or ylim.')
        zoom_range = _zoom_range(series)
    with mplstyle_context():
        fig, axes, residual_ax = _make_axes(
            figsize, zoom_range is not None, bool(residual)
        )
        ax = axes[-1]
        if ensemble:
            _plot_ensemble(ax, ensemble, ensemble_label)
        for panel in axes:
            _plot_lines(panel, series)
            panel.set_ylabel(ylabel)
        if zoom_range is not None:
            _zoom(ax, series, zoom_range)
        bottom = ax
        if residual_ax is not None:
            residual_ax.axhline(0.0, color='0.5', linewidth=0.8)
            _plot_lines(residual_ax, residual)
            residual_ax.set_ylabel(residual_ylabel)
            if residual_linthresh is not None:
                residual_ax.set_yscale('symlog', linthresh=residual_linthresh)
            bottom = residual_ax
        bottom.set_xlabel(xlabel)
        if title is not None:
            axes[0].set_title(title)
        _add_legend(ax, residual_ax, legend_outside, bool(ensemble))
        if residual_ax is not None:
            axes.append(residual_ax)
        for panel in axes:
            panel.grid(True, alpha=0.3)
            # values such as a volume of 36625 km3, or a time of 105.004
            # years in a short span, read in full, not as an offset
            panel.ticklabel_format(axis='x', useOffset=False)
            if panel.get_yscale() == 'linear':
                panel.ticklabel_format(axis='y', useOffset=False)
        if xlim is not None:
            ax.set_xlim(xlim)
        if ylim is not None:
            ax.set_ylim(ylim)
        fig.savefig(out_filename, bbox_inches='tight')
    return zoom_range is not None


def _make_axes(figsize, zoomed, has_residual):
    """
    The figure, its panels of lines, the full-scale one first if zoomed,
    and the residual's panel or None, taller for each extra panel
    """
    ratios = [1, 2] if zoomed else [2]
    if has_residual:
        ratios.append(1)
    width, height = figsize
    fig = Figure(figsize=(width, height * sum(ratios) / 2))
    if len(ratios) == 1:
        return fig, [fig.add_subplot(111)], None
    axes = list(
        fig.subplots(
            len(ratios),
            1,
            sharex=True,
            gridspec_kw=dict(height_ratios=ratios),
        )
    )
    residual_ax = axes.pop() if has_residual else None
    return fig, axes, residual_ax


def _plot_ensemble(ax, ensemble, ensemble_label):
    """Draw an ensemble's range and its members"""
    time, lower, upper = _ensemble_range(ensemble)
    ax.fill_between(time, lower, upper, color='0.85', label=ensemble_label)
    for member in ensemble:
        ax.plot(
            member.time,
            member.values,
            color=member.color or '0.6',
            linestyle=member.linestyle,
            linewidth=member.linewidth or 0.5,
        )


def _add_legend(ax, residual_ax, legend_outside, has_ensemble):
    """A legend for the lines of every panel, beside the main one"""
    handles, labels = ax.get_legend_handles_labels()
    if residual_ax is not None:
        more_handles, more_labels = residual_ax.get_legend_handles_labels()
        handles, labels = handles + more_handles, labels + more_labels
    if len(handles) < 2 and not has_ensemble:
        return
    if legend_outside:
        ax.legend(
            handles, labels, loc='center left', bbox_to_anchor=(1.02, 0.5)
        )
    else:
        ax.legend(handles, labels, loc='best')


#: The percent of the values furthest out in each direction that a zoomed
#: panel leaves off its scale
ZOOM_PERCENTILE = 0.5

#: The margin of a zoomed panel, as a fraction of its range
ZOOM_MARGIN = 0.15


def _plot_lines(ax, series):
    """Draw the lines on one set of axes"""
    for line in series:
        kwargs = dict(
            label=line.label,
            linestyle=line.linestyle,
        )
        if line.color is not None:
            kwargs['color'] = line.color
        if line.linewidth is not None:
            kwargs['linewidth'] = line.linewidth
        if line.marker is not None:
            kwargs['marker'] = line.marker
        ax.plot(line.time, line.values, **kwargs)


def _zoom_range(series):
    """
    The range of a zoomed panel, from the values of all the lines, or None
    if every value is within it
    """
    values = np.concatenate(
        [np.asarray(line.values, dtype=float).ravel() for line in series]
    )
    values = values[np.isfinite(values)]
    if len(values) == 0:
        return None
    low, high = np.percentile(
        values, [ZOOM_PERCENTILE, 100.0 - ZOOM_PERCENTILE]
    )
    margin = ZOOM_MARGIN * (high - low)
    low, high = low - margin, high + margin
    if high <= low or np.all((values >= low) & (values <= high)):
        return None
    return low, high


def _zoom(ax, series, zoom_range):
    """
    Zoom the axes to the range, with a triangle at its edge for each value
    off it, in its line's color
    """
    low, high = zoom_range
    ax.set_ylim(low, high)
    for line in series:
        time = np.asarray(line.time)
        values = np.asarray(line.values, dtype=float)
        for off, edge, marker in [
            (values > high, high, '^'),
            (values < low, low, 'v'),
        ]:
            if not np.any(off):
                continue
            kwargs = dict(linestyle='none', marker=marker, clip_on=False)
            if line.color is not None:
                kwargs['color'] = line.color
            ax.plot(time[off], np.full(np.count_nonzero(off), edge), **kwargs)


def _ensemble_range(ensemble):
    """
    The minimum and maximum of an ensemble at the times of its longest
    member, from the members that have a value at each time
    """
    longest = max(ensemble, key=lambda member: len(member.time))
    time = np.asarray(longest.time)
    members = []
    for member in ensemble:
        valid = np.isfinite(member.values)
        member_time = np.asarray(member.time)[valid]
        values = np.asarray(member.values)[valid]
        if len(values) == 0:
            continue
        members.append(
            np.interp(time, member_time, values, left=np.nan, right=np.nan)
        )
    members_array = np.array(members)
    # times where no member has a value are left blank
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', category=RuntimeWarning)
        lower = np.nanmin(members_array, axis=0)
        upper = np.nanmax(members_array, axis=0)
    return time, lower, upper
