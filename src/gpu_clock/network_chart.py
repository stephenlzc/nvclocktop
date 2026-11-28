from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass
from os import getenv

from rich.console import Group
from rich.text import Text

from gpu_clock.net import NetworkInfo, format_rate


HISTORY_SECONDS = 600
SAMPLE_INTERVAL = 1.0
UP_STYLE = "#f19aed"
DOWN_STYLE = "#65dfaa"
_BRAILLE_BITS = ((1, 2, 4, 64), (8, 16, 32, 128))
_TREND_BLOCKS = "▁▂▃▄▅▆▇█"
_LEFT, _RIGHT, _UP, _DOWN = 1, 2, 4, 8
# Indexed by the directions in which a stroke leaves the cell.
_LINE_GLYPHS = " ───│┘└┴│┐┌┬│┤├┼"


@dataclass(frozen=True)
class RateSample:
    at: float
    upload: float | None
    download: float | None


@dataclass(frozen=True)
class NetworkChart:
    now: float
    samples: tuple[RateSample, ...]
    ceiling: float


class NetworkHistory:
    """Rolling samples and a shared scale with hysteresis."""

    def __init__(self) -> None:
        self._samples: deque[RateSample] = deque()
        self._ceiling = 4.0

    def append(self, sample: RateSample) -> None:
        self._samples.append(sample)
        self._expire(sample.at)
        if max(sample.upload or 0, sample.download or 0) <= self._ceiling:
            peak = max(
                max(point.upload or 0, point.download or 0) for point in self._samples
            )
            if peak > self._ceiling / 4:
                return
        else:
            peak = max(sample.upload or 0, sample.download or 0)
        ceiling = 4.0
        while peak > ceiling:
            ceiling *= 2
        self._ceiling = ceiling

    def snapshot(self, now: float) -> NetworkChart:
        self._expire(now)
        return NetworkChart(now, tuple(self._samples), self._ceiling)

    def _expire(self, now: float) -> None:
        while self._samples and self._samples[0].at < now - HISTORY_SECONDS:
            self._samples.popleft()


def render_chart(info: NetworkInfo, chart: NetworkChart, width: int, rows: int) -> Group:
    """Draw two labelled traces onto a shared linear vertical scale."""
    label_width = max(len(format_rate(chart.ceiling)), len("0 B/s"))
    columns = width - label_width - 2
    braille = getenv("TERM") != "linux"
    if braille:
        upload = _draw_series(chart, columns * 2, rows * 4, upload=True)
        download = _draw_series(chart, columns * 2, rows * 4, upload=False)
        up_style, down_style, shared_style = UP_STYLE, DOWN_STYLE, "bold white"
        up_marker, down_marker = "↑", "↓"
    else:
        upload = _draw_connected_series(chart, columns, rows, upload=True)
        download = _draw_connected_series(chart, columns, rows, upload=False)
        up_style, down_style, shared_style = "bright_magenta", "bright_green", "white"
        up_marker = down_marker = "─"
    labels = {
        0: format_rate(chart.ceiling),
        rows // 2: format_rate(chart.ceiling * (rows - 1 - rows // 2) / (rows - 1)),
        rows - 1: "0 B/s",
    }
    legend = Text(no_wrap=True)
    legend.append(f"{up_marker} Up {format_rate(info.upload_bps)}", up_style)
    legend.append("    ")
    legend.append(f"{down_marker} Down {format_rate(info.download_bps)}", down_style)
    lines = [legend]
    horizontal = "─" if braille else "_"
    for row in range(rows):
        axis = "└" if row == rows - 1 else ("┤" if row in labels else "│")
        line = Text(f"{labels.get(row, ''):>{label_width}} {axis}", style="dim", no_wrap=True)
        for col in range(columns):
            up = upload.get((row, col), 0)
            down = download.get((row, col), 0)
            if up or down:
                style = shared_style if up and down else (up_style if up else down_style)
                mask = up | down
                glyph = chr(0x2800 + mask) if braille else _LINE_GLYPHS[mask]
                # Override the axis dimming while drawing the series.
                line.append(glyph, f"not dim {style}")
            else:
                line.append(horizontal if row == rows - 1 else " ")
        lines.append(line)
    minus = "−" if braille else "-"
    left, middle, right = "Now", f"{minus}5 min", f"{minus}10 min"
    before_middle = (columns - len(middle)) // 2
    ticks = f"{left:<{before_middle}}{middle}"
    lines.append(Text(" " * (label_width + 2) + f"{ticks:<{columns - len(right)}}{right}", "dim"))
    return Group(*lines)


def render_trends(info: NetworkInfo, chart: NetworkChart, width: int) -> Group:
    blocks = "._-:=+o#" if getenv("TERM") == "linux" else _TREND_BLOCKS
    lines = []
    for upload, label, rate, style in (
        (True, "Up", info.upload_bps, UP_STYLE),
        (False, "Down", info.download_bps, DOWN_STYLE),
    ):
        prefix = f"{label:4} {format_rate(rate):>12}  "
        columns = width - len(prefix)
        trend = [-1] * columns
        for segment in _series_columns(chart, columns, upload=upload):
            for col, value in segment.items():
                level = min(7, int(value / chart.ceiling * 7))
                trend[col] = max(trend[col], level)
        line = "".join(blocks[level] if level >= 0 else " " for level in trend)
        lines.append(Text(prefix + line, style, no_wrap=True))
    return Group(*lines)


def _series_columns(
    chart: NetworkChart, columns: int, *, upload: bool
) -> list[dict[int, float]]:
    segments: list[dict[int, float]] = []
    segment: dict[int, float] = {}
    last_at = chart.now - HISTORY_SECONDS - SAMPLE_INTERVAL
    for sample in chart.samples:
        age = chart.now - sample.at
        if not 0 <= age <= HISTORY_SECONDS:
            continue
        rate = sample.upload if upload else sample.download
        if rate is None or sample.at - last_at > SAMPLE_INTERVAL * 1.5:
            if segment:
                segments.append(segment)
                segment = {}
        if rate is not None:
            col = round(age / HISTORY_SECONDS * (columns - 1))
            segment[col] = max(segment.get(col, 0.0), rate)
        last_at = sample.at
    if segment:
        segments.append(segment)
    return segments


def _plot_row(value: float, ceiling: float, height: int) -> int:
    return round((1 - min(1, value / ceiling)) * (height - 1))


def _draw_connected_series(
    chart: NetworkChart, width: int, height: int, *, upload: bool
) -> dict[tuple[int, int], int]:
    cells: dict[tuple[int, int], int] = defaultdict(int)
    for segment in _series_columns(chart, width, upload=upload):
        points = [
            (x, _plot_row(value, chart.ceiling, height))
            for x, value in reversed(segment.items())
        ]
        if len(points) == 1:
            x, y = points[0]
            cells[y, x] |= _LEFT | _RIGHT
        for (start, start_row), (end, end_row) in zip(points, points[1:]):
            row = start_row
            for x in range(start + 1, end + 1):
                target_row = round(start_row + (end_row - start_row) * (x - start) / (end - start))
                cells[row, x - 1] |= _RIGHT
                cells[row, x] |= _LEFT
                for y in range(min(row, target_row), max(row, target_row)):
                    cells[y, x] |= _DOWN
                    cells[y + 1, x] |= _UP
                row = target_row
    return cells


def _draw_series(
    chart: NetworkChart, width: int, height: int, *, upload: bool
) -> dict[tuple[int, int], int]:
    cells: dict[tuple[int, int], int] = {}
    for segment in _series_columns(chart, width, upload=upload):
        previous = None
        for x, value in segment.items():
            y = _plot_row(value, chart.ceiling, height)
            x0, y0 = (x, y) if previous is None else previous
            steps = max(1, abs(y - y0), abs(x - x0))
            for step in range(steps + 1):
                dot_x = round(x0 + (x - x0) * step / steps)
                dot_y = round(y0 + (y - y0) * step / steps)
                row, col = dot_y // 4, dot_x // 2
                bit = _BRAILLE_BITS[dot_x % 2][dot_y % 4]
                cells[row, col] = cells.get((row, col), 0) | bit
            previous = (x, y)
    return cells
