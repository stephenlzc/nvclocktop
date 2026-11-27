from __future__ import annotations

import argparse
from datetime import datetime

from rich import box
from rich.align import Align
from rich.console import Console, Group
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from gpu_clock.cpu import CpuInfo
from gpu_clock.disk import DiskInfo
from gpu_clock.figlet import render_time_cells
from gpu_clock.gpu import GpuInfo
from gpu_clock.net import NetworkInfo, format_bytes, format_rate
from gpu_clock.syslog import MAX_LOG_LINE_LENGTH, LEVEL_STYLES, LogInfo, truncate_log_line
from gpu_clock.theme import clock_text


PANEL_HEIGHT = 14
COMPACT_PANEL_HEIGHT = 9

#: A console that only measures how many lines the clock takes. The width of
#: the measurement is given to the call, the console itself is not used for
#: the output (D1).
_MEASURE_CONSOLE = Console(width=120)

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

#: The rows that are shown in every panel, whatever the height is (R4-4).
NETWORK_MANDATORY_ROWS = ("If", "IPv4", "Up", "Down")

#: The marker that shows that a row did not fit into the panel (R4-4).
NETWORK_MISSING_MARKER = "…"

#: The rows of the Disk panel (FR-3.5, FR-6.6).
DISK_ROWS = ("Total", "Used", "Avail", "Use%", "Read", "Write")

#: The priority of the Disk rows when the panel is too short (section 3.3).
DISK_ROW_PRIORITY = ("Use%", "Read", "Write", "Total", "Used", "Avail")

#: The smallest height of the Disk/Log row, two rows of content plus borders.
DISK_LOG_MIN_HEIGHT = 4

#: The smallest height of the Disk panel with one field per row, six rows of
#: content plus the borders.
DISK_PANEL_MIN_HEIGHT = 8

#: The smallest height of the Disk panel with two fields per row, three rows of
#: content plus the borders. A field is never left out (AC-29): a terminal that
#: is too short gets the fields next to each other, a terminal that is too
#: narrow for that does not get the panel at all (D1).
DISK_COMPACT_MIN_HEIGHT = 5

#: The gap between the two columns of the compact Disk panel.
DISK_COLUMN_GAP = 2

#: The width of the label column of the Disk panel.
DISK_LABEL_WIDTH = 6

#: The room that the Disk panel needs beside the label column: the padding of
#: the panel, the label column and the space for the value.
DISK_BAR_WIDTH = 19

#: The share of the width that the Disk panel gets, the Log panel takes the
#: rest (the messages are longer than the values).
DISK_WIDTH_SHARE = 3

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
    disk_info: DiskInfo | None = None,
    log_info: LogInfo | None = None,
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
    clock_render = clock_text(time_art, args.theme, cell_widths)
    header = Group(
        Align.center(clock_render, width=header_width),
        Align.center(Text(date_line, style="bold"), width=header_width),
        Align.center(Text("Q Quit | H Help", style="dim"), width=header_width),
    )

    if show_help:
        return Group(header, Text(""), _help_panel(compact))

    # The header, the date, the help line and the blank line below them.
    # The coloured clock is one line taller than the art itself (the theme
    # writes a newline behind every row), the budget has to count it (D1).
    header_height = _header_height(clock_render, header_width)

    if network_info is None:
        bottom = _bottom_panels(cpu_info, gpu_info, compact, terminal_width)
        row = _disk_log_row(
            disk_info,
            log_info,
            terminal_width,
            compact,
            _free_height(terminal_height, header_height + _panel_height(compact)),
        )
        if row is None:
            # Without the Disk and the Log panel the layout is the one of
            # v1.0, byte for byte.
            return Group(header, Text(""), bottom)
        return Group(header, Text(""), bottom, row)

    stacked = _network_is_stacked(
        compact, terminal_height, terminal_width, network_info, cpu_info is not None
    )
    if stacked:
        bottom = _bottom_panels(cpu_info, gpu_info, compact, terminal_width)
        network_height = _stacked_network_height(terminal_height, compact)
        row = _disk_log_row(
            disk_info,
            log_info,
            terminal_width,
            compact,
            _free_height(
                terminal_height,
                header_height + _panel_height(compact) + network_height,
            ),
        )
        parts = [
            header,
            Text(""),
            bottom,
            _network_panel(
                network_info,
                compact,
                height=network_height,
                width=terminal_width,
            ),
        ]
        if row is not None:
            parts.append(row)
        return Group(*parts)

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

    disk_log = _disk_log_row(
        disk_info,
        log_info,
        terminal_width,
        compact,
        _free_height(terminal_height, header_height + _panel_height(compact)),
    )
    if disk_log is None:
        return Group(header, Text(""), bottom)
    return Group(header, Text(""), bottom, disk_log)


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
    """The Network panel with the addresses, the rates and the counters.

    Nothing disappears silently (R4-4): a row that does not fit is left out
    as a whole and leaves a "..." marker behind, a secondary interface that
    does not fit is folded into the "+N more" row.
    """
    panel_height = height if height is not None else _panel_height(compact)
    budget = max(1, panel_height - 2)
    content_width = (width - 4) if width else 0

    order = COMPACT_ROW_ORDER if compact else NETWORK_ROWS
    rows = _network_rows(network_info, order)
    extras = _network_extra_rows(network_info)
    label_width = max((len(label) for label, _value, _style in rows + extras), default=0)
    value_width = _network_value_width(network_info, order)

    column = _value_column_width(content_width, label_width, 1)
    heights = {label: _value_height(value, column) for label, value, _style in rows}
    extra_heights = [_value_height(value, column) for _name, value, _style in extras]
    folded = any(height > 1 for height in heights.values()) or any(
        height > 1 for height in extra_heights
    )

    pairs = 1
    if not compact and not folded:
        # Every value is short, the rows may share a line.
        pairs = _network_pair_count(
            content_width, label_width + value_width, len(rows) + len(extras), budget
        )
        if -(-(len(rows) + len(extras)) // pairs) > budget:
            pairs = 1

    if pairs > 1:
        items = _network_items(rows, extras, order, budget * pairs)
    else:
        items = _fit_network_rows(
            rows,
            extras,
            order,
            heights,
            extra_heights,
            budget,
            network_info.extra_interfaces,
        )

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


def _value_column_width(content_width: int, label_width: int, pairs: int) -> int:
    """The width of a value column inside the panel."""
    if content_width <= 0:
        return 0
    if pairs <= 1:
        return max(1, content_width - label_width - 1)
    padding = 2 * pairs - 1
    return max(1, (content_width - pairs * label_width - padding) // pairs)


def _value_height(value: str, column: int) -> int:
    """The number of lines a value needs inside a column of that width.

    The value folds at the spaces, a word that is longer than the column is
    broken up. The number is the height of the rendered row (R4-4).
    """
    if column <= 0:
        return 1
    lines = 0
    current = 0
    for word in value.split(" "):
        if current == 0:
            current = len(word)
        elif current + 1 + len(word) <= column:
            current += 1 + len(word)
        else:
            lines += 1
            current = len(word)
        while current > column:
            lines += 1
            current -= column
    if current:
        lines += 1
    return max(1, lines)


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


def _network_rows(
    network_info: NetworkInfo,
    order: tuple[str, ...],
) -> list[tuple[str, str, str]]:
    """The rows of the requirements, the secondary interfaces are not part of them."""
    visible = tuple(
        label
        for label in order
        if label != "Pub6" or network_info.public_ipv6
    )
    return [_network_row(network_info, label) for label in visible]


def _network_extra_rows(network_info: NetworkInfo) -> list[tuple[str, str, str]]:
    """The secondary interfaces, they are folded into "+N more" when needed."""
    return [
        (interface.name, interface.ipv4 or interface.ipv6 or "N/A", "cyan")
        for interface in network_info.interfaces[1:]
    ]


def _network_items(
    rows: list[tuple[str, str, str]],
    extras: list[tuple[str, str, str]],
    order: tuple[str, ...],
    limit: int,
) -> list[tuple[str, str, str]]:
    """The rows that fit into the item limit, the short values of a wide panel."""
    by_label = dict(zip(order, rows))
    keep, used = [], 0
    for label in NETWORK_ROW_PRIORITY:
        if label not in by_label:
            continue
        group = ("Sent", "Recv") if label == "Sent" else (label,)
        if used + len(group) > limit:
            continue
        keep.extend(group)
        used += len(group)
    items = [by_label[label] for label in order if label in keep]
    free = limit - used
    shown = []
    for extra in extras:
        if free <= 0:
            break
        shown.append(extra)
        free -= 1
    hidden = len(extras) - len(shown)
    if hidden:
        items.append((f"+{hidden} more", "", "dim"))
    return items


def _fit_network_rows(
    rows: list[tuple[str, str, str]],
    extras: list[tuple[str, str, str]],
    order: tuple[str, ...],
    heights: dict[str, int],
    extra_heights: list[int],
    budget: int,
    hidden_count: int,
) -> list[tuple[str, str, str]]:
    """Pick the rows that fit into the panel without losing a field (R4-4).

    ``If``/``IPv4``/``Up``/``Down`` are always kept. A row that does not fit
    is left out as a whole and leaves a "..." marker behind, a secondary
    interface that does not fit is folded into the "+N more" row.
    """
    by_label = dict(zip(order, rows))

    def select(limit: int) -> tuple[list[str], list[str], int]:
        chosen: list[str] = []
        dropped: list[str] = []
        used = 0
        for label in NETWORK_ROW_PRIORITY:
            if label not in by_label:
                continue
            group = ("Sent", "Recv") if label == "Sent" else (label,)
            # The pair shares a label, the values are on their own lines.
            group_height = sum(heights[item] for item in group if item in heights)
            if label in NETWORK_MANDATORY_ROWS or used + group_height <= limit:
                chosen.extend(item for item in group if item in heights)
                used += group_height
            else:
                dropped.extend(item for item in group if item in by_label)
                # The marker of the dropped row needs a line of its own.
                limit -= 1
        return chosen, dropped, used

    chosen, dropped, used = select(budget)
    marker = 1 if dropped else 0
    free = budget - used - marker
    extras_height = sum(extra_heights)

    if extras_height + (1 if hidden_count else 0) <= free:
        # Every secondary interface fits, no "+N more" row is needed.
        selected = [(by_label[label], heights[label]) for label in order if label in chosen]
        selected.extend((extra, extra_heights[index]) for index, extra in enumerate(extras))
        if hidden_count:
            selected.append(((f"+{hidden_count} more", "", "dim"), 1))
        if dropped:
            selected.append(((NETWORK_MISSING_MARKER, "", "dim"), 1))
        return _clamp_network_items(selected, budget)

    # The "+N more" row is needed, the rows are fitted again with a reserve
    # for it and for the marker of a dropped row.
    chosen, dropped, used = select(budget - 2)
    marker = 1 if dropped else 0
    free = budget - used - marker - 1

    shown: list[tuple[str, str, str]] = []
    shown_heights: list[int] = []
    for index, extra in enumerate(extras):
        height = extra_heights[index]
        if height > free:
            break
        shown.append(extra)
        shown_heights.append(height)
        free -= height
    hidden = len(extras) - len(shown) + hidden_count

    selected = [(by_label[label], heights[label]) for label in order if label in chosen]
    selected.extend(zip(shown, shown_heights))
    if hidden:
        selected.append(((f"+{hidden} more", "", "dim"), 1))
    if dropped:
        selected.append(((NETWORK_MISSING_MARKER, "", "dim"), 1))
    return _clamp_network_items(selected, budget)


def _clamp_network_items(
    selected: list[tuple[tuple[str, str, str], int]],
    budget: int,
) -> list[tuple[str, str, str]]:
    """Make sure the panel content is never taller than the panel.

    The estimate of the row height must be right, the clamp is the safety net
    that keeps a field from being cut off by the border (R4-4).
    """
    total = sum(height for _item, height in selected)
    while total > budget and len(selected) > 1:
        item, height = selected.pop()
        total -= height
        if item[0] in (NETWORK_MISSING_MARKER,) or item[0].endswith(" more"):
            # The marker and the counter stay, they report the loss.
            selected.append((item, height))
            total += height
            break
    return [item for item, _height in selected]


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


def _header_height(clock_render: Text, width: int) -> int:
    """The height of the header: the clock, the date, the help line, the blank.

    The coloured clock is one line taller than the art itself (the theme
    writes a newline behind every row), the budget has to count the clock as
    it is rendered and not the art (D1). A terminal that is narrower than
    the art wraps the clock, then the clock takes even more lines (D1).
    """
    lines = clock_render.wrap(_MEASURE_CONSOLE, width, justify="center", overflow="fold")
    return len(lines) + 3


def _free_height(terminal_height: int | None, used: int) -> int:
    """The lines that are left for the Disk and the Log row."""
    if terminal_height is None:
        return _panel_height(False)
    return max(0, terminal_height - used)


def _disk_log_row(
    disk_info: DiskInfo | None,
    log_info: LogInfo | None,
    terminal_width: int | None,
    compact: bool,
    available: int,
) -> Table | None:
    """The row with the Disk and the Log panel (Q-13).

    The row sits below the CPU/Network/GPU row, the panels share the width
    one to two. A terminal that is too short leaves the row out instead of
    cutting a panel (section 3.3).
    """
    if disk_info is None and log_info is None:
        return None
    if available < DISK_LOG_MIN_HEIGHT:
        # There is no room for the row, the panels stay away.
        return None

    height = min(_panel_height(compact), available)
    panels: list[Panel] = []
    widths: list[int | None] = []

    entry = None
    if disk_info is not None:
        entry = _disk_panel_entry(disk_info, height, terminal_width)
    if entry is not None:
        disk_panel, disk_width = entry
        panels.append(disk_panel)
        widths.append(disk_width)

    if log_info is not None:
        if terminal_width is None:
            log_width = None
        elif widths:
            # The Log panel takes the rest of the width.
            log_width = terminal_width - (widths[0] or 0)
        else:
            # Without the Disk panel the Log panel has the whole width.
            log_width = terminal_width
        panels.append(_log_panel(log_info, height, log_width, compact))
        widths.append(log_width)

    if not panels:
        return None

    row = Table.grid(expand=True)
    if terminal_width is None:
        for index in range(len(panels)):
            row.add_column(ratio=1 if index == 0 else 2)
    else:
        total = sum(width for width in widths if width is not None)
        for index, width in enumerate(widths):
            if index == len(widths) - 1:
                # The last panel takes the rest of the width.
                row.add_column(width=terminal_width - (total - (width or 0)))
            else:
                row.add_column(width=width)
    row.add_row(*panels)
    return row


def _disk_panel_entry(
    disk_info: DiskInfo,
    height: int,
    terminal_width: int | None,
) -> tuple[Panel, int | None] | None:
    """The Disk panel and its width, ``None`` when the panel does not fit.

    A field of the panel is never left out (AC-29). A panel that is too short
    shows the fields in two columns, a panel that is too narrow for that is
    not shown at all (D1).
    """
    rows = _disk_rows(disk_info)
    if height >= DISK_PANEL_MIN_HEIGHT:
        width = _disk_panel_width(terminal_width)
        if _disk_single_column_fits(rows, width, disk_info.use_percent):
            return _disk_panel(disk_info, rows, height, width, columns=1), width
    if height >= DISK_COMPACT_MIN_HEIGHT:
        # Two columns of fields, the panel takes half of the width.
        width = _disk_panel_width(terminal_width, half=True)
        if _disk_columns_fit(rows, width):
            return _disk_panel(disk_info, rows, height, width, columns=2), width
    return None


def _disk_single_column_fits(
    rows: list[tuple[str, str, str]],
    width: int | None,
    use_percent: float | None = None,
) -> bool:
    """Whether one field per row fits into the panel without a cut value.

    A narrow panel would cut the values off with an ellipsis, then the panel
    gets the two columns of the compact layout or nothing at all (D1).
    """
    if width is None:
        return True
    value_width = max(len(value) for _label, value, _style in rows)
    needed = DISK_LABEL_WIDTH + value_width
    bar_width = width - DISK_BAR_WIDTH
    if use_percent is not None and bar_width >= 4:
        # The Use% row shows a bar with the value behind it.
        needed = max(needed, bar_width + 2 + len(f"{use_percent:.1f}%"))
    return _panel_content_width(width) >= needed


def _disk_columns_fit(rows: list[tuple[str, str, str]], width: int | None) -> bool:
    """Whether two fields per row fit into the panel without a cut value."""
    if width is None:
        return True
    label_width = max(len(label) for label, _value, _style in rows)
    value_width = max(len(value) for _label, value, _style in rows)
    needed = 2 * (label_width + 1) + 2 * value_width + DISK_COLUMN_GAP
    return _panel_content_width(width) >= needed


def _panel_content_width(width: int | None) -> int:
    """The width of the text inside a panel of that width."""
    if width is None:
        return 0
    # The two borders of the panel and its padding.
    return max(0, width - 4)


def _disk_panel_width(terminal_width: int | None, half: bool = False) -> int | None:
    """The width of the Disk panel of the Disk/Log row."""
    if terminal_width is None:
        return None
    if half:
        # The compact Disk panel takes half of the width, it needs the room
        # for two fields next to each other (D1).
        return terminal_width // 2
    return terminal_width // DISK_WIDTH_SHARE


def _disk_panel(
    disk_info: DiskInfo | None,
    rows: list[tuple[str, str, str]],
    height: int,
    width: int | None = None,
    compact: bool = False,
    columns: int = 1,
) -> Panel:
    """The capacity of the home volume and the disk throughput (FR-3, FR-6).

    With one field per row the panel needs six rows, with two fields per row
    it needs three. A field is never left out (AC-29).
    """
    if columns == 2:
        return _disk_panel_compact(rows, height)

    available = max(1, height - 2)
    selected = _select_disk_rows(rows, available)

    bar_width = 0
    if width:
        bar_width = width - DISK_BAR_WIDTH

    table = Table.grid(expand=True)
    table.add_column(width=6)
    table.add_column(ratio=1, no_wrap=True, overflow="ellipsis")
    for label, value, style in selected:
        if label == "Use%" and disk_info is not None and disk_info.use_percent is not None:
            if bar_width >= 4:
                table.add_row(
                    Text(label, style="bold dim"),
                    _status_bar(
                        disk_info.use_percent,
                        bar_width,
                        "yellow",
                        value_text=f"{disk_info.use_percent:.1f}%",
                    ),
                )
                continue
        table.add_row(Text(label, style="bold dim"), Text(value, style=style))
    return Panel(table, title="Disk", box=box.SQUARE, height=height)


def _disk_panel_compact(rows: list[tuple[str, str, str]], height: int) -> Panel:
    """The Disk panel with two fields per row (D1).

    The panel is used when the terminal is too short for one field per row.
    All the fields stay, they are next to each other instead.
    """
    label_width = max(len(label) for label, _value, _style in rows)
    value_width = max(len(value) for _label, value, _style in rows)

    table = Table.grid(expand=False, padding=0)
    table.add_column(width=label_width + 1, no_wrap=True)
    table.add_column(width=value_width, no_wrap=True)
    table.add_column(width=DISK_COLUMN_GAP, no_wrap=True)
    table.add_column(width=label_width + 1, no_wrap=True)
    table.add_column(width=value_width, no_wrap=True)

    for index in range(0, len(rows), 2):
        pair = rows[index : index + 2]
        cells: list[Text] = []
        for position, (label, value, style) in enumerate(pair):
            if position:
                # The gap between the two columns.
                cells.append(Text(" " * DISK_COLUMN_GAP))
            cells.append(Text(f"{label} ", style="bold dim"))
            cells.append(Text(value, style=style))
        while len(cells) < 5:
            cells.append(Text(""))
        table.add_row(*cells)
    return Panel(table, title="Disk", box=box.SQUARE, height=height)


def _disk_rows(disk_info: DiskInfo | None) -> list[tuple[str, str, str]]:
    """The rows of the Disk panel, the values are plain text (FR-3.5).

    A value that is missing is dim, the same as in the other panels (D5).
    """
    if disk_info is None:
        return []
    use_percent = (
        f"{disk_info.use_percent:.1f}%" if disk_info.use_percent is not None else "N/A"
    )
    rows = [
        ("Total", format_bytes(disk_info.total), "cyan"),
        ("Used", format_bytes(disk_info.used), "cyan"),
        ("Avail", format_bytes(disk_info.free), "cyan"),
        ("Use%", use_percent, "yellow"),
        ("Read", format_rate(disk_info.read_bps), "green"),
        ("Write", format_rate(disk_info.write_bps), "magenta"),
    ]
    return [
        (label, value, "dim" if value == "N/A" else style) for label, value, style in rows
    ]


def _select_disk_rows(
    rows: list[tuple[str, str, str]],
    available: int,
) -> list[tuple[str, str, str]]:
    """The rows that fit into the panel, the priority decides (section 3.3)."""
    by_label = {row[0]: row for row in rows}
    keep = [label for label in DISK_ROW_PRIORITY if label in by_label][:available]
    return [by_label[label] for label in DISK_ROWS if label in keep]


def _log_panel(
    log_info: LogInfo | None,
    height: int,
    width: int | None = None,
    compact: bool = False,
) -> Panel:
    """The latest lines of the run log (FR-4).

    A line that is too long is cut off, it never wraps and it never makes
    the panel taller (FR-4.4).
    """
    available = max(1, height - 2)
    lines = log_info.lines[-available:] if log_info is not None else ()
    limit = MAX_LOG_LINE_LENGTH
    if width:
        limit = min(limit, max(1, width - 4))

    table = Table.grid(expand=True)
    table.add_column(ratio=1, no_wrap=True, overflow="ellipsis")
    if not lines:
        table.add_row(Text("N/A", style="dim"))
    else:
        for line in lines:
            table.add_row(
                Text(
                    truncate_log_line(line.text, limit),
                    style=LEVEL_STYLES.get(line.level, "white"),
                )
            )
    return Panel(table, title="Log", box=box.SQUARE, height=height)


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
