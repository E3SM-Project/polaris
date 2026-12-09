"""
The runs of each MISOMIP experiment that the config names, and the monthly
means each holds
"""

import re
from typing import NamedTuple

from polaris.e3sm.analysis.calendar import month_start_days
from polaris.e3sm.analysis.runs import (
    E3smRun,
    StandaloneRun,
    month_range_key,
    select_months,
)

#: The pairs of ocean and MALI meshes the experiments run on
MESH_NAMES = ['misomip-o4km-li1km', 'misomip-o2km-li1km']

#: The experiments analyzed
EXPERIMENTS = [
    'ocean0',
    'ocean1',
    'ocean2',
    'ocean3',
    'ocean4',
    'iceocean1r',
    'iceocean1ra',
]

#: The experiments in which MALI evolves, coupled to the ocean
COUPLED_EXPERIMENTS = ['iceocean1r', 'iceocean1ra']

#: The experiments that continue from the end of another, whose initial
#: conditions hold their meshes and MALI's bed
CONTINUES_FROM = {'iceocean1ra': 'iceocean1r'}

#: The kinds of run, each a config option per experiment
RUN_KINDS = {'e3sm': 'e3sm_case', 'standalone': 'standalone'}

#: Why a run's frazil under the ice is overstated, for captions
FRAZIL_REASON = (
    'the model kept reporting frazil in columns that had stopped forming it'
)

#: A date in a config option, such as ``0090-01-01``
_DATE = re.compile(r'\d{4}-\d{2}-\d{2}')

#: The ocean's stream of monthly means and of daily global statistics
MONTHLY_STREAM = 'timeSeriesStatsMonthlyOutput'
DAILY_STREAM = 'globalStatsOutput'

#: The ocean's stream of daily means, which a run may write
DAILY_MEANS_STREAM = 'timeSeriesStatsDailyOutput'

#: The ocean's stream of layer thickness at the start of each month, which a
#: run may write
SNAPSHOT_STREAM = 'layerThicknessSnapshotOutput'

#: The ocean's stream of daily maxima, of the kinetic energy at cell centers,
#: which a run may write
CUSTOM_STREAM = 'timeSeriesStatsCustomOutput'


class ConfiguredRun(NamedTuple):
    """
    A run the config names, with the monthly means in the years analyzed

    Attributes
    ----------
    kind : str
        ``e3sm`` or ``standalone``

    path : str
        The case directory or the forward step's work directory

    run : polaris.e3sm.analysis.runs.E3smRun or StandaloneRun
        The run, for its ocean output

    monthly : list of polaris.streams.StreamFile
        The monthly means in the years analyzed

    key : str
        The months they cover, such as ``0001-01_0001-12``

    continues : ConfiguredRun or None
        The run of the same kind that this one continues from, whose initial
        conditions hold the meshes and MALI's bed, or ``None``.  It supplies
        only those, so it has no months.

    frazil_fix : str
        When the ocean stopped overstating its frazil under the ice: a date
        (``YYYY-MM-DD``), ``never``, or empty if it never did
    """

    kind: str
    path: str
    run: E3smRun | StandaloneRun
    monthly: list
    key: str
    continues: 'ConfiguredRun | None' = None
    frazil_fix: str = ''

    @property
    def initial_run(self):
        """The run whose initial conditions this run's analysis reads"""
        if self.continues is not None:
            return self.continues.initial_run
        return self.run

    @property
    def period(self):
        """The months analyzed, as days since 0001-01-01 from the start of
        the first to the end of the last"""
        first = self.monthly[0]
        last = self.monthly[-1]
        return (
            month_start_days(first.year, first.month),
            month_start_days(last.year, last.month + 1),
        )

    @property
    def frazil_overstated(self):
        """When the ocean stopped overstating its frazil under the ice
        (``YYYY-MM-DD``, or ``never``) if any of the months analyzed
        overstate it, or ``None``"""
        if not self.frazil_fix or self.frazil_fix == 'never':
            return self.frazil_fix or None
        year, month, day = (int(part) for part in self.frazil_fix.split('-'))
        if self.monthly:
            first = self.monthly[0]
            if (first.year, first.month, 1) >= (year, month, day):
                return None
        return self.frazil_fix


def get_frazil_caption(runs):
    """
    Get the caption on a product showing the ocean's frazil under the ice,
    for the runs that overstate it

    Parameters
    ----------
    runs : list of tuple
        The label of each run in the product and when it stopped
        overstating its frazil (``YYYY-MM-DD`` or ``never``), or ``None``
        if it doesn't in the months shown

    Returns
    -------
    caption : str or None
        The caption, or ``None`` if no run overstates its frazil.  A
        product of one run says "here" rather than naming it.
    """
    overstated = [(label, fix) for label, fix in runs if fix is not None]
    if not overstated:
        return None
    if len(runs) == 1:
        caption = f'Frazil under the ice is overstated here: {FRAZIL_REASON}.'
        fix = overstated[0][1]
        if fix != 'never':
            caption = (
                f'{caption} This is fixed from {fix}; earlier years are '
                f'affected.'
            )
        return caption
    labels = [label for label, _ in overstated]
    if len(labels) > 1:
        named = f'{", ".join(labels[:-1])} and {labels[-1]}'
    else:
        named = labels[0]
    caption = (
        f'Frazil under the ice is overstated in {named}: {FRAZIL_REASON}.'
    )
    for label, fix in overstated:
        if fix != 'never':
            caption = (
                f'{caption} In {label}, this is fixed from {fix}; earlier '
                f'years are affected.'
            )
    return caption


def add_frazil_caption(title, runs):
    """
    Add the caption on the ocean's frazil under the ice to a product's
    title, if any of its runs overstate it

    Parameters
    ----------
    title : str
        The product's title

    runs : list of tuple
        The label of each run in the product and when it stopped
        overstating its frazil, as for :py:func:`get_frazil_caption`

    Returns
    -------
    title : str
        The title, captioned if need be
    """
    caption = get_frazil_caption(runs)
    if caption is None:
        return title
    return f'{title}. {caption}'


def runs_section(mesh_name):
    """
    Get the config section naming the runs on a mesh

    Parameters
    ----------
    mesh_name : str
        The pair of meshes, such as ``misomip-o4km-li1km``

    Returns
    -------
    section : str
        The section
    """
    return f'misomip_analysis_{mesh_name}'


class NoMonthsInRange(ValueError):
    """
    A run the config names has no monthly means in the years analyzed
    """


def get_configured_runs(config, mesh_name, experiment, with_months=True):
    """
    Get the runs of an experiment that the config names

    Parameters
    ----------
    config : polaris.config.PolarisConfigParser
        The config options

    mesh_name : str
        The pair of meshes

    experiment : str
        The experiment, such as ``ocean0``

    with_months : bool, optional
        Whether to find the monthly means in the years analyzed.  A run
        another continues from supplies only its initial conditions, so it
        needs none in those years.

    Returns
    -------
    runs : dict of str to ConfiguredRun
        The runs, by kind

    Raises
    ------
    NoMonthsInRange
        If a run has no monthly means in the years analyzed
    """
    section = config[runs_section(mesh_name)]
    analysis = config['misomip_analysis']
    start_year = analysis.getint('start_year')
    end_year = analysis.getint('end_year')
    base_runs = dict()
    if experiment in CONTINUES_FROM:
        base_runs = get_configured_runs(
            config, mesh_name, CONTINUES_FROM[experiment], with_months=False
        )
    runs = dict()
    for kind, suffix in RUN_KINDS.items():
        path = section.get(f'{experiment}_{suffix}', '').strip()
        if not path:
            continue
        if kind == 'e3sm':
            run: E3smRun | StandaloneRun = E3smRun(path, 'mpaso')
        else:
            run = StandaloneRun(path)
        monthly = []
        if with_months:
            stream_files = run.find_stream_files(MONTHLY_STREAM)
            if not any(
                start_year <= stream_file.year <= end_year
                for stream_file in stream_files
            ):
                raise NoMonthsInRange(
                    f'The {kind} run of {experiment} on {mesh_name} has no '
                    f'monthly means in years {start_year} through '
                    f'{end_year}, the [misomip_analysis] start_year and '
                    f'end_year: {path}'
                )
            monthly = select_months(stream_files, start_year, end_year)
        continues = None
        if experiment in CONTINUES_FROM:
            base = CONTINUES_FROM[experiment]
            if kind not in base_runs:
                raise ValueError(
                    f'{experiment} continues from {base}, whose initial '
                    f'conditions hold its meshes, so set {base}_{suffix} in '
                    f'[{runs_section(mesh_name)}] too.'
                )
            continues = base_runs[kind]
        runs[kind] = ConfiguredRun(
            kind=kind,
            path=path,
            run=run,
            monthly=monthly,
            key=month_range_key(monthly) if monthly else '',
            continues=continues,
            frazil_fix=_get_frazil_fix(section, experiment, kind),
        )
    return runs


def _get_frazil_fix(section, experiment, kind):
    """When a run stopped overstating its frazil under the ice, from the
    config"""
    option = f'{experiment}_{kind}_frazil_fix'
    value = section.get(option, '').strip()
    if value in ('', 'never') or _DATE.fullmatch(value):
        return value
    raise ValueError(
        f'{option} is {value!r}, but must be a date (YYYY-MM-DD), never, or '
        f'empty.'
    )


def get_mean_months(config, experiment):
    """
    Get the number of months at the end of a run that time means cover

    Parameters
    ----------
    config : polaris.config.PolarisConfigParser
        The config options

    experiment : str
        The experiment

    Returns
    -------
    count : int
        The number of months
    """
    option = f'mean_months_{experiment}'
    if not config.has_option('misomip_analysis', option):
        option = 'mean_months'
    return config.getint('misomip_analysis', option)


def get_final_year(config, mesh_name, experiment):
    """
    Get the model year an experiment's E3SM run is to end with

    Parameters
    ----------
    config : polaris.config.PolarisConfigParser
        The config shared by the MISOMIP analysis tasks

    mesh_name : str
        The pair of meshes

    experiment : str
        The experiment

    Returns
    -------
    final_year : int or None
        The year, or ``None`` if the config doesn't give it
    """
    section = config[runs_section(mesh_name)]
    value = section.get(f'{experiment}_e3sm_final_year', '').strip()
    return int(value) if value else None


def get_summary_captions(config, mesh_name, experiment):
    """
    Get the captions file of an experiment's summary page

    Parameters
    ----------
    config : polaris.config.PolarisConfigParser
        The config shared by the MISOMIP analysis tasks

    mesh_name : str
        The pair of meshes

    experiment : str
        The experiment

    Returns
    -------
    captions : str
        The captions file, or an empty string if the experiment has no
        summary page
    """
    section = config[runs_section(mesh_name)]
    return section.get(f'{experiment}_summary', '').strip()
