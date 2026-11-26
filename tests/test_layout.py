from datetime import datetime
from argparse import Namespace
import io

import pytest
from rich.console import Console

from gpu_clock import layout
from gpu_clock.cpu import CpuInfo
from gpu_clock.gpu import GpuInfo, GpuSummary
from gpu_clock.layout import _format_time
from gpu_clock.net import InterfaceInfo, NetworkInfo, format_rate


def test_format_time_uses_12_hour_clock_with_leading_zero():
    now = datetime(2026, 5, 14, 7, 20, 9)
    assert _format_time(now, "12h", show_seconds=False) == "07:20 AM"


def test_format_time_can_show_seconds():
    now = datetime(2026, 5, 14, 19, 20, 9)
    assert _format_time(now, "12h", show_seconds=True) == "07:20:09 PM"
    assert _format_time(now, "24h", show_seconds=True) == "19:20:09"


@pytest.mark.parametrize("width", [80, 120])
@pytest.mark.parametrize("show_help", [False, True])
def test_snapshot_passes_glyph_boundaries_to_clock_coloring(monkeypatch, width, show_help):
    calls = []
    original = layout.clock_text

    def capture(art, theme, widths):
        calls.append(widths)
        return original(art, theme, widths)

    monkeypatch.setattr(layout, "clock_text", capture)
    args = Namespace(clock="12h", show_seconds=True, font="terrace", theme="rainbow")
    layout.build_snapshot(args, None, GpuInfo(False, None, [], []), show_help, width, 40)
    assert len(calls) == 1
    assert len(calls[0]) == len("10:44:34 AM")


@pytest.fixture
def fixed_clock(monkeypatch):
    """Freeze the snapshot clock so rendered art is deterministic."""

    class _FixedDatetime:
        @staticmethod
        def now():
            return datetime(2026, 5, 14, 19, 20, 9)

    monkeypatch.setattr(layout, "datetime", _FixedDatetime)
    return datetime(2026, 5, 14, 19, 20, 9)


# --- R2-4/R2-5: a stable layout and the core rows ---------------------------


def _network_info(download_bps: float = 5.6 * 1024 * 1024) -> NetworkInfo:
    """The Network panel data of a normal, connected machine."""
    return NetworkInfo(
        interfaces=(InterfaceInfo("en0", "192.168.31.51", "fe80::1c00:3dd6:7faa:4aef", True),),
        default_interface="en0",
        public_ipv4="203.0.113.7",
        upload_bps=1.2 * 1024 * 1024,
        download_bps=download_bps,
        bytes_sent=12 * 1024**3,
        bytes_recv=104 * 1024**3,
    )


def _render_network(network_info: NetworkInfo, width: int, height: int) -> str:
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
    console.print(
        layout.build_snapshot(args, cpu_info, gpu_info, False, width, height, network_info)
    )
    return console.file.getvalue()


def _normalized(rendered: str) -> str:
    """The rendered text without the padding, the values keep their place."""
    return "\n".join(" ".join(line.split()) for line in rendered.splitlines())


def _structure(rendered: str) -> list[tuple[int, list[int]]]:
    """The width of every line and the position of the panel borders."""
    return [
        (len(line), [index for index, char in enumerate(line) if char in "│┌┐└┘"])
        for line in rendered.splitlines()
    ]


@pytest.mark.parametrize(
    ("first", "second"),
    [
        (9.9 * 1024, 10.0 * 1024),
        (999.0 * 1024, 1000.0 * 1024),
        (9.9 * 1024**2, 10.0 * 1024**2),
    ],
)
def test_the_layout_does_not_move_with_the_rate_text(fixed_clock, first, second):
    """The panel must not jump between the three columns and the own row."""
    first_text = format_rate(first)
    second_text = format_rate(second)

    rendered_first = _render_network(_network_info(first), 112, 40)
    rendered_second = _render_network(_network_info(second), 112, 40)

    assert first_text != second_text
    assert _normalized(rendered_first.replace(first_text, "@")) == _normalized(
        rendered_second.replace(second_text, "@")
    )
    assert _structure(rendered_first) == _structure(rendered_second)


def test_the_reserved_rate_width_covers_every_rate():
    assert layout.NETWORK_RATE_VALUE_WIDTH >= len(format_rate(1023.9 * 1024**2))
    assert layout.NETWORK_RATE_VALUE_WIDTH >= len(format_rate(1023.9 * 1024))


@pytest.mark.parametrize(("width", "height"), [(140, 40), (100, 30), (100, 28), (90, 24)])
def test_the_core_rows_are_never_dropped(fixed_clock, width, height):
    """If, IPv4, Up and Down stay visible in every window."""
    rendered = _render_network(_network_info(), width, height)

    assert "Network" in rendered
    assert "192.168.31.51" in rendered
    assert "Up" in rendered
    assert "Down" in rendered
    assert "1.2 MB/s" in rendered


def test_the_regular_layout_keeps_three_columns_at_140x40(fixed_clock):
    rendered = _render_network(_network_info(), 140, 40)
    panel_lines = [line for line in rendered.splitlines() if "Network" in line]

    assert panel_lines, "the Network panel is missing"
    assert "CPU" in panel_lines[0]
    assert "GPU" in panel_lines[0]


def test_the_rows_keep_the_order_of_the_requirements(fixed_clock):
    rendered = _render_network(_network_info(), 160, 40)
    positions = [
        rendered.index(label)
        for label in ("If", "IPv4", "IPv6", "Public", "Up", "Down", "Sent", "Recv")
    ]

    assert positions == sorted(positions)


@pytest.mark.parametrize(("width", "height"), [(140, 40), (120, 40), (100, 30), (100, 28)])
def test_the_sent_and_recv_pair_is_never_split(fixed_clock, width, height):
    rendered = _render_network(_network_info(), width, height)

    assert ("Sent" in rendered) == ("Recv" in rendered)


# --- R3-5/R3-6: three columns from 100 columns on, no cut off values --------


LONG_IPV6 = "2001:4860:abcd:1234:5678:abcd:5678:1234"
SHORT_IPV6 = "fe80::1c00:3dd6:7faa:4aef"


def _network_info_with(
    ipv6: str = SHORT_IPV6,
    extra: tuple = (),
    download_bps: float = 5.6 * 1024 * 1024,
) -> NetworkInfo:
    """The Network panel data with a free IPv6 and extra interfaces."""
    return NetworkInfo(
        interfaces=(
            InterfaceInfo("en0", "192.168.31.51", ipv6, True),
        )
        + extra,
        default_interface="en0",
        public_ipv4="203.0.113.7",
        upload_bps=1.2 * 1024 * 1024,
        download_bps=download_bps,
        bytes_sent=12 * 1024**3,
        bytes_recv=104 * 1024**3,
    )


def _panel_text(rendered: str, title: str) -> str:
    """The text of a panel, the other panels of the same row removed."""
    body = rendered.splitlines()
    tops = [line for line in body if line.startswith("┌") and title in line]
    if not tops:
        return ""
    top = tops[0]
    title_index = top.index(title)
    start = top.rindex("┌", 0, title_index)
    end = top.index("┐", title_index)
    cells = []
    for line in body[body.index(top) + 1 :]:
        if line.startswith("└"):
            break
        cells.append(line[start + 1 : end])
    return "".join(cells).replace(" ", "")


@pytest.mark.parametrize(("width", "height"), [(100, 40), (120, 40), (140, 40)])
@pytest.mark.parametrize("ipv6", [SHORT_IPV6, LONG_IPV6])
def test_the_regular_layout_uses_three_columns(fixed_clock, width, height, ipv6):
    """From 100 columns on the CPU, Network and GPU panel share the row."""
    rendered = _render_network(_network_info_with(ipv6=ipv6), width, height)
    panel_lines = [line for line in rendered.splitlines() if "Network" in line]

    assert panel_lines, "the Network panel is missing"
    assert "CPU" in panel_lines[0]
    assert "GPU" in panel_lines[0]
    assert "…" not in rendered


@pytest.mark.parametrize(("width", "height"), [(100, 40), (120, 40), (140, 40)])
def test_the_layout_does_not_move_with_the_address_length(fixed_clock, width, height):
    """A short and a long address must not change the layout (R3-5)."""
    short = _render_network(_network_info_with(ipv6=SHORT_IPV6), width, height)
    long = _render_network(_network_info_with(ipv6=LONG_IPV6), width, height)

    def structure(rendered):
        return [
            (len(line), [index for index, char in enumerate(line) if char in "│┌┐└┘"])
            for line in rendered.splitlines()
        ]

    assert structure(short) == structure(long)


def test_a_narrow_terminal_uses_the_full_width_row(fixed_clock):
    """Below 100 columns the Network panel gets its own row."""
    rendered = _render_network(_network_info_with(), 90, 24)
    panel_lines = [line for line in rendered.splitlines() if "Network" in line]

    assert panel_lines, "the Network panel is missing"
    assert "CPU" not in panel_lines[0]
    assert "GPU" not in panel_lines[0]


def test_a_long_secondary_address_is_not_cut_off(fixed_clock):
    """The address of a second interface folds instead of being cut (R3-6)."""
    info = _network_info_with(
        extra=(InterfaceInfo("en7", None, LONG_IPV6),),
    )
    rendered = _render_network(info, 140, 40)

    assert "…" not in rendered
    assert LONG_IPV6 in _panel_text(rendered, "Network")


# --- R3-5: a long GPU device name is never cut off -------------------------


LONG_GPU_NAME = "NVIDIA GeForce RTX 4090 Laptop GPU"


def _render_with_gpu_name(
    network_info: NetworkInfo, width: int, height: int, gpu_name: str
) -> str:
    """The regular layout with a long GPU device name."""
    args = Namespace(clock="12h", show_seconds=True, font="terrace", theme="rainbow")
    cpu_info = CpuInfo(
        "Apple M4 Pro", 42.0, [10.0] * 12, 12.3, 24.0, (1.2, 1.5, 1.6), 14, 4.4, 45.0
    )
    gpu_info = GpuInfo(
        True,
        None,
        [
            GpuSummary(
                gpu_name,
                33.0,
                4096.0,
                12288.0,
                45.0,
                5.2,
                21.0,
                30.0,
                "580.65",
                "NVIDIA",
                128,
                "Memory",
            )
        ],
        [],
    )
    console = Console(width=width, height=height, file=io.StringIO())
    console.print(
        layout.build_snapshot(args, cpu_info, gpu_info, False, width, height, network_info)
    )
    return console.file.getvalue()


@pytest.mark.parametrize(("width", "height"), [(100, 40), (120, 40), (140, 40)])
def test_a_long_gpu_name_is_not_cut_off(fixed_clock, width, height):
    """The device name folds instead of being cut with an ellipsis (R3-5)."""
    rendered = _render_with_gpu_name(
        _network_info_with(ipv6=LONG_IPV6), width, height, LONG_GPU_NAME
    )

    assert "…" not in rendered
    assert LONG_GPU_NAME.replace(" ", "") in _panel_text(rendered, "GPU")
