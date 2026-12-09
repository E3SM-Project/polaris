import numpy as np

from polaris.viz.time_series import Series, _zoom_range, plot_time_series


def _lines(spike):
    time = np.arange(1000.0)
    values = np.sin(time / 50.0)
    values[500] = spike
    return [Series(time, values, 'a'), Series(time, -values, 'b')]


def test_a_few_values_far_out_get_a_zoomed_panel(tmp_path):
    zoomed = plot_time_series(
        _lines(40.0), str(tmp_path / 'plot.png'), 'y', zoom=True
    )
    assert zoomed
    low, high = _zoom_range(_lines(40.0))
    assert -2.0 < low < -0.9
    assert 0.9 < high < 2.0


def test_values_all_on_scale_get_one_panel(tmp_path):
    zoomed = plot_time_series(
        _lines(0.5), str(tmp_path / 'plot.png'), 'y', zoom=True
    )
    assert not zoomed
