from io import StringIO

from rich.console import Console

from gpu_clock.net import NetworkInfo
from gpu_clock.network_chart import (
    HISTORY_SECONDS,
    NetworkChart,
    NetworkHistory,
    RateSample,
    _draw_series,
    _series_columns,
    render_chart,
    render_trends,
)


def test_history_rolls_by_elapsed_time_and_retains_the_edge_sample():
    history = NetworkHistory()
    for at in range(HISTORY_SECONDS + 3):
        history.append(RateSample(at, at, None))

    chart = history.snapshot(HISTORY_SECONDS + 2.5)
    assert chart.samples[0].at == 3
    assert chart.samples[-1].at == HISTORY_SECONDS + 2
    assert len(chart.samples) == HISTORY_SECONDS
    assert history.snapshot(2 * HISTORY_SECONDS + 3).samples == ()


def test_scale_grows_for_a_peak_and_stays_put_until_it_expires():
    history = NetworkHistory()
    history.append(RateSample(0, 8, 900))
    history.append(RateSample(1, 14, 24))
    assert history.snapshot(1).ceiling == 1024

    history.append(RateSample(HISTORY_SECONDS + 0.1, 4, 16))
    assert history.snapshot(HISTORY_SECONDS + 0.1).ceiling == 32


def test_plot_keeps_the_peak_when_several_samples_share_one_column():
    chart = NetworkChart(
        600, (RateSample(599, 10, 0), RateSample(600, 1, 0)), 16
    )
    assert _series_columns(chart, 60, upload=True) == [{0: 10}]
    assert _series_columns(chart, 60, upload=False) == [{0: 0}]


def test_plot_does_not_interpolate_across_missing_samples_or_elapsed_gaps():
    chart = NetworkChart(
        600,
        (
            RateSample(595, 4, 0),
            RateSample(596, None, None),
            RateSample(597, 0, 0),
            RateSample(600, 0, 0),
        ),
        4,
    )
    assert _series_columns(chart, 601, upload=True) == [{5: 4}, {3: 0}, {0: 0}]
    assert set(_draw_series(chart, 601, 8, upload=True)) == {(0, 2), (1, 1), (1, 0)}


def test_plot_leaves_empty_history_to_the_right_and_puts_zero_at_the_baseline():
    chart = NetworkChart(100, (RateSample(100, 0, None),), 4)
    assert set(_draw_series(chart, 80, 16, upload=True)) == {(3, 0)}
    assert _draw_series(chart, 80, 16, upload=False) == {}


def test_plot_connects_adjacent_samples_from_right_to_left():
    chart = NetworkChart(600, (RateSample(599, 4, None), RateSample(600, 4, None)), 4)
    assert set(_draw_series(chart, 1801, 4, upload=True, braille=False)) == {
        (0, 0), (0, 1), (0, 2), (0, 3)
    }


def test_linux_virtual_console_has_ascii_chart_and_trends(monkeypatch):
    monkeypatch.setenv("TERM", "linux")
    fixture = NetworkChart(100, (RateSample(100, 0, 4),), 4)
    output = StringIO()
    console = Console(file=output, width=80)
    info = NetworkInfo(upload_bps=0, download_bps=4)
    console.print(render_chart(info, fixture, 60, 4), render_trends(info, fixture, 60))

    rendered = output.getvalue()
    assert rendered.isascii()
    assert "+ Up 0 B/s" in rendered and "- Down 4 B/s" in rendered
    assert "*" not in rendered
    assert rendered.index("Now") < rendered.index("-5 min") < rendered.index("-10 min")
    assert rendered.splitlines()[1].startswith("4 B/s +-")
