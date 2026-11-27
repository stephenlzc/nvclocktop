"""The tests of the Disk and the Log panel in the layout."""

from __future__ import annotations

from argparse import Namespace
from datetime import datetime
import io
import pathlib
import subprocess
import types

import pytest
from rich.align import Align
from rich.console import Console

from gpu_clock import layout
from gpu_clock.cpu import CpuInfo
from gpu_clock.disk import DiskInfo
from gpu_clock.figlet import render_time_cells
from gpu_clock.gpu import GpuInfo, GpuSummary
from gpu_clock.net import InterfaceInfo, NetworkInfo
from gpu_clock.syslog import LEVEL_ERROR, LEVEL_INFO, LogInfo, LogLine
from gpu_clock.theme import clock_text


REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]

#: The tag with the layout of v1.0, the layout must not change without it.
BASELINE_TAG = "baseline-v1.0"

LONG_LOG_LINE = "x" * 300


@pytest.fixture
def fixed_clock(monkeypatch):
    """Freeze the snapshot clock so the rendered art is deterministic."""

    class _FixedDatetime:
        @staticmethod
        def now():
            return datetime(2026, 5, 14, 19, 20, 9)

    monkeypatch.setattr(layout, "datetime", _FixedDatetime)
    return datetime(2026, 5, 14, 19, 20, 9)


def _disk_info() -> DiskInfo:
    return DiskInfo(
        available=True,
        error=None,
        total=1024**4,
        used=512 * 1024**3,
        free=512 * 1024**3,
        use_percent=50.0,
        read_bps=2048.0,
        write_bps=512.0,
    )


def _log_info(count: int = 10, long_line: bool = False) -> LogInfo:
    lines = []
    for index in range(count):
        text = LONG_LOG_LINE if long_line else f"12:01:{index:02d} the message {index}"
        lines.append(LogLine(text=text, level=LEVEL_ERROR if index == 0 else LEVEL_INFO))
    return LogInfo(available=True, error=None, lines=tuple(lines))


def _network_info() -> NetworkInfo:
    return NetworkInfo(
        interfaces=(InterfaceInfo("en0", "192.168.1.23", "fe80::1", True),),
        default_interface="en0",
        public_ipv4="203.0.113.7",
        upload_bps=1.2 * 1024 * 1024,
        download_bps=5.6 * 1024 * 1024,
        bytes_sent=12 * 1024**3,
        bytes_recv=104 * 1024**3,
    )


def _render(
    width: int,
    height: int,
    disk_info: DiskInfo | None = None,
    log_info: LogInfo | None = None,
    module=layout,
    v1_0: bool = False,
) -> str:
    """Render a snapshot with the given layout module."""
    args = Namespace(clock="12h", show_seconds=True, font="terrace", theme="rainbow")
    cpu_info = CpuInfo(
        "Apple M4 Pro", 42.0, [10.0] * 12, 12.3, 24.0, (1.2, 1.5, 1.6), 14, 4.4, 45.0
    )
    gpu_info = GpuInfo(
        True,
        None,
        [
            GpuSummary(
                "Apple M4 Pro",
                33.0,
                4096.0,
                12288.0,
                45.0,
                5.2,
                21.0,
                30.0,
                "1.0",
                "Apple",
                14,
                "Unified",
            )
        ],
        [],
    )
    console = Console(width=width, height=height, file=io.StringIO())
    if v1_0:
        # The layout of v1.0 does not know the Disk and the Log panel.
        console.print(
            module.build_snapshot(
                args,
                cpu_info,
                gpu_info,
                False,
                width,
                height,
                _network_info(),
            )
        )
        return console.file.getvalue()
    console.print(
        module.build_snapshot(
            args,
            cpu_info,
            gpu_info,
            False,
            width,
            height,
            _network_info(),
            disk_info,
            log_info,
        )
    )
    return console.file.getvalue()


def _panel_lines(rendered: str, title: str) -> list[str]:
    """The lines of the panel with the given title."""
    body = rendered.splitlines()
    tops = [line for line in body if line.startswith("┌") and title in line]
    if not tops:
        return []
    top = tops[0]
    title_index = top.index(title)
    start = top.rindex("┌", 0, title_index)
    end = top.index("┐", title_index)
    lines = []
    for line in body[body.index(top) + 1 :]:
        if line.startswith("└"):
            break
        lines.append(line[start + 1 : end])
    return lines


# --- the panels --------------------------------------------------------------


def test_the_disk_panel_shows_the_values(fixed_clock):
    """AC-29: the Disk panel shows the capacity and the throughput."""
    rendered = _render(140, 40, disk_info=_disk_info(), log_info=_log_info())
    panel = "\n".join(_panel_lines(rendered, "Disk"))

    for label in ("Total", "Used", "Avail", "Use%", "Read", "Write"):
        assert label in panel, f"{label} is missing"
    assert "50.0%" in panel
    assert "1.0 TB" not in panel  # the unit is GB, the same as format_bytes
    assert "1024.0 GB" in panel
    assert "2.0 KB/s" in panel
    assert "512 B/s" in panel


def test_the_log_panel_shows_the_lines(fixed_clock):
    """AC-37: at most ten lines, the newest ones."""
    rendered = _render(140, 40, disk_info=_disk_info(), log_info=_log_info(10))
    panel = _panel_lines(rendered, "Log")

    messages = [line for line in panel if "the message" in line]
    assert len(messages) == 10
    assert "the message 9" in messages[-1]


def test_the_log_panel_shows_n_a_without_a_cache(fixed_clock):
    """FR-4.3/Q-10: without lines the panel shows N/A."""
    rendered = _render(140, 40, disk_info=_disk_info(), log_info=LogInfo(True, None, ()))

    assert "N/A" in "\n".join(_panel_lines(rendered, "Log"))


def test_a_long_log_line_is_cut_off(fixed_clock):
    """AC-42: a long line is cut off, the panel does not grow."""
    rendered = _render(140, 40, disk_info=_disk_info(), log_info=_log_info(3, long_line=True))
    panel = _panel_lines(rendered, "Log")
    short = _render(140, 40, disk_info=_disk_info(), log_info=_log_info(3))

    # The panel does not grow, the line is cut off (AC-42).
    assert len(panel) == len(_panel_lines(short, "Log"))
    assert any(line.rstrip().endswith("…") for line in panel)
    assert all(len(line) <= 92 for line in panel)


def test_the_disk_and_log_panels_can_be_switched_off(fixed_clock):
    """AC-45/AC-46: without the data there is no panel."""
    rendered = _render(140, 40)

    assert "Disk" not in rendered
    assert "Log" not in rendered


# --- the layout --------------------------------------------------------------


@pytest.mark.parametrize(("width", "height"), [(100, 40), (120, 40), (140, 40)])
def test_the_three_columns_stay_next_to_each_other(fixed_clock, width, height):
    """AC-1: the CPU, the Network and the GPU panel keep their row."""
    rendered = _render(width, height, disk_info=_disk_info(), log_info=_log_info())
    panel_lines = [line for line in rendered.splitlines() if "Network" in line]

    assert panel_lines, "the Network panel is missing"
    assert "CPU" in panel_lines[0]
    assert "GPU" in panel_lines[0]
    assert "…" not in rendered


def test_a_short_terminal_keeps_the_core_rows(fixed_clock):
    """AC-47: a short terminal keeps the v1.0 rows, the new panels fold away."""
    rendered = _render(90, 24, disk_info=_disk_info(), log_info=_log_info())
    lines = rendered.splitlines()

    assert len(lines) == 24
    assert "192.168.1.23" in rendered
    assert "1.2 MB/s" in rendered
    assert "5.6 MB/s" in rendered
    # The Disk and the Log panel do not fit, they are left out (section 3.3).
    assert "Disk" not in rendered
    assert "Log" not in rendered


def test_a_tall_terminal_shows_the_new_panels(fixed_clock):
    """The Disk and the Log panel sit below the row of v1.0."""
    rendered = _render(90, 40, disk_info=_disk_info(), log_info=_log_info())

    assert "Disk" in rendered
    assert "Log" in rendered
    assert "Total" in rendered
    assert "the message" in rendered


# --- the height budget (D1) --------------------------------------------------


#: The sizes of the test report of the first round.
BUDGET_SIZES = [
    (140, 40),
    (120, 40),
    (100, 40),
    (100, 31),
    (100, 30),
    (100, 29),
    (100, 28),
    (90, 40),
    (90, 24),
]


@pytest.mark.parametrize(("width", "height"), BUDGET_SIZES)
def test_the_output_never_grows_over_the_terminal(fixed_clock, width, height):
    """D1: the number of lines never exceeds the height of the terminal.

    The budget of the header has to count the coloured clock as it is
    rendered, the clock text is one line taller than the art (D1).
    """
    rendered = _render(width, height, disk_info=_disk_info(), log_info=_log_info())
    lines = rendered.splitlines()

    assert len(lines) <= height, f"{width}x{height} wrote {len(lines)} lines"


def test_the_header_budget_counts_the_coloured_clock(fixed_clock):
    """D1: the budget of the header is the height of the rendered clock.

    The clock text is one line taller than the art, the budget has to count
    the rendered text.
    """
    art, widths = render_time_cells("07:20:09 PM", font="terrace")
    clock = clock_text(art, "rainbow", widths)

    console = Console(width=140, height=40, file=io.StringIO())
    console.print(Align.center(clock, width=140))
    rendered_lines = len(console.file.getvalue().splitlines())

    # The clock, the date, the help line and the blank line below them.
    assert layout._header_height(clock, 140) == rendered_lines + 3


def test_the_header_budget_counts_the_wrapped_clock(fixed_clock):
    """D1: a narrow terminal wraps the clock, the budget counts the lines.

    The art of the clock is wider than a narrow terminal, the clock is
    wrapped then and takes more than one line per row of the art.
    """
    art, widths = render_time_cells("07:20:09 PM", font="standard")
    clock = clock_text(art, "rainbow", widths)

    console = Console(width=70, height=40, file=io.StringIO())
    console.print(Align.center(clock, width=70))
    rendered_lines = len(console.file.getvalue().splitlines())

    # The clock is really wrapped, the budget has to see that.
    assert rendered_lines > len(clock.plain.split("\n"))
    assert layout._header_height(clock, 70) == rendered_lines + 3


@pytest.mark.parametrize(("width", "height"), BUDGET_SIZES)
def test_the_disk_panel_shows_every_field_or_is_gone(fixed_clock, width, height):
    """D1/AC-29: the Disk panel has all its fields or it is not there.

    A panel with a missing field is not allowed, the fields are never cut
    off either.
    """
    rendered = _render(width, height, disk_info=_disk_info(), log_info=_log_info())
    panel = "\n".join(_panel_lines(rendered, "Disk"))

    if not panel:
        # The panel is not there at all, no half panel is left over.
        assert "Disk" not in rendered
        return

    for label in ("Total", "Used", "Avail", "Use%", "Read", "Write"):
        assert label in panel, f"{label} is missing at {width}x{height}"
    # No value is cut off with an ellipsis (AC-29).
    assert "…" not in panel


def test_a_short_terminal_keeps_the_disk_fields(fixed_clock):
    """D1: a short terminal gets the fields next to each other.

    The fields are not left out, they share the rows of the panel.
    """
    rendered = _render(100, 30, disk_info=_disk_info(), log_info=_log_info())
    panel = "\n".join(_panel_lines(rendered, "Disk"))

    assert panel, "the Disk panel is missing at 100x30"
    for label in ("Total", "Used", "Avail", "Use%", "Read", "Write"):
        assert label in panel, f"{label} is missing"
    assert "…" not in panel
    assert "1024.0 GB" in panel
    assert "50.0%" in panel


#: The narrow screens of the third round.
NARROW_SIZES = [(54, 48), (60, 40), (70, 40), (80, 40)]


@pytest.mark.parametrize(("width", "height"), NARROW_SIZES)
def test_a_narrow_screen_cuts_no_value_off(fixed_clock, width, height):
    """D1: a narrow screen cuts no value of the Disk panel off.

    A panel that does not fit is not shown at all, a panel that is shown has
    all its values (AC-29).
    """
    rendered = _render(width, height, disk_info=_disk_info(), log_info=_log_info())
    panel = "\n".join(_panel_lines(rendered, "Disk"))

    # The output never grows over the terminal (D1).
    assert len(rendered.splitlines()) <= height

    if not panel:
        # The panel is not there at all, no half panel is left over.
        assert "Disk" not in rendered
        return

    for label in ("Total", "Used", "Avail", "Use%", "Read", "Write"):
        assert label in panel, f"{label} is missing at {width}x{height}"
    # No value is cut off with an ellipsis (AC-29).
    assert "…" not in panel
    assert "1024.0 GB" in panel
    assert "2.0 KB/s" in panel
    assert "512 B/s" in panel


# --- the style of a missing value (D5) ----------------------------------------


def _missing_disk_info() -> DiskInfo:
    """A Disk panel without any value."""
    return DiskInfo(
        available=False,
        error="the disk could not be read",
        total=None,
        used=None,
        free=None,
        use_percent=None,
        read_bps=None,
        write_bps=None,
    )


def _cold_disk_info() -> DiskInfo:
    """A Disk panel of the first tick, the rates have no baseline yet."""
    return DiskInfo(
        available=True,
        error=None,
        total=1024**4,
        used=512 * 1024**3,
        free=512 * 1024**3,
        use_percent=50.0,
        read_bps=None,
        write_bps=None,
    )


def _styles_of(renderable, width: int = 140, height: int = 40) -> list[tuple[str, str]]:
    """The text and the style of every piece of a rendered snapshot."""
    console = Console(width=width, height=height, file=io.StringIO())
    styles: list[tuple[str, str]] = []
    for segment in console.render(renderable):
        text = segment.text.strip()
        if text:
            styles.append((text, segment.style))
    return styles


def _snapshot(disk_info: DiskInfo, width: int = 140, height: int = 40):
    """The snapshot of the layout, the same data as the render helper."""
    args = Namespace(clock="12h", show_seconds=True, font="terrace", theme="rainbow")
    cpu_info = CpuInfo(
        "Apple M4 Pro", 42.0, [10.0] * 12, 12.3, 24.0, (1.2, 1.5, 1.6), 14, 4.4, 45.0
    )
    gpu_info = GpuInfo(
        True,
        None,
        [
            GpuSummary(
                "Apple M4 Pro",
                33.0,
                4096.0,
                12288.0,
                45.0,
                5.2,
                21.0,
                30.0,
                "1.0",
                "Apple",
                14,
                "Unified",
            )
        ],
        [],
    )
    return layout.build_snapshot(
        args,
        cpu_info,
        gpu_info,
        False,
        width,
        height,
        _network_info(),
        disk_info,
        _log_info(),
    )


def test_the_missing_disk_values_are_dim(fixed_clock):
    """D5: a missing value is dim, it has no metric colour."""
    styles = _styles_of(_snapshot(_missing_disk_info()))
    missing = [style for text, style in styles if "N/A" in text]

    assert missing, "the Disk panel has no N/A"
    assert all(getattr(style, "dim", False) for style in missing), missing
    # The metric colours are gone (D5).
    assert all(getattr(style, "color", None) is None for style in missing), missing


def test_the_cold_start_rates_are_dim(fixed_clock):
    """D5: the rates of the first tick are dim as well."""
    styles = _styles_of(_snapshot(_cold_disk_info()))
    missing = [style for text, style in styles if "N/A" in text]

    assert len(missing) == 2, "the two rates of the first tick are missing"
    assert all(getattr(style, "dim", False) for style in missing), missing
    assert all(getattr(style, "color", None) is None for style in missing), missing


def test_the_disk_rows_of_a_missing_value_are_dim():
    """D5: the rows of the panel carry the dim style."""
    rows = layout._disk_rows(_missing_disk_info())

    assert [value for _label, value, _style in rows] == ["N/A"] * 6
    assert all(style == "dim" for _label, _value, style in rows)


# --- the comparison with v1.0 ------------------------------------------------


def _baseline_layout_module():
    """Load the layout module of the v1.0 tag."""
    try:
        source = subprocess.run(
            ["git", "show", f"{BASELINE_TAG}:src/gpu_clock/layout.py"],
            capture_output=True,
            text=True,
            check=True,
            cwd=REPO_ROOT,
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        return None
    module = types.ModuleType("baseline_layout")
    exec(compile(source, "baseline_layout.py", "exec"), module.__dict__)
    return module


@pytest.mark.parametrize(("width", "height"), [(140, 40), (120, 40), (100, 40), (90, 24)])
def test_the_layout_without_the_new_panels_is_the_v1_0_layout(fixed_clock, width, height):
    """--no-disk --no-log must render exactly like v1.0 (the tag a4e172b).

    The comparison is against the tag, not against HEAD: the tag keeps the
    layout of v1.0.
    """
    baseline = _baseline_layout_module()
    if baseline is None:
        pytest.skip(f"git or the tag {BASELINE_TAG} is not available")

    class _FixedDatetime:
        @staticmethod
        def now():
            return datetime(2026, 5, 14, 19, 20, 9)

    monkeypatch_target = baseline
    monkeypatch_target.datetime = _FixedDatetime

    current = _render(width, height)
    old = _render(width, height, module=baseline, v1_0=True)

    assert current == old, f"the layout changed at {width}x{height}"


def test_the_baseline_tag_points_to_the_v1_0_commit():
    """The tag is the comparison point of the layout.

    The tag only exists in the local repository, a checkout without it (a CI
    clone for instance) skips the test instead of failing it.
    """
    try:
        result = subprocess.run(
            ["git", "rev-parse", BASELINE_TAG],
            capture_output=True,
            text=True,
            check=False,
            cwd=REPO_ROOT,
        )
    except OSError:
        pytest.skip(f"git or the tag {BASELINE_TAG} is not available")
    if result.returncode != 0:
        pytest.skip(f"the tag {BASELINE_TAG} is not available")

    assert result.stdout.strip() == "a4e172b10083372fcab97e964b4ccb2b65095dd3"
