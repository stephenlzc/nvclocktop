"""The tests of the Disk panel: the units, the difference and the fallback."""

from __future__ import annotations

import pytest

from gpu_clock import disk, net


# --- FR-5: the unit table of the rates ---------------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, "N/A"),
        (0, "0 B/s"),
        (0.4, "1 B/s"),
        (1, "1 B/s"),
        (512, "512 B/s"),
        (1023, "1023 B/s"),
        (1024, "1.0 KB/s"),
        (2048, "2.0 KB/s"),
        (1024**2 - 1, "1024.0 KB/s"),
        (1024**2, "1.0 MB/s"),
        (5 * 1024**2, "5.0 MB/s"),
        (1024**3, "1.0 GB/s"),
        (3 * 1024**3, "3.0 GB/s"),
    ],
)
def test_the_rate_follows_the_unit_table(value, expected):
    """FR-5.2/FR-5.3: the units switch at 1024, a small value stays in B/s."""
    assert net.format_rate(value) == expected


def test_a_rate_is_never_zero_kilobyte():
    """FR-5.3: a value below one kilobyte never shows as 0.0 KB/s."""
    for value in (0.4, 1, 512, 1023):
        assert "KB/s" not in net.format_rate(value)


# --- the difference of the counters ------------------------------------------


class _Counters:
    def __init__(self, read_bytes: int, write_bytes: int) -> None:
        self.read_bytes = read_bytes
        self.write_bytes = write_bytes


def test_the_first_sample_has_no_rate(monkeypatch):
    """FR-6.3: without a baseline the rate is unknown."""
    monkeypatch.setattr(
        disk.psutil,
        "disk_io_counters",
        lambda: _Counters(1000, 2000),
    )
    monkeypatch.setattr(disk.psutil, "disk_usage", lambda path: _Usage(100, 60, 40))
    monkeypatch.setattr(disk, "_RATE_TRACKER", disk._DiskRateTracker())

    info = disk.collect_disk_info()

    assert info.read_bps is None
    assert info.write_bps is None


def test_the_rate_is_the_difference_of_two_samples(monkeypatch):
    """FR-6.2: the difference of two samples divided by the time."""
    monkeypatch.setattr(disk.psutil, "disk_usage", lambda path: _Usage(100, 60, 40))
    monkeypatch.setattr(disk, "_RATE_TRACKER", disk._DiskRateTracker())
    now = [100.0]
    monkeypatch.setattr(disk.time, "monotonic", lambda: now[0])
    counters = [_Counters(0, 0)]
    monkeypatch.setattr(disk.psutil, "disk_io_counters", lambda: counters[0])

    disk.collect_disk_info()
    counters[0] = _Counters(2048, 1024)
    now[0] = 102.0
    info = disk.collect_disk_info()

    assert info.read_bps == pytest.approx(1024.0)
    assert info.write_bps == pytest.approx(512.0)


def test_a_counter_that_goes_back_drops_the_baseline(monkeypatch):
    """FR-6.3/AC-34: one tick is unknown, the rate is never negative."""
    monkeypatch.setattr(disk.psutil, "disk_usage", lambda path: _Usage(100, 60, 40))
    monkeypatch.setattr(disk, "_RATE_TRACKER", disk._DiskRateTracker())
    now = [100.0]
    monkeypatch.setattr(disk.time, "monotonic", lambda: now[0])
    counters = [_Counters(5000, 5000)]
    monkeypatch.setattr(disk.psutil, "disk_io_counters", lambda: counters[0])

    disk.collect_disk_info()
    counters[0] = _Counters(10, 10)
    now[0] = 102.0
    info = disk.collect_disk_info()

    assert info.read_bps is None
    assert info.write_bps is None

    counters[0] = _Counters(1010, 1010)
    now[0] = 104.0
    info = disk.collect_disk_info()

    assert info.read_bps == pytest.approx(500.0)
    assert info.write_bps == pytest.approx(500.0)
    assert (info.read_bps or 0) >= 0
    assert (info.write_bps or 0) >= 0


def test_a_sample_without_a_time_difference_is_unknown(monkeypatch):
    """FR-6.3: a time difference of zero is not divided."""
    monkeypatch.setattr(disk.psutil, "disk_usage", lambda path: _Usage(100, 60, 40))
    monkeypatch.setattr(disk, "_RATE_TRACKER", disk._DiskRateTracker())
    now = [100.0]
    monkeypatch.setattr(disk.time, "monotonic", lambda: now[0])
    counters = [_Counters(0, 0)]
    monkeypatch.setattr(disk.psutil, "disk_io_counters", lambda: counters[0])

    disk.collect_disk_info()
    counters[0] = _Counters(4096, 4096)
    now[0] = 100.0
    info = disk.collect_disk_info()

    assert info.read_bps is None
    assert info.write_bps is None


# --- the capacity ------------------------------------------------------------


class _Usage:
    def __init__(self, total: int, used: int, free: int) -> None:
        self.total = total
        self.used = used
        self.free = free


def test_the_capacity_comes_from_the_home_volume(monkeypatch):
    """FR-3.1/FR-3.2: only the volume of the home path is measured."""
    calls: list[str] = []

    def usage(path):
        calls.append(path)
        return _Usage(1024**3, 512 * 1024**2, 512 * 1024**2)

    monkeypatch.setattr(disk.psutil, "disk_usage", usage)
    monkeypatch.setattr(disk.psutil, "disk_io_counters", lambda: _Counters(0, 0))
    monkeypatch.setattr(disk, "_RATE_TRACKER", disk._DiskRateTracker())

    info = disk.collect_disk_info()

    assert len(calls) == 1
    assert calls[0] == str(disk.home_path())
    assert info.total == 1024**3
    assert info.used == 512 * 1024**2
    assert info.free == 512 * 1024**2
    assert info.use_percent == pytest.approx(50.0)
    assert info.available is True


def test_a_failing_capacity_degrades_to_n_a(monkeypatch):
    """FR-3.1: a failing call does not bubble up."""
    def broken(path):
        raise OSError("no such volume")

    monkeypatch.setattr(disk.psutil, "disk_usage", broken)
    monkeypatch.setattr(disk.psutil, "disk_io_counters", lambda: _Counters(0, 0))
    monkeypatch.setattr(disk, "_RATE_TRACKER", disk._DiskRateTracker())

    info = disk.collect_disk_info()

    assert info.available is False
    assert info.error is not None
    assert info.total is None
    assert info.used is None
    assert info.free is None
    assert info.use_percent is None


def test_a_failing_counter_call_degrades_to_n_a(monkeypatch):
    """FR-6.3: the throughput is unknown, the panel does not crash."""
    def broken():
        raise OSError("no counters")

    monkeypatch.setattr(disk.psutil, "disk_usage", lambda path: _Usage(100, 60, 40))
    monkeypatch.setattr(disk.psutil, "disk_io_counters", broken)
    monkeypatch.setattr(disk, "_RATE_TRACKER", disk._DiskRateTracker())

    info = disk.collect_disk_info()

    assert info.read_bps is None
    assert info.write_bps is None
    assert info.available is False


def test_the_collection_stays_below_five_milliseconds(monkeypatch):
    """NFR-9: the local disk calls are cheap."""
    monkeypatch.setattr(disk.psutil, "disk_usage", lambda path: _Usage(100, 60, 40))
    monkeypatch.setattr(disk.psutil, "disk_io_counters", lambda: _Counters(0, 0))
    monkeypatch.setattr(disk, "_RATE_TRACKER", disk._DiskRateTracker())

    import time as time_module

    started = time_module.perf_counter()
    disk.collect_disk_info()
    elapsed = (time_module.perf_counter() - started) * 1000

    assert elapsed < 5, f"the disk collection took {elapsed:.1f} ms"
