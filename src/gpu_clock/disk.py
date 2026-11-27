"""Disk capacity of the home volume and the current disk throughput (FR-3, FR-6).

The capacity comes from ``psutil.disk_usage`` of the home path: the volume
that holds the home directory, not a recursive sum of the files below it
(FR-3.2, Q-9). The throughput comes from the difference of two
``psutil.disk_io_counters()`` samples, the counters of all physical devices
are summed up by psutil itself (FR-6.5, Q-12).

Every call is a local, synchronous call that stays far below one millisecond,
the module never runs a helper command (NFR-9).
"""

from __future__ import annotations

from dataclasses import dataclass
import os
import pathlib
import time

import psutil


@dataclass(frozen=True)
class DiskInfo:
    """The capacity of the home volume and the disk throughput."""

    available: bool
    error: str | None
    total: int | None
    used: int | None
    free: int | None
    use_percent: float | None
    read_bps: float | None
    write_bps: float | None


class _DiskRateTracker:
    """The difference of two disk counter samples.

    The first sample has no baseline, the rates are unknown until the second
    one (FR-6.3). A counter that goes back drops the baseline, the rate is
    unknown for one tick and never negative (FR-6.3).
    """

    def __init__(self) -> None:
        self._last: tuple[int, int] | None = None
        self._last_at: float | None = None

    def rates(
        self,
        read_bytes: int,
        write_bytes: int,
        now: float,
    ) -> tuple[float | None, float | None]:
        """The read and the write rate since the previous sample."""
        if self._last is None or self._last_at is None:
            self._last = (read_bytes, write_bytes)
            self._last_at = now
            return (None, None)

        elapsed = now - self._last_at
        if elapsed <= 0:
            # No time passed, the rate is unknown, there is no division by
            # zero (FR-6.3).
            return (None, None)

        last_read, last_write = self._last
        if read_bytes < last_read or write_bytes < last_write:
            # The counters went back, the baseline is dropped (FR-6.3).
            self._last = (read_bytes, write_bytes)
            self._last_at = now
            return (None, None)

        read_bps = (read_bytes - last_read) / elapsed
        write_bps = (write_bytes - last_write) / elapsed
        self._last = (read_bytes, write_bytes)
        self._last_at = now
        return (read_bps, write_bps)

    def reset(self) -> None:
        """Forget the baseline, the next sample has no rate again."""
        self._last = None
        self._last_at = None


_RATE_TRACKER = _DiskRateTracker()


def home_path() -> pathlib.Path:
    """The home directory of the user, the volume it lives on is measured."""
    try:
        return pathlib.Path.home()
    except (RuntimeError, OSError):
        return pathlib.Path(os.path.expanduser("~"))


def collect_disk_info() -> DiskInfo:
    """Collect the capacity of the home volume and the disk throughput.

    A failing call never bubbles up, the panel shows ``N/A`` instead
    (FR-3.1, FR-6.3).
    """
    error: str | None = None
    total: int | None = None
    used: int | None = None
    free: int | None = None
    use_percent: float | None = None

    try:
        usage = psutil.disk_usage(str(home_path()))
        total = int(usage.total)
        used = int(usage.used)
        free = int(usage.free)
        if total > 0:
            use_percent = used / total * 100
    except Exception as exc:  # noqa: BLE001 - degrade instead of breaking the render loop
        error = f"disk usage unavailable: {exc}"

    read_bps: float | None = None
    write_bps: float | None = None
    try:
        counters = psutil.disk_io_counters()
    except Exception as exc:  # noqa: BLE001 - degrade instead of breaking the render loop
        counters = None
        error = error or f"disk counters unavailable: {exc}"

    if counters is not None:
        read_bps, write_bps = _RATE_TRACKER.rates(
            int(counters.read_bytes),
            int(counters.write_bytes),
            time.monotonic(),
        )

    return DiskInfo(
        available=error is None,
        error=error,
        total=total,
        used=used,
        free=free,
        use_percent=use_percent,
        read_bps=read_bps,
        write_bps=write_bps,
    )
