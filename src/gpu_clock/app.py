from __future__ import annotations

import argparse
from contextlib import contextmanager, nullcontext
from dataclasses import replace
import select
import sys
import termios
from threading import Event, Lock, Thread
import time
import tty
from typing import TextIO

from rich.align import Align
from rich.console import Console
from rich.live import Live

from gpu_clock.cpu import collect_cpu_info
from gpu_clock.disk import DiskInfo, collect_disk_info
from gpu_clock.gpu import collect_gpu_info
from gpu_clock.layout import build_snapshot
from gpu_clock.net import NetworkInfo, collect_network_info, wait_for_public_ip
from gpu_clock.network_chart import SAMPLE_INTERVAL, NetworkChart, NetworkHistory, RateSample
from gpu_clock.syslog import LogInfo, collect_log_lines, wait_for_log_lines


QUIT_KEY = "quit"
HELP_KEY = "help"

#: Upper bound for the public IP lookup in one shot mode.
ONCE_PUBLIC_IP_WAIT = 1.5

#: Upper bound for the log lookup in one shot mode, the command itself has a
#: timeout of two seconds (NFR-9).
ONCE_LOG_WAIT = 2.5


def run_app(args: argparse.Namespace) -> int:
    console = Console()
    if args.once:
        network_info = _collect_network(args)
        if network_info is not None:
            public_ipv4 = wait_for_public_ip(ONCE_PUBLIC_IP_WAIT)
            if public_ipv4 and network_info.public_ipv4 is None:
                network_info = replace(network_info, public_ipv4=public_ipv4)
        log_info = _collect_log(args)
        if log_info is not None:
            # The log command runs in the background, the one shot mode waits
            # for it so that the panel shows the messages (FR-4.7).
            waited = wait_for_log_lines(ONCE_LOG_WAIT)
            if waited.lines:
                log_info = waited
        console.print(
            _build_current_snapshot(
                args,
                console=console,
                network_info=network_info,
                log_info=log_info,
            )
        )
        return 0

    refresh = _refresh_interval(args.refresh)
    show_help = False
    try:
        with _terminal_cbreak(sys.stdin), _sample_network(args) as network:
            with Live(
                _build_live_snapshot(args, console, show_help=show_help, network=network),
                console=console,
                auto_refresh=False,
                screen=True,
                transient=False,
            ) as live:
                tick_started = time.monotonic()
                while True:
                    action = _wait_for_next_tick_or_key(sys.stdin, tick_started, refresh)
                    if action == QUIT_KEY:
                        return 0
                    if action == HELP_KEY:
                        show_help = not show_help
                    tick_started = time.monotonic()
                    live.update(
                        _build_live_snapshot(args, console, show_help=show_help, network=network),
                        refresh=True,
                    )
    except KeyboardInterrupt:
        return 0


def _collect_network(args: argparse.Namespace) -> NetworkInfo | None:
    """Collect the network panel data unless the panel is disabled."""
    if getattr(args, "no_network", False):
        return None
    return collect_network_info()


class _NetworkSampler:
    """Sample even when the screen is refreshing slowly or displaying help."""

    def __init__(self) -> None:
        self._stop = Event()
        self._lock = Lock()
        self._history = NetworkHistory()
        first_at = self._sample()
        self._worker = Thread(
            target=self._run, args=(first_at,), name="nvclocktop-network-sampler", daemon=True
        )
        self._worker.start()

    def _sample(self) -> float:
        timestamp = time.monotonic()
        info = collect_network_info()
        with self._lock:
            self._history.append(RateSample(timestamp, info.upload_bps, info.download_bps))
            self._latest = info
        return timestamp

    def _run(self, last_at: float) -> None:
        while not self._stop.wait(max(0.0, last_at + SAMPLE_INTERVAL - time.monotonic())):
            last_at = self._sample()

    def snapshot(self) -> tuple[NetworkInfo, NetworkChart]:
        with self._lock:
            return self._latest, self._history.snapshot(time.monotonic())

    def close(self) -> None:
        self._stop.set()
        self._worker.join()


@contextmanager
def _sample_network(args: argparse.Namespace):
    if getattr(args, "no_network", False):
        yield None
        return
    sampler = _NetworkSampler()
    try:
        yield sampler
    finally:
        sampler.close()


def _collect_disk(args: argparse.Namespace) -> DiskInfo | None:
    """Collect the disk panel data unless the panel is disabled (Q-11)."""
    if getattr(args, "no_disk", False):
        return None
    return collect_disk_info()


def _collect_log(args: argparse.Namespace) -> LogInfo | None:
    """Collect the log panel data unless the panel is disabled.

    The log lines come from the cache, the command runs in the background
    (FR-4.5).
    """
    if getattr(args, "no_log", False):
        return None
    return collect_log_lines()


def _build_current_snapshot(
    args: argparse.Namespace,
    console: Console | None = None,
    show_help: bool = False,
    network_info: NetworkInfo | None = None,
    log_info: LogInfo | None = None,
    network_chart: NetworkChart | None = None,
):
    cpu_info = None if args.no_cpu else collect_cpu_info()
    gpu_info = collect_gpu_info(include_processes=False)
    if network_info is None:
        network_info = _collect_network(args)
    disk_info = _collect_disk(args)
    if log_info is None:
        log_info = _collect_log(args)
    terminal_width = console.size.width if console else None
    terminal_height = console.size.height if console else None
    return build_snapshot(
        args=args,
        cpu_info=cpu_info,
        gpu_info=gpu_info,
        network_info=network_info,
        network_chart=network_chart,
        disk_info=disk_info,
        log_info=log_info,
        show_help=show_help,
        terminal_width=terminal_width,
        terminal_height=terminal_height,
    )


def _build_live_snapshot(
    args: argparse.Namespace,
    console: Console,
    show_help: bool = False,
    network: _NetworkSampler | None = None,
):
    network_info, chart = network.snapshot() if network is not None else (None, None)
    return Align.center(
        _build_current_snapshot(
            args, console=console, show_help=show_help, network_info=network_info, network_chart=chart
        ),
        vertical="middle",
        height=console.size.height,
        width=console.size.width,
    )


def _refresh_interval(value: float) -> float:
    if value <= 0:
        return 1.0
    return max(0.1, value)


def _wait_for_next_tick_or_key(stdin: TextIO, tick_started: float, refresh: float) -> str | None:
    while True:
        action = _read_action(stdin)
        if action is not None:
            return action
        remaining = refresh - (time.monotonic() - tick_started)
        if remaining <= 0:
            return None
        time.sleep(min(remaining, 0.05))


def _read_action(stdin: TextIO) -> str | None:
    if not stdin.isatty():
        return None
    readable, _, _ = select.select([stdin], [], [], 0)
    if not readable:
        return None
    return _key_action(stdin.read(1))


def _key_action(key: str) -> str | None:
    normalized = key.lower()
    if normalized == "q":
        return QUIT_KEY
    if normalized == "h":
        return HELP_KEY
    return None


@contextmanager
def _terminal_cbreak(stdin: TextIO):
    if not stdin.isatty():
        with nullcontext():
            yield
        return

    file_descriptor = stdin.fileno()
    previous_settings = termios.tcgetattr(file_descriptor)
    try:
        tty.setcbreak(file_descriptor)
        yield
    finally:
        termios.tcsetattr(file_descriptor, termios.TCSADRAIN, previous_settings)
