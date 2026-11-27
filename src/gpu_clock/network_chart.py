from __future__ import annotations

from collections import deque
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
    dot_width = columns * (2 if braille else 1)
    dot_height = rows * (4 if braille else 1)
    upload = _draw_series(chart, dot_width, dot_height, upload=True, braille=braille)
    download = _draw_series(chart, dot_width, dot_height, upload=False, braille=braille)
    labels = {
        0: format_rate(chart.ceiling),
        rows // 2: format_rate(chart.ceiling * (rows - 1 - rows // 2) / (rows - 1)),
        rows - 1: "0 B/s",
    }
    legend = Text(no_wrap=True)
    up_marker, down_marker = ("↑", "↓") if braille else ("+", "*")
    legend.append(f"{up_marker} Up {format_rate(info.upload_bps)}", UP_STYLE)
    legend.append("    ")
    legend.append(f"{down_marker} Down {format_rate(info.download_bps)}", DOWN_STYLE)
    lines = [legend]
    corner, tick, vertical, horizontal = ("└", "┤", "│", "─") if braille else ("+", "+", "|", "-")
    for row in range(rows):
        axis = corner if row == rows - 1 else (tick if row in labels else vertical)
        line = Text(f"{labels.get(row, ''):>{label_width}} {axis}", style="dim", no_wrap=True)
        for col in range(columns):
            up = upload.get((row, col), 0)
            down = download.get((row, col), 0)
            if up or down:
                style = "bold white" if up and down else (UP_STYLE if up else DOWN_STYLE)
                glyph = chr(0x2800 + (up | down)) if braille else _ascii_point(up, down)
                # Override the axis dimming while drawing the series.
                line.append(glyph, f"not dim {style}")
            else:
                line.append(horizontal if row == rows - 1 else " ")
        lines.append(line)
    minus = "−" if braille else "-"
    left, middle, right = f"{minus}10 min", f"{minus}5 min", "Now"
    before_middle = (columns - len(middle)) // 2
    ticks = f"{left:<{before_middle}}{middle}"
    lines.append(Text(" " * (label_width + 2) + f"{ticks:<{columns - len(right)}}{right}", "dim"))
    return Group(*lines)


def _ascii_point(up: int, down: int) -> str:
    if up and down:
        return "#"
    return "+" if up else "*"


def render_trends(info: NetworkInfo, chart: NetworkChart, width: int) -> Group:
    blocks = "._-:=+*#" if getenv("TERM") == "linux" else _TREND_BLOCKS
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
            col = round((1 - age / HISTORY_SECONDS) * (columns - 1))
            segment[col] = max(segment.get(col, 0.0), rate)
        last_at = sample.at
    if segment:
        segments.append(segment)
    return segments


def _draw_series(
    chart: NetworkChart, width: int, height: int, *, upload: bool, braille: bool = True
) -> dict[tuple[int, int], int]:
    cells: dict[tuple[int, int], int] = {}
    for segment in _series_columns(chart, width, upload=upload):
        previous = None
        for x, value in segment.items():
            y = round((1 - min(1, value / chart.ceiling)) * (height - 1))
            x0, y0 = (x, y) if previous is None else previous
            steps = max(1, abs(y - y0), x - x0)
            for step in range(steps + 1):
                dot_x = round(x0 + (x - x0) * step / steps)
                dot_y = round(y0 + (y - y0) * step / steps)
                row, col = (dot_y // 4, dot_x // 2) if braille else (dot_y, dot_x)
                bit = _BRAILLE_BITS[dot_x % 2][dot_y % 4] if braille else 1
                cells[row, col] = cells.get((row, col), 0) | bit
            previous = (x, y)
    return cells
