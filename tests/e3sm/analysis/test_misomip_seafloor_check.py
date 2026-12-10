import numpy as np
import pytest
import xarray as xr

from polaris.tasks.e3sm.analysis.misomip.diagnostics import (
    below_seafloor_check,
)


def _init():
    """Three cells with 3, 2 and 1 active layers of 3; edges between cells
    0 and 1 and between 1 and 2, and one on the boundary of cell 0"""
    ds = xr.Dataset()
    ds['maxLevelCell'] = ('nCells', np.array([3, 2, 1], dtype=np.int32))
    ds['cellsOnEdge'] = (
        ('nEdges', 'TWO'),
        np.array([[1, 2], [2, 3], [1, 0]], dtype=np.int32),
    )
    return ds


def _means(cell_value=None, edge_value=None):
    """Monthly means that are zero below the seafloor, except for a value at
    the cell or edge and level given"""
    ds = xr.Dataset()
    tendency = np.ones((1, 3, 3))
    tendency[0, 1, 2] = 0.0
    tendency[0, 2, 1:] = 0.0
    if cell_value is not None:
        tendency[(0,) + cell_value] = 2.0
    ds['frazilLayerThicknessTendency'] = (
        ('Time', 'nCells', 'nVertLevels'),
        tendency,
    )
    flux = np.zeros((1, 3, 3))
    # edge 0 is active in two layers, edge 1 in one, edge 2 in none
    flux[0, 0, :2] = 1.0
    flux[0, 1, 0] = 1.0
    if edge_value is not None:
        flux[(0,) + edge_value] = -3.0
    ds['normalLayerThicknessFlux'] = (
        ('Time', 'nEdges', 'nVertLevels'),
        flux,
    )
    return ds


def test_fields_zero_below_the_seafloor_pass():
    """Values in active layers, however large, are not checked"""
    below_seafloor_check(_init())(_means(), 'means.nc')


@pytest.mark.parametrize(
    'cell_value, edge_value, name',
    [
        ((2, 1), None, 'frazilLayerThicknessTendency'),
        (None, (0, 2), 'normalLayerThicknessFlux'),
        (None, (2, 0), 'normalLayerThicknessFlux'),
    ],
)
def test_a_value_below_the_seafloor_is_an_error(cell_value, edge_value, name):
    """A value below a cell's bottom layer, below the shallower cell of an
    edge or on an edge of the boundary names the field and the count"""
    check = below_seafloor_check(_init())
    with pytest.raises(ValueError, match=f'{name} in .*means.nc holds 1 '):
        check(_means(cell_value, edge_value), 'means.nc')
