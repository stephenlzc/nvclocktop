from __future__ import annotations

import argparse
from datetime import datetime

from rich import box
from rich.align import Align
from rich.console import Group
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from gpu_clock.cpu import CpuInfo
from gpu_clock.figlet import render_time_cells
from gpu_clock.gpu import GpuInfo
from gpu_clock.net import NetworkInfo, format_bytes, format_rate
from gpu_clock.theme import clock_text


PANEL_HEIGHT = 14
COMPACT_PANEL_HEIGHT = 9

#: Vertical space taken by the header and the CPU/GPU row, used to size the
#: stacked Network panel in compact mode.
COMPACT_STACKED_ROW_HEIGHT = 18

#: Rows of the Network panel in display order (FR-1, FR-2).
NETWORK_ROWS = ("If", "IPv4", "IPv6", "Public", "Up", "Down", "Sent", "Recv", "Pub6")

#: Row order used when the panel has to fold rows, most important first.
COMPACT_ROW_ORDER = ("If", "IPv4", "Up", "Down", "Public", "Sent", "Recv", "IPv6", "Pub6")

#: Priority of the rows when the panel is too short for all of them (R2-5).
#: ``If``/``IPv4``/``Up``/``Down`` are never dropped, then the public address,
#: then the counters (the pair ``Sent``/``Recv`` is kept together), the IPv6
#: addresses come last.
NETWORK_ROW_PRIORITY = ("If", "IPv4", "Up", "Down", "Public", "Sent", "IPv6", "Pub6")

#: Reserved width of the rate rows. The layout must not depend on the value of
#: the current rate, ``9.9 KB/s`` must not move the panel (R2-4).
NETWORK_RATE_VALUE_WIDTH = 12

#: Reserved width of the counter rows, the same reason as the rate rows.
NETWORK_COUNTER_VALUE_WIDTH = 11

#: Minimum terminal width of the regular layout with three columns (R3-5).
NETWORK_MIN_WIDTH = 100

#: Minimum width of the Network panel inside the three column row (R3-5).
#: The values fold inside the panel, the width does not depend on the length
#: of the addresses, so the panels never move when an address changes.
NETWORK_COLUMN_MIN_WIDTH = 28

#: Minimum width of the CPU panel inside the three column row (R3-5).
CPU_COLUMN_MIN_WIDTH = 30

#: Minimum width of the GPU panel inside the three column row (R3-5).
GPU_COLUMN_MIN_WIDTH = 40

#: Below this width the GPU panel gives the device name its own row.
GPU_TITLE_MIN_WIDTH = 58


def build_snapshot(
    args: argparse.Namespace,
    cpu_info: CpuInfo | None,
    gpu_info: GpuInfo,
    show_help: bool = False,
    terminal_width: int | None = None,
    terminal_height: int | None = None,
    network_info: NetworkInfo | None = None,
) -> Group:
    if isinstance(show_help, NetworkInfo):
        # Tolerate the network info being passed in the show_help position.
        network_info = show_help
        show_help = False

    compact = _compact_layout(terminal_width, terminal_height)
    now = datetime.now()
    time_value = _format_time(now, args.clock, args.show_seconds)
    date_line = now.strftime("%B %-d, %Y | %A")

    time_art, cell_widths = render_time_cells(time_value, font=_time_font(args.font, compact))
    header_width = terminal_width or 120
    header = Group(
        Align.center(clock_text(time_art, args.theme, cell_widths), width=header_width),
        Align.center(Text(date_line, style="bold"), width=header_width),
        Align.center(Text("Q Quit | H Help", style="dim"), width=header_width),
    )

    if show_help:
        return Group(header, Text(""), _help_panel(compact))

    if network_info is None:
        return Group(
            header,
            Text(""),
            _bottom_panels(cpu_info, gpu_info, compact, terminal_width),
        )

    stacked = _network_is_stacked(
        compact, terminal_height, terminal_width, network_info, cpu_info is not None
    )
    if stacked:
        bottom = _bottom_panels(cpu_info, gpu_info, compact, terminal_width)
        return Group(
            header,
            Text(""),
            bottom,
            _network_panel(
                network_info,
                compact,
                height=_stacked_network_height(terminal_height, compact),
                width=terminal_width,
            ),
        )

    widths = _network_column_widths(terminal_width, compact, cpu_info is not None, network_info)
    bottom = Table.grid(expand=True)
    if widths is None:
        if cpu_info is not None:
            bottom.add_column(ratio=1)
        bottom.add_column(ratio=1)
        bottom.add_column(ratio=2)
    else:
        for width in widths:
            bottom.add_column(width=width)

    row = []
    if cpu_info is not None:
        row.append(_cpu_panel(cpu_info, compact, width=widths[0] if widths else None))
    row.append(
        _network_panel(
            network_info,
            compact,
            width=widths[len(widths) - 2] if widths else None,
        )
    )
    row.append(
        _gpu_panel(
            gpu_info,
            compact,
            terminal_width,
            bar_width=_gpu_bar_width_for(widths),
            width=widths[-1] if widths else None,
        )
    )
    bottom.add_row(*row)

    return Group(header, Text(""), bottom)


def _bottom_panels(
    cpu_info: CpuInfo | None,
    gpu_info: GpuInfo,
    compact: bool,
    terminal_width: int | None,
) -> Table:
    """The unchanged CPU/GPU row, kept identical to the panel baseline."""
    bottom = Table.grid(expand=True)
    if cpu_info is not None:
        bottom.add_column(ratio=1)
    bottom.add_column(ratio=2)

    row = []
    if cpu_info is not None:
        row.append(_cpu_panel(cpu_info, compact))
    row.append(_gpu_panel(gpu_info, compact, terminal_width))
    bottom.add_row(*row)
    return bottom


def _network_column_widths(
    terminal_width: int | None,
    compact: bool,
    has_cpu: bool,
    network_info: NetworkInfo,
) -> list[int] | None:
    """Column widths of the bottom row when the Network panel joins the CPU/GPU row.

    The panels keep a minimum width so their values stay readable, the rest of
    the terminal is shared out with the 1 : 1 : 2 ratio of the requirements.
    The minimums are fixed values, they do not depend on the current addresses
    (R3-5).
    """
    if terminal_width is None:
        return None

    minimums: list[int] = []
    ratios: list[int] = []
    if has_cpu:
        minimums.append(29 if compact else CPU_COLUMN_MIN_WIDTH)
        ratios.append(1)
    minimums.append(NETWORK_COLUMN_MIN_WIDTH)
    ratios.append(1)
    minimums.append(GPU_COLUMN_MIN_WIDTH)
    ratios.append(2)

    total_minimum = sum(minimums)
    if terminal_width >= total_minimum:
        extra = terminal_width - total_minimum
        total_ratio = sum(ratios)
        widths = [
            minimum + extra * ratio / total_ratio
            for minimum, ratio in zip(minimums, ratios)
        ]
    else:
        widths = [terminal_width * minimum / total_minimum for minimum in minimums]

    rounded = [max(8, int(width)) for width in widths]
    rounded[-1] = max(8, rounded[-1] + (terminal_width - sum(rounded)))
    return rounded


def _network_value_width(network_info: NetworkInfo, order: tuple[str, ...]) -> int:
    """The width of the widest value of the panel.

    The rate and the counter rows use a reserved width, the layout decision
    must never depend on the value of the current tick (R2-4).
    """
    widths: list[int] = []
    for label in order:
        if label == "Pub6" and not network_info.public_ipv6:
            continue
        if label in ("Up", "Down"):
            widths.append(NETWORK_RATE_VALUE_WIDTH)
        elif label in ("Sent", "Recv"):
            widths.append(NETWORK_COUNTER_VALUE_WIDTH)
        else:
            _label, value, _style = _network_row(network_info, label)
            widths.append(len(value))
    return max(widths, default=0)


def _gpu_bar_width_for(widths: list[int] | None) -> int | None:
    """Bar width that still fits into the (possibly narrower) GPU panel."""
    if widths is None:
        return None
    return max(8, widths[-1] - 34)


def _compact_layout(width: int | None, height: int | None) -> bool:
    return (width is not None and width < 100) or (height is not None and height < 28)


def _time_font(font: str, compact: bool) -> str:
    if compact and font == "terrace":
        return "standard"
    return font


def _panel_height(compact: bool) -> int:
    return COMPACT_PANEL_HEIGHT if compact else PANEL_HEIGHT


def _help_panel(compact: bool) -> Panel:
    table = Table.grid(padding=(0, 2))
    table.add_column(style="bold cyan", no_wrap=True)
    table.add_column()
    table.add_row("Q", "Quit nvclocktop and restore the terminal.")
    table.add_row("H", "Show or hide this help screen.")
    table.add_row("Ctrl+C", "Quit immediately.")
    return Panel(
        Align.center(table, vertical="middle"),
        title="Help",
        box=box.SQUARE,
        height=_panel_height(compact),
    )


def _format_time(now: datetime, clock: str, show_seconds: bool) -> str:
    if clock == "24h":
        return now.strftime("%H:%M:%S" if show_seconds else "%H:%M")
    return now.strftime("%I:%M:%S %p" if show_seconds else "%I:%M %p")


def _cpu_panel(cpu: CpuInfo, compact: bool = False, width: int | None = None) -> Panel:
    table = Table.grid(expand=True)
    table.add_column(width=7)
    table.add_column(ratio=2)
    bar_width = 8 if compact else _cpu_bar_width(width)
    table.add_row(Text("CPU", style="bold dim"), Text(_short_cpu_model(cpu.model), style="bold"))
    table.add_row(Text("Use", style="bold dim"), _status_bar(cpu.usage_percent, bar_width, "green", value_suffix="%"))
    if compact:
        table.add_row(
            Text("RAM", style="bold dim"),
            Text(f"{cpu.memory_used_gib:.1f}/{cpu.memory_total_gib:.1f} GiB", style="bold cyan"),
        )
    else:
        table.add_row(
            Text("RAM", style="bold dim"),
            _status_bar(
                _memory_percent(cpu.memory_used_gib, cpu.memory_total_gib),
                bar_width,
                "cyan",
                value_text=f"{cpu.memory_used_gib:.1f}/{cpu.memory_total_gib:.1f} GiB",
            ),
        )
    if cpu.load_average:
        table.add_row(Text("Load", style="bold dim"), Text(_load_text(cpu, compact), style="white"))
    if not compact:
        table.add_row(Text("Freq", style="bold dim"), Text(_frequency_text(cpu), style="white"))
        table.add_row(Text("Temp", style="bold dim"), Text(_temperature_text(cpu), style="yellow"))
    table.add_row(Text("Threads", style="bold dim"), _thread_grid(cpu.per_cpu_percent))
    return Panel(table, title="CPU", box=box.SQUARE, height=_panel_height(compact))


def _cpu_bar_width(width: int | None) -> int:
    """The bar width of the CPU panel, the values keep their room (R3-5).

    A narrow panel gives the room to the values instead of the bar, so the
    ``Use`` and ``RAM`` numbers are never cut off. The panel without the
    Network column keeps its full bar.
    """
    if width is None:
        return 18
    # the panel borders (2), the label column (7), the padding of the grid (2),
    # the widest bar value ("  12.3/24.0 GiB")
    return max(4, min(18, width - 2 - 7 - 2 - 16))


def _network_is_stacked(
    compact: bool,
    terminal_height: int | None,
    terminal_width: int | None,
    network_info: NetworkInfo,
    has_cpu: bool,
) -> bool:
    """Whether the Network panel gets its own full width row.

    The regular layout uses the three columns of the requirements as soon as
    the terminal is wide enough. The decision only looks at the terminal size,
    the length of the addresses must never move the panels (R3-5).
    """
    if terminal_width is not None and terminal_width < NETWORK_MIN_WIDTH:
        # Too narrow for three columns, the panel gets its own row.
        return True
    if compact:
        return terminal_height is None or terminal_height >= 24
    return False


def _stacked_network_height(terminal_height: int | None, compact: bool = False) -> int:
    """Height of the stacked Network panel, it must fit below the CPU/GPU row."""
    if terminal_height is None:
        return COMPACT_PANEL_HEIGHT if compact else PANEL_HEIGHT
    used = COMPACT_STACKED_ROW_HEIGHT if compact else COMPACT_STACKED_ROW_HEIGHT + 6
    minimum = 6 if compact else 4
    return max(minimum, min(_panel_height(compact), terminal_height - used))


def _network_panel(
    network_info: NetworkInfo,
    compact: bool = False,
    height: int | None = None,
    width: int | None = None,
) -> Panel:
    panel_height = height if height is not None else _panel_height(compact)
    available_rows = max(1, panel_height - 2)
    content_width = (width - 2) if width else 0

    order = COMPACT_ROW_ORDER if compact else NETWORK_ROWS
    rows = _network_items(network_info, order)
    label_width = max((len(label) for label, _value, _style in rows), default=0)
    value_width = _network_value_width(network_info, order)
    if compact:
        # The compact panel keeps one field per row and folds the other rows.
        pairs = 1
    else:
        pairs = _network_pair_count(
            content_width, label_width + value_width, len(rows), available_rows
        )

    items = _network_items(network_info, order, limit=available_rows * pairs)
    table = Table.grid(expand=True, padding=(0, 1))
    for _ in range(pairs):
        table.add_column(no_wrap=True)
        # The values fold inside the panel, a long address is never cut off
        # with an ellipsis (R3-5, R3-6).
        table.add_column(ratio=1, no_wrap=False, overflow="fold")
    for index in range(0, len(items), pairs):
        chunk = items[index : index + pairs]
        cells: list[Text] = []
        for label, value, style in chunk:
            cells.append(Text(label, style="bold dim"))
            cells.append(Text(value, style=style))
        cells.extend(Text("") for _ in range(pairs * 2 - len(cells)))
        table.add_row(*cells)
    return Panel(table, title="Network", box=box.SQUARE, height=panel_height)


def _network_pair_count(
    content_width: int,
    pair_width: int,
    item_count: int,
    available_rows: int,
) -> int:
    """How many label/value pairs share one row of the panel.

    A pair is only used when the width allows it without truncating a value
    and when the rows would otherwise not fit into the available height.
    """
    max_by_width = 1
    if pair_width > 0 and content_width > 0:
        max_by_width = max(1, min(3, content_width // pair_width))
    pairs = 1
    while pairs < max_by_width and available_rows > 0:
        if -(-item_count // pairs) <= available_rows:
            break
        pairs += 1
    return pairs


def _network_items(
    network_info: NetworkInfo,
    order: tuple[str, ...],
    limit: int | None = None,
) -> list[tuple[str, str, str]]:
    """The panel rows in display order, optionally folded to a row budget."""
    visible = tuple(
        label
        for label in order
        if label != "Pub6" or network_info.public_ipv6
    )
    rows = [_network_row(network_info, label) for label in visible]
    extras = [
        (interface.name, interface.ipv4 or interface.ipv6 or "N/A", "cyan")
        for interface in network_info.interfaces[1:]
    ]
    if network_info.extra_interfaces:
        extras.append((f"+{network_info.extra_interfaces} more", "", "dim"))

    if limit is None:
        return rows + extras
    if len(rows) > limit:
        return _select_network_rows(rows, visible, limit)
    return rows + extras[: max(0, limit - len(rows))]


def _select_network_rows(
    rows: list[tuple[str, str, str]],
    order: tuple[str, ...],
    limit: int,
) -> list[tuple[str, str, str]]:
    """Keep the rows that fit into the limit, the most important ones first.

    The rows are picked by priority (``If``/``IPv4``/``Up``/``Down`` are never
    dropped) but they are rendered in the display order of the requirements.
    The ``Sent``/``Recv`` pair is never split (R2-5).
    """
    by_label = dict(zip(order, rows))
    keep: list[str] = []
    used = 0
    for label in NETWORK_ROW_PRIORITY:
        if label not in by_label:
            continue
        group = ("Sent", "Recv") if label == "Sent" else (label,)
        if used + len(group) > limit:
            continue
        keep.extend(group)
        used += len(group)
    return [by_label[label] for label in order if label in keep]

def _network_row(network_info: NetworkInfo, label: str) -> tuple[str, str, str]:
    primary = network_info.primary
    if label == "If":
        value = primary.name if primary else "N/A"
        style = "cyan"
    elif label == "IPv4":
        value = primary.ipv4 if primary and primary.ipv4 else "N/A"
        style = "cyan"
    elif label == "IPv6":
        value = primary.ipv6 if primary and primary.ipv6 else "N/A"
        style = "cyan"
    elif label == "Public":
        value = network_info.public_ipv4 or "N/A"
        style = "cyan"
    elif label == "Pub6":
        value = network_info.public_ipv6 or "N/A"
        style = "cyan"
    elif label == "Up":
        value = format_rate(network_info.upload_bps)
        style = "magenta"
    elif label == "Down":
        value = format_rate(network_info.download_bps)
        style = "green"
    elif label == "Sent":
        value = format_bytes(network_info.bytes_sent)
        style = "white"
    elif label == "Recv":
        value = format_bytes(network_info.bytes_recv)
        style = "white"
    else:
        value = "N/A"
        style = "dim"
    if value == "N/A":
        style = "dim"
    return label, value, style


def _gpu_panel(
    gpu_info: GpuInfo,
    compact: bool = False,
    terminal_width: int | None = None,
    bar_width: int | None = None,
    width: int | None = None,
) -> Panel:
    if not gpu_info.available:
        return Panel(
            gpu_info.error or "NVIDIA GPU not detected.",
            title="GPU",
            box=box.SQUARE,
            height=_panel_height(compact),
        )

    # A narrow panel gives the device name its own row, the name is then never
    # cut off with an ellipsis (R3-5).
    narrow = width is not None and width < GPU_TITLE_MIN_WIDTH
    value_width = 18 if narrow else 22

    summary = Table.grid(expand=True)
    summary.add_column(width=10)
    summary.add_column(ratio=1)
    summary.add_column(width=value_width)
    squeeze = bar_width is not None and not narrow
    if bar_width is None:
        bar_width = _gpu_bar_width(terminal_width, compact)

    # The room the device title has next to the label and the values. A title
    # that does not fit gets its own row, a long device name is never cut off
    # with an ellipsis (R3-5).
    inline_room = None if width is None else width - 4 - 10 - value_width

    device = Table.grid(expand=True)
    device.add_column(width=10)
    device.add_column(ratio=1)
    has_device_row = False

    for index, gpu in enumerate(gpu_info.gpus):
        own_row = narrow or (
            inline_room is not None and len(f"GPU {index}  {gpu.name}") > inline_room
        )
        title = _gpu_title(index, gpu.name, squeeze=squeeze and not own_row)
        if own_row:
            device.add_row(Text("Device", style="bold dim"), title)
            has_device_row = True
        else:
            summary.add_row(
                Text("Device", style="bold dim"),
                title,
                Text(""),
            )
        if gpu.core_count:
            summary.add_row(
                Text("Cores", style="bold dim"),
                Text(f"{gpu.core_count} GPU cores", style="bold white"),
                Text(""),
            )
        summary.add_row(
            Text("GPU", style="bold dim"),
            _metric_bar(gpu.utilization_percent, bar_width, "green"),
            _metric_value(gpu.utilization_percent, "green", suffix="%"),
        )
        summary.add_row(
            Text(_fit_label(gpu.memory_label), style="bold dim"),
            _metric_bar(
                _memory_percent(gpu.memory_used_mib, gpu.memory_total_mib),
                bar_width,
                "cyan",
            ),
            _metric_value_text(_memory(gpu.memory_used_mib, gpu.memory_total_mib, compact), "cyan"),
        )
        if not compact or gpu.temperature_c is not None:
            summary.add_row(
                Text("Temp", style="bold dim"),
                _metric_bar(_temperature_percent(gpu.temperature_c), bar_width, "yellow"),
                _metric_value_text(_fmt(gpu.temperature_c, " C"), "yellow"),
            )
        if not compact or gpu.power_draw_w is not None:
            summary.add_row(
                Text("Power", style="bold dim"),
                _metric_bar(_memory_percent(gpu.power_draw_w, gpu.power_limit_w), bar_width, "magenta"),
                _metric_value_text(_power(gpu.power_draw_w, gpu.power_limit_w), "magenta"),
            )
        if not compact or gpu.fan_percent is not None:
            summary.add_row(
                Text("Fan", style="bold dim"),
                _metric_bar(gpu.fan_percent, bar_width, "blue"),
                _metric_value(gpu.fan_percent, "blue", suffix="%"),
            )
        summary.add_row(
            Text(_gpu_driver_label(gpu.backend), style="bold dim"),
            Text(gpu.driver_version or "N/A", style="dim"),
            Text(""),
        )

    if has_device_row:
        return Panel(
            Group(device, summary),
            title="GPU",
            box=box.SQUARE,
            height=_panel_height(compact),
        )
    return Panel(summary, title="GPU", box=box.SQUARE, height=_panel_height(compact))


def _gpu_title(index: int, name: str, squeeze: bool = False) -> Text:
    text = Text(no_wrap=squeeze, overflow="ellipsis" if squeeze else "fold")
    text.append(f"GPU {index}", style="bold cyan")
    text.append(f"  {name}", style="bold")
    return text


def _fit_label(label: str) -> str:
    if label == "Unified Memory":
        return "Unified"
    return label


def _gpu_driver_label(backend: str) -> str:
    if backend == "Apple":
        return "Metal"
    return "Driver"


def _gpu_bar_width(terminal_width: int | None, compact: bool) -> int:
    if compact:
        return 18
    if terminal_width is None:
        return 36
    return max(24, min(96, int(terminal_width * 0.35)))


def _metric_bar(percent: float | None, width: int, style: str) -> Text:
    text = Text(no_wrap=True, overflow="crop")
    if percent is None:
        text.append(" " * width, style="on #3a3a3a")
        return text

    clamped = max(0, min(percent, 100))
    filled = round(clamped / 100 * width)
    text.append(" " * filled, style=f"on {style}")
    text.append(" " * (width - filled), style="on #3a3a3a")
    return text


def _metric_value(value: float | None, style: str, suffix: str = "") -> Text:
    if value is None:
        return Text("N/A", style="dim", no_wrap=True)
    return Text(f"{max(0, min(value, 100)):.0f}{suffix}", style=f"bold {style}", no_wrap=True)


def _metric_value_text(value: str, style: str) -> Text:
    if value == "N/A":
        return Text(value, style="dim", no_wrap=True)
    return Text(value, style=f"bold {style}", no_wrap=True)


def _status_bar(
    percent: float | None,
    width: int,
    style: str,
    value_text: str | None = None,
    value_suffix: str = "",
) -> Text:
    text = Text(no_wrap=True, overflow="ellipsis")
    if percent is None:
        text.append(" " * width, style="on #3a3a3a")
        text.append("  N/A", style="dim")
        return text

    clamped = max(0, min(percent, 100))
    filled = round(clamped / 100 * width)
    text.append(" " * filled, style=f"on {style}")
    text.append(" " * (width - filled), style="on #3a3a3a")
    label = value_text if value_text is not None else f"{clamped:.0f}{value_suffix}"
    text.append(f"  {label}", style=f"bold {style}")
    return text


def _thread_grid(values: list[float]) -> Text:
    text = Text()
    for index, value in enumerate(values):
        if index and index % 10 == 0:
            text.append("\n")
        text.append("■", style=_usage_style(value))
        if index % 10 != 9:
            text.append(" ")
    if not values:
        text.append("N/A", style="dim")
    return text


def _short_cpu_model(model: str) -> str:
    return (
        model.replace("12th Gen Intel(R) Core(TM)", "Intel")
        .replace("Intel(R) Core(TM)", "Intel")
        .replace("AMD Ryzen", "Ryzen")
    )


def _usage_style(value: float) -> str:
    if value >= 85:
        return "bold red"
    if value >= 60:
        return "bold yellow"
    if value >= 30:
        return "bold green"
    return "dim"


def _load_text(cpu: CpuInfo, compact: bool = False) -> str:
    if compact:
        return " ".join(f"{value:.1f}" for value in cpu.load_average or ())
    return " / ".join(f"{value:.2f}" for value in cpu.load_average or ())


def _frequency_text(cpu: CpuInfo) -> str:
    frequency = f"{cpu.frequency_ghz:.2f} GHz" if cpu.frequency_ghz else "N/A"
    return f"{cpu.thread_count} threads   {frequency}"


def _temperature_text(cpu: CpuInfo) -> str:
    return f"{cpu.temperature_c:.0f} C" if cpu.temperature_c else "N/A"


def _fmt(value: float | None, suffix: str) -> str:
    if value is None:
        return "N/A"
    return f"{value:.0f}{suffix}"


def _memory(used: float | None, total: float | None, compact: bool = False) -> str:
    if used is None or total is None:
        return "N/A"
    if compact:
        return f"{used / 1024:.1f}/{total / 1024:.1f} GiB"
    return f"{used:.0f} / {total:.0f} MiB"


def _memory_percent(used: float | None, total: float | None) -> float | None:
    if used is None or total in (None, 0):
        return None
    return used / total * 100


def _temperature_percent(value: float | None) -> float | None:
    if value is None:
        return None
    return value / 90 * 100


def _power(draw: float | None, limit: float | None) -> str:
    if draw is None:
        return "N/A"
    if limit is None:
        return f"{draw:.1f} W"
    return f"{draw:.1f} / {limit:.0f} W"
