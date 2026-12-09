import pytest
import xarray as xr

from polaris.streams import StreamFile
from polaris.tasks.e3sm.analysis.misomip.plots import shows_frazil
from polaris.tasks.e3sm.analysis.misomip.runs import (
    ConfiguredRun,
    _get_frazil_fix,
    add_frazil_caption,
    get_frazil_caption,
)

OVERSTATED = (
    'Frazil under the ice is overstated here: the model kept reporting '
    'frazil in columns that had stopped forming it.'
)


def _run(frazil_fix, first_year):
    monthly = [
        StreamFile(path='', year=year, month=month, day=1, seconds=0)
        for year in range(first_year, first_year + 2)
        for month in range(1, 13)
    ]
    return ConfiguredRun(
        kind='e3sm',
        path='',
        run=None,  # type: ignore[arg-type]
        monthly=monthly,
        key='',
        frazil_fix=frazil_fix,
    )


def test_a_run_never_fixed_is_captioned():
    assert get_frazil_caption([('Ocean0', 'never')]) == OVERSTATED


def test_a_run_fixed_partway_says_from_when():
    caption = get_frazil_caption([('Ocean3', '0090-01-01')])

    assert caption == (
        f'{OVERSTATED} This is fixed from 0090-01-01; earlier years are '
        f'affected.'
    )


def test_a_run_that_does_not_overstate_frazil_is_not_captioned():
    title = 'Total melt flux and frazil under the ice'

    assert get_frazil_caption([('Ocean0', None)]) is None
    assert add_frazil_caption(title, [('Ocean0', None)]) == title


def test_a_comparison_names_the_runs_that_overstate_frazil():
    caption = get_frazil_caption(
        [
            ('Ocean0', None),
            ('Ocean3', '0090-01-01'),
            ('IceOcean1r', 'never'),
        ]
    )

    assert caption == (
        'Frazil under the ice is overstated in Ocean3 and IceOcean1r: the '
        'model kept reporting frazil in columns that had stopped forming '
        'it. In Ocean3, this is fixed from 0090-01-01; earlier years are '
        'affected.'
    )


def test_years_before_the_fix_overstate_frazil():
    assert _run('0090-01-01', first_year=88).frazil_overstated == (
        '0090-01-01'
    )


def test_years_from_the_fix_on_do_not_overstate_frazil():
    assert _run('0090-01-01', first_year=90).frazil_overstated is None


def test_a_run_without_the_option_does_not_overstate_frazil():
    assert _run('', first_year=1).frazil_overstated is None
    assert _run('never', first_year=1).frazil_overstated == 'never'


def test_the_option_must_be_a_date_never_or_empty():
    section = {'ocean3_e3sm_frazil_fix': '90-01-01'}

    with pytest.raises(ValueError, match='ocean3_e3sm_frazil_fix'):
        _get_frazil_fix(section, 'ocean3', 'e3sm')


def test_only_a_series_of_frazil_shows_frazil():
    ds = xr.Dataset(dict(totalMeltFlux=('Time', [1.0])))
    melt = [('totalMeltFlux', 1.0, 'melt')]
    frazil = melt + [('totalFrazilFlux', 1.0, 'frazil under the ice')]

    assert not shows_frazil(ds, melt)
    assert not shows_frazil(ds, frazil)
    ds['totalFrazilFlux'] = ('Time', [1.0])
    assert shows_frazil(ds, frazil)
