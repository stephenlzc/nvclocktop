from __future__ import annotations

from collections import namedtuple
from datetime import datetime
import email.message
from http.server import BaseHTTPRequestHandler as _BaseHTTPRequestHandler
from http.server import ThreadingHTTPServer as _ThreadingHTTPServer
import importlib.util
import io
import os
import pathlib
import re
import signal
import socket
import subprocess
import sys
import textwrap
import threading
import time
import types
import urllib.request

import pytest
from rich.console import Console

from gpu_clock import layout, net
from gpu_clock.cpu import CpuInfo
from gpu_clock.gpu import GpuInfo, GpuSummary
from gpu_clock.layout import build_snapshot
from gpu_clock.net import InterfaceInfo, NetworkInfo

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
LONG_GPU_NAME = "NVIDIA GeForce RTX 4090 Laptop Graphics Accelerator Hardware Edition"
LONG_IPV6 = "2001:4860:abcd:1234:5678:abcd:5678:1234"

nicaddr = namedtuple("nicaddr", "family address netmask broadcast")
snetio = namedtuple(
    "snetio",
    "bytes_sent bytes_recv packets_sent packets_recv errin errout dropin dropout",
)


class _Clock:
    """Controllable monotonic clock."""

    def __init__(self, value: float = 1000.0) -> None:
        self.value = value

    def __call__(self) -> float:
        return self.value

    def advance(self, seconds: float) -> None:
        self.value += seconds


class _FakeResponse:
    def __init__(self, body: str, url: str | None = None) -> None:
        self._body = body.encode("utf-8")
        self.code = 200
        self.msg = "OK"
        self.url = url

    def info(self) -> email.message.Message:
        return email.message.Message()

    def read(self, size: int = -1) -> bytes:
        return self._body

    def close(self) -> None:
        return None

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, *args: object) -> bool:
        return False


class _FakeRedirectResponse:
    """A 302 answer of the in memory transport."""

    def __init__(self, code: int, message: str, location: str) -> None:
        self.code = code
        self.msg = message
        self._headers = email.message.Message()
        self._headers["Location"] = location
        self._body = b""

    def info(self) -> email.message.Message:
        return self._headers

    def read(self, size: int = -1) -> bytes:
        return self._body

    def close(self) -> None:
        return None

    def __enter__(self) -> _FakeRedirectResponse:
        return self

    def __exit__(self, *args: object) -> bool:
        return False


class _FakeHTTPSHandler(urllib.request.BaseHandler):
    """An in memory HTTPS transport, it never opens a socket."""

    handler_order = 100

    def __init__(self, location: str, calls: list[str], body: str = "203.0.113.7") -> None:
        super().__init__()
        self._location = location
        self._calls = calls
        self._body = body

    def https_open(self, request):
        self._calls.append(request.full_url)
        if len(self._calls) == 1:
            return _FakeRedirectResponse(302, "Found", self._location)
        return _FakeResponse(self._body, url=request.full_url)


class _FakeOpener:
    """A stand in for the module private urllib opener."""

    def __init__(self, responder) -> None:
        self._responder = responder
        self.requests: list[str] = []

    def open(self, request, timeout=None):
        self.requests.append(request.full_url)
        return self._responder(request, timeout)


def _install_fake_opener(monkeypatch, responder) -> _FakeOpener:
    """Replace the module private opener and return it."""
    opener = _FakeOpener(responder)
    monkeypatch.setattr(net, "_OPENER", opener)
    return opener


def _redirect_opener(location: str, calls: list[str], body: str = "203.0.113.7"):
    """An opener that answers the first request with a redirect."""
    opener = urllib.request.OpenerDirector()
    opener.add_handler(urllib.request.ProxyHandler({}))
    opener.add_handler(urllib.request.HTTPErrorProcessor())
    opener.add_handler(urllib.request.HTTPDefaultErrorHandler())
    opener.add_handler(net._RestrictedRedirectHandler())
    opener.add_handler(_FakeHTTPSHandler(location, calls, body))
    return opener


@pytest.fixture(autouse=True)
def _clean_caches(monkeypatch):
    """Every test starts with empty caches and a frozen clock."""
    monkeypatch.setattr(net, "_PUBLIC_IP", net._PublicIPCache())
    monkeypatch.setattr(net, "_RATE_TRACKER", net._RateTracker())
    monkeypatch.setattr(net, "_DEFAULT_INTERFACE_RESOLVER", net._DefaultInterfaceResolver())
    clock = _Clock()
    monkeypatch.setattr(net.time, "monotonic", clock)
    return clock


def _addresses(mapping: dict[str, list[tuple[int, str]]]) -> dict[str, list[nicaddr]]:
    return {
        name: [nicaddr(family, address, None, None) for family, address in entries]
        for name, entries in mapping.items()
    }


# --- unit conversion (FR-2.4, AC-12) -----------------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (0, "0 B"),
        (512, "512 B"),
        (1023, "1023 B"),
        (1024, "1.0 KB"),
        (2048, "2.0 KB"),
        (1024**2 - 1, "1024.0 KB"),
        (1024**2, "1.0 MB"),
        (5 * 1024**2, "5.0 MB"),
        (1024**3 - 1, "1024.0 MB"),
        (1024**3, "1.0 GB"),
        (3 * 1024**3, "3.0 GB"),
        (512 * 1024**3, "512.0 GB"),
    ],
)
def test_format_bytes_uses_1024_based_units(value, expected):
    assert net._format_bytes(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (0, "0 B/s"),
        (512, "512 B/s"),
        (2048, "2.0 KB/s"),
        (5 * 1024**2, "5.0 MB/s"),
        (3 * 1024**3, "3.0 GB/s"),
    ],
)
def test_format_rate_matches_acceptance_values(value, expected):
    assert net._format_rate(value) == expected


def test_format_helpers_report_missing_values():
    assert net._format_bytes(None) == "N/A"
    assert net._format_rate(None) == "N/A"


# --- rate differencing (FR-2.1, FR-2.5, AC-14) ------------------------------


def test_first_sample_has_no_rate_and_second_sample_computes_it():
    tracker = net._RateTracker()

    assert tracker.rates(1000, 2000, 10.0) == (None, None)

    upload, download = tracker.rates(2000, 5000, 12.0)
    assert upload == pytest.approx(500.0)
    assert download == pytest.approx(1500.0)


def test_counter_rollback_resets_the_baseline_without_negative_rates():
    tracker = net._RateTracker()

    tracker.rates(1000, 2000, 10.0)
    assert tracker.rates(500, 800, 11.0) == (None, None)

    upload, download = tracker.rates(1500, 2300, 12.0)
    assert upload == pytest.approx(1000.0)
    assert download == pytest.approx(1500.0)


def test_collect_network_info_reports_n_a_rate_on_the_first_tick(monkeypatch):
    monkeypatch.setattr(
        net.psutil,
        "net_io_counters",
        lambda: snetio(100, 200, 0, 0, 0, 0, 0, 0),
    )
    monkeypatch.setattr(net.psutil, "net_if_addrs", lambda: {})
    monkeypatch.setattr(net.psutil, "net_if_stats", lambda: {})

    first = net.collect_network_info()
    assert first.upload_bps is None
    assert first.download_bps is None
    assert first.bytes_sent == 100
    assert first.bytes_recv == 200


def test_collect_network_info_derives_rates_between_ticks(monkeypatch):
    counters = [snetio(0, 0, 0, 0, 0, 0, 0, 0), snetio(2048, 4096, 0, 0, 0, 0, 0, 0)]
    clock = _Clock()

    monkeypatch.setattr(net.psutil, "net_io_counters", lambda: counters.pop(0))
    monkeypatch.setattr(
        net.psutil,
        "net_if_addrs",
        lambda: _addresses({"en0": [(socket.AF_INET, "192.168.1.23")]}),
    )
    monkeypatch.setattr(
        net.psutil,
        "net_if_stats",
        lambda: {"en0": type("Stat", (), {"isup": True})()},
    )
    monkeypatch.setattr(net, "_default_interface", lambda: "en0")
    monkeypatch.setattr(net.time, "monotonic", clock)

    net.collect_network_info()
    clock.advance(2.0)
    second = net.collect_network_info()

    assert second.upload_bps == pytest.approx(1024.0)
    assert second.download_bps == pytest.approx(2048.0)


# --- public IP endpoints (FR-1.4, NFR-5, NFR-6, AC-6, AC-8) ----------------


def test_public_ip_falls_over_to_the_next_endpoint(monkeypatch):
    requested: list[str] = []

    def fake_open(request, timeout=None):
        requested.append(request.full_url)
        if len(requested) == 1:
            raise TimeoutError
        if len(requested) == 2:
            return _FakeResponse("not-an-ip")
        return _FakeResponse("203.0.113.7\n")

    _install_fake_opener(monkeypatch, fake_open)

    assert net._fetch_public_ip() == "203.0.113.7"
    assert requested == [url for url, _kind in net.PUBLIC_IP_ENDPOINTS]


def test_public_ip_returns_none_when_every_endpoint_fails(monkeypatch):
    def fake_open(request, timeout=None):
        raise TimeoutError

    _install_fake_opener(monkeypatch, fake_open)

    assert net._fetch_public_ip() is None


def test_public_ip_only_uses_https_endpoints():
    for url, _kind in net.PUBLIC_IP_ENDPOINTS:
        assert url.startswith("https://")


def test_public_ip_request_uses_a_fixed_user_agent(monkeypatch):
    captured = {}

    def fake_open(request, timeout=None):
        captured["agent"] = request.get_header("User-agent")
        captured["timeout"] = timeout
        captured["headers"] = dict(request.headers)
        return _FakeResponse("203.0.113.7")

    _install_fake_opener(monkeypatch, fake_open)

    assert net._fetch_public_ip() == "203.0.113.7"
    assert captured["agent"] == net.USER_AGENT
    assert captured["timeout"] <= 2
    assert list(captured["headers"]) == ["User-agent"]


def test_public_ip_parses_the_cloudflare_trace_format(monkeypatch):
    _install_fake_opener(
        monkeypatch,
        lambda request, timeout=None: _FakeResponse("fl=1a2b\nip=198.51.100.9\nts=1\n"),
    )

    assert net._parse_public_ip("fl=1a2b\nip=198.51.100.9\nts=1\n", "trace") == "198.51.100.9"


@pytest.mark.parametrize("body", ["", "   ", "hello world", "999.999.999.999", "<html></html>"])
def test_public_ip_rejects_invalid_bodies(body):
    assert net._parse_public_ip(body, "plain") is None


def test_public_ip_cache_serves_the_value_within_the_ttl(monkeypatch):
    calls: list[str] = []

    def fake_open(request, timeout=None):
        calls.append(request.full_url)
        return _FakeResponse("203.0.113.7")

    _install_fake_opener(monkeypatch, fake_open)
    clock = _Clock()
    monkeypatch.setattr(net.time, "monotonic", clock)

    net._PUBLIC_IP.start_refresh(clock())
    assert net._PUBLIC_IP.wait(2.0) == "203.0.113.7"
    assert len(calls) == 1

    clock.advance(net.PUBLIC_IP_TTL_SECONDS - 1)
    net._PUBLIC_IP.start_refresh(clock())
    net._PUBLIC_IP.wait(0.2)
    assert len(calls) == 1

    clock.advance(2)
    net._PUBLIC_IP.start_refresh(clock())
    assert net._PUBLIC_IP.wait(2.0) == "203.0.113.7"
    assert len(calls) == 2


def test_public_ip_cache_keeps_the_old_value_when_a_refresh_fails(monkeypatch):
    calls: list[str] = []

    def fake_open(request, timeout=None):
        calls.append(request.full_url)
        if len(calls) == 1:
            return _FakeResponse("203.0.113.7")
        raise TimeoutError

    _install_fake_opener(monkeypatch, fake_open)
    clock = _Clock()
    monkeypatch.setattr(net.time, "monotonic", clock)

    net._PUBLIC_IP.start_refresh(clock())
    assert net._PUBLIC_IP.wait(2.0) == "203.0.113.7"

    clock.advance(net.PUBLIC_IP_TTL_SECONDS + 1)
    net._PUBLIC_IP.start_refresh(clock())
    net._PUBLIC_IP.wait(2.0)

    assert net._PUBLIC_IP.cached() == "203.0.113.7"
    assert len(calls) == 1 + len(net.PUBLIC_IP_ENDPOINTS)


def test_public_ip_is_never_looked_up_before_the_ttl_expires(monkeypatch):
    calls: list[str] = []

    def fake_open(request, timeout=None):
        calls.append(request.full_url)
        return _FakeResponse("203.0.113.7")

    _install_fake_opener(monkeypatch, fake_open)
    clock = _Clock()
    monkeypatch.setattr(net.time, "monotonic", clock)

    net._PUBLIC_IP.start_refresh(clock())
    net._PUBLIC_IP.wait(2.0)
    for _ in range(5):
        clock.advance(10)
        net._PUBLIC_IP.start_refresh(clock())

    assert len(calls) == 1


# --- default interface detection (FR-1.2, AC-3) ------------------------------


def test_macos_default_route_is_parsed(monkeypatch):
    def fake_run(args, **kwargs):
        assert args == ["route", "-n", "get", "default"]
        return subprocess.CompletedProcess(
            args, 0, "route to: default\ngateway: 192.168.1.1\ninterface: en0\n", ""
        )

    monkeypatch.setattr(net.subprocess, "run", fake_run)
    monkeypatch.setattr(net.platform, "system", lambda: "Darwin")

    assert net._default_interface_macos() == "en0"


def test_macos_default_route_failure_falls_back(monkeypatch):
    def fake_run(args, **kwargs):
        raise TimeoutError

    monkeypatch.setattr(net.subprocess, "run", fake_run)

    assert net._default_interface_macos() is None


def test_linux_default_route_is_parsed(tmp_path):
    route_file = tmp_path / "route"
    route_file.write_text(
        "Iface\tDestination\tGateway\tFlags\tRefCnt\tUse\tMetric\tMask\n"
        "eth0\t00000000\t0102A8C0\t0003\t0\t0\t100\t00000000\t0\t0\t0\n"
        "eth0\t0002A8C0\t00000000\t0001\t0\t0\t100\t00FFFFFF\t0\t0\t0\n",
        encoding="utf-8",
    )

    assert net._default_interface_linux(str(route_file)) == "eth0"


def test_linux_default_route_missing_file_returns_none(tmp_path):
    assert net._default_interface_linux(str(tmp_path / "missing")) is None


def test_default_interface_falls_back_to_the_udp_route(monkeypatch):
    class _FakeSocket:
        def connect(self, address):
            return None

        def getsockname(self):
            return ("192.168.1.23", 54321)

        def close(self):
            return None

    monkeypatch.setattr(net.platform, "system", lambda: "Linux")
    monkeypatch.setattr(net, "_default_interface_linux", lambda: None)
    monkeypatch.setattr(net.socket, "socket", lambda *args: _FakeSocket())
    monkeypatch.setattr(
        net.psutil,
        "net_if_addrs",
        lambda: _addresses({"en0": [(socket.AF_INET, "192.168.1.23")]}),
    )

    assert net._detect_default_interface() == "en0"


def test_default_interface_falls_back_to_the_first_usable_interface(monkeypatch):
    """Without a known default route the first usable interface becomes the default.

    The interfaces and the route lookup are faked: the result must not depend on
    the interfaces of the host the test runs on.
    """
    monkeypatch.setattr(net.platform, "system", lambda: "Linux")
    monkeypatch.setattr(net, "_default_interface_linux", lambda: None)
    monkeypatch.setattr(net, "_default_route_ipv4", lambda: None)
    monkeypatch.setattr(net, "_default_interface", lambda: None)
    monkeypatch.setattr(
        net.psutil,
        "net_if_addrs",
        lambda: _addresses(
            {
                "lo": [(socket.AF_INET, "127.0.0.1")],
                "eth0": [(socket.AF_INET, "192.168.1.23")],
                "eth1": [(socket.AF_INET, "192.168.1.24")],
            }
        ),
    )
    monkeypatch.setattr(
        net.psutil,
        "net_if_stats",
        lambda: {
            name: type("Stat", (), {"isup": True})() for name in ("lo", "eth0", "eth1")
        },
    )

    interfaces, _extra = net._collect_interfaces()

    assert interfaces[0].name == "eth0"
    assert interfaces[0].is_default is True
    assert [interface.name for interface in interfaces].count("eth0") == 1


# --- interface filtering (FR-1.2, FR-1.6, AC-4) -----------------------------


def test_interfaces_skip_loopback_down_and_virtual_devices(monkeypatch):
    monkeypatch.setattr(
        net.psutil,
        "net_if_addrs",
        lambda: _addresses(
            {
                "lo0": [(socket.AF_INET, "127.0.0.1"), (socket.AF_INET6, "::1")],
                "en0": [(socket.AF_INET, "192.168.1.23"), (socket.AF_INET6, "fe80::1%en0")],
                "en1": [(socket.AF_INET, "10.0.0.5")],
                "en2": [(socket.AF_INET, "10.0.0.6")],
                "utun0": [(socket.AF_INET6, "fe80::2%utun0")],
            }
        ),
    )
    monkeypatch.setattr(
        net.psutil,
        "net_if_stats",
        lambda: {
            "lo0": type("Stat", (), {"isup": True})(),
            "en0": type("Stat", (), {"isup": True})(),
            "en1": type("Stat", (), {"isup": False})(),
            "en2": type("Stat", (), {"isup": True})(),
            "utun0": type("Stat", (), {"isup": True})(),
        },
    )
    monkeypatch.setattr(net, "_default_interface", lambda: "en0")

    interfaces, extra = net._collect_interfaces()
    names = [interface.name for interface in interfaces]

    assert names == ["en0", "en2"]
    assert extra == 0
    assert all("127.0.0.1" not in (interface.ipv4 or "") for interface in interfaces)
    assert all(interface.name not in ("lo0", "utun0") for interface in interfaces)


def test_interfaces_are_capped_at_three_and_report_the_rest(monkeypatch):
    monkeypatch.setattr(
        net.psutil,
        "net_if_addrs",
        lambda: _addresses(
            {
                "en0": [(socket.AF_INET, "192.168.1.23")],
                "en1": [(socket.AF_INET, "10.0.0.5")],
                "en2": [(socket.AF_INET, "10.0.0.6")],
                "en3": [(socket.AF_INET, "10.0.0.7")],
                "en4": [(socket.AF_INET, "10.0.0.8")],
            }
        ),
    )
    monkeypatch.setattr(
        net.psutil,
        "net_if_stats",
        lambda: {
            name: type("Stat", (), {"isup": True})()
            for name in ("en0", "en1", "en2", "en3", "en4")
        },
    )
    monkeypatch.setattr(net, "_default_interface", lambda: "en0")

    interfaces, extra = net._collect_interfaces()

    assert [interface.name for interface in interfaces] == ["en0", "en1", "en2"]
    assert extra == 2


def test_ipv6_only_interfaces_are_listed_as_extra_interfaces(monkeypatch):
    """A port with a global IPv6 address is an interface (R4-3)."""
    monkeypatch.setattr(
        net.psutil,
        "net_if_addrs",
        lambda: _addresses(
            {
                "en0": [(socket.AF_INET, "192.168.1.23")],
                "en5": [(socket.AF_INET6, "2001:4860:dead:9f2b::5%en5")],
            }
        ),
    )
    monkeypatch.setattr(
        net.psutil,
        "net_if_stats",
        lambda: {
            name: type("Stat", (), {"isup": True})() for name in ("en0", "en5")
        },
    )
    monkeypatch.setattr(net, "_default_interface", lambda: "en0")

    interfaces, extra = net._collect_interfaces()

    assert [interface.name for interface in interfaces] == ["en0", "en5"]
    assert interfaces[1].ipv6 == "2001:4860:dead:9f2b::5"
    assert extra == 0


def test_ipv6_prefers_the_global_address_over_link_local(monkeypatch):
    monkeypatch.setattr(
        net.psutil,
        "net_if_addrs",
        lambda: _addresses(
            {
                "en0": [
                    (socket.AF_INET, "192.168.1.23"),
                    (socket.AF_INET6, "fe80::1%en0"),
                    (socket.AF_INET6, "2001:4860:dead:9f2b:1:2:3:4"),
                ]
            }
        ),
    )
    monkeypatch.setattr(net.psutil, "net_if_stats", lambda: {})
    monkeypatch.setattr(net, "_default_interface", lambda: "en0")

    interfaces, _extra = net._collect_interfaces()

    assert interfaces[0].ipv6 == "2001:4860:dead:9f2b:1:2:3:4"


def test_link_local_ipv6_drops_the_scope_suffix(monkeypatch):
    monkeypatch.setattr(
        net.psutil,
        "net_if_addrs",
        lambda: _addresses(
            {
                "en0": [
                    (socket.AF_INET, "192.168.1.23"),
                    (socket.AF_INET6, "fe80::1%en0"),
                ]
            }
        ),
    )
    monkeypatch.setattr(net.psutil, "net_if_stats", lambda: {})
    monkeypatch.setattr(net, "_default_interface", lambda: "en0")

    interfaces, _extra = net._collect_interfaces()

    assert interfaces[0].ipv6 == "fe80::1"


def test_public_ipv6_is_only_reported_for_a_global_address():
    link_local = InterfaceInfo("en0", "192.168.1.23", "fe80::1", True)
    global_address = InterfaceInfo("en0", "192.168.1.23", "2001:4860:dead:9f2b:1:2:3:4", True)

    assert net._public_ipv6(link_local) is None
    assert net._public_ipv6(global_address) == "2001:4860:dead:9f2b:1:2:3:4"
    assert net._public_ipv6(None) is None


# --- resilience (FR-2.5, section 4.3) ----------------------------------------


def test_collect_survives_broken_psutil_calls(monkeypatch):
    def raise_os_error(*args, **kwargs):
        raise OSError("boom")

    monkeypatch.setattr(net.psutil, "net_if_addrs", raise_os_error)
    monkeypatch.setattr(net.psutil, "net_if_stats", raise_os_error)
    monkeypatch.setattr(net.psutil, "net_io_counters", raise_os_error)

    info = net.collect_network_info()

    assert info.available is False
    assert info.error
    assert info.interfaces == ()
    assert info.upload_bps is None
    assert info.bytes_sent is None


def test_collect_survives_a_broken_interface_lookup(monkeypatch):
    def raise_os_error(*args, **kwargs):
        raise OSError("boom")

    monkeypatch.setattr(net.psutil, "net_if_addrs", raise_os_error)
    monkeypatch.setattr(
        net.psutil,
        "net_io_counters",
        lambda: snetio(10, 20, 0, 0, 0, 0, 0, 0),
    )

    info = net.collect_network_info()

    assert info.available is False
    assert info.bytes_sent == 10
    assert info.bytes_recv == 20


# --- layout (section 4.1, section 4.2, AC-1, AC-16) -------------------------


def _snapshot_text(
    network_info: NetworkInfo | None,
    width: int,
    height: int,
    gpu_name: str = "Apple M4 Pro",
    with_cpu: bool = True,
) -> str:
    args = type(
        "Args",
        (),
        {"clock": "12h", "show_seconds": True, "font": "terrace", "theme": "rainbow"},
    )()
    cpu_info = None
    if with_cpu:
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
        build_snapshot(
            args,
            cpu_info,
            gpu_info,
            False,
            width,
            height,
            network_info,
        )
    )
    return console.file.getvalue()


def _panel_lines(rendered: str, title: str) -> list[str]:
    """The border and content lines of the panel with the given title."""
    lines = rendered.splitlines()
    start = None
    for index, line in enumerate(lines):
        if line.startswith("┌") and title in line:
            start = index
            break
    if start is None:
        return []
    end = start
    while end < len(lines) and not lines[end].startswith("└"):
        end += 1
    return lines[start : end + 1]


def _panel_content(rendered: str, title: str) -> list[str]:
    """The content rows of a panel without the border padding."""
    return [line.strip().strip("│").strip() for line in _panel_lines(rendered, title)[1:-1]]


def _panel_cell(rendered: str, title: str) -> list[str]:
    """The content lines of the panel column, the other panels removed (R4-7).

    The panels stand next to each other in one row, the borders of the panel
    cut out its own column. A search over the whole row would find the value
    of a neighbour panel.
    """
    lines = _panel_lines(rendered, title)
    if not lines:
        return []
    top = lines[0]
    title_index = top.index(title)
    left = top.rindex("┌", 0, title_index)
    right = top.index("┐", title_index)
    return [line[left + 1 : right].strip() for line in lines[1:-1]]


def _panel_text(rendered: str, title: str) -> str:
    """The text of a panel, the other panels of the same row removed.

    The panels stand next to each other, a folded value continues in the
    next line of the same panel (R3-5).
    """
    lines = _panel_lines(rendered, title)
    if not lines:
        return ""
    top = lines[0]
    title_index = top.index(title)
    left = top.rindex("┌", 0, title_index)
    right = top.index("┐", title_index)
    cells = [line[left + 1 : right] for line in lines[1:-1]]
    return "".join(cells).replace(" ", "")


def _sample_network_info() -> NetworkInfo:
    return NetworkInfo(
        interfaces=(InterfaceInfo("en0", "192.168.1.23", "fe80::1", True),),
        default_interface="en0",
        public_ipv4="203.0.113.7",
        upload_bps=1.2 * 1024 * 1024,
        download_bps=5.6 * 1024 * 1024,
        bytes_sent=12 * 1024**3,
        bytes_recv=104 * 1024**3,
    )


def test_regular_layout_shows_the_network_panel_next_to_cpu_and_gpu():
    rendered = _snapshot_text(_sample_network_info(), 160, 40)

    assert "Network" in rendered
    assert "If" in rendered
    assert "192.168.1.23" in rendered
    assert "Public" in rendered
    assert "203.0.113.7" in rendered
    assert "Up" in rendered
    assert "1.2 MB/s" in rendered
    assert "Down" in rendered
    assert "5.6 MB/s" in rendered
    assert "Sent" in rendered
    assert "Recv" in rendered
    assert "N/A" not in rendered


def test_regular_layout_reports_missing_values_as_na():
    info = NetworkInfo(interfaces=())
    rendered = _snapshot_text(info, 160, 40)

    assert "Network" in rendered
    assert "N/A" in rendered


def test_compact_layout_folds_the_secondary_rows():
    rendered = _snapshot_text(_sample_network_info(), 90, 24)
    lines = rendered.splitlines()

    assert "Network" in rendered
    assert "192.168.1.23" in rendered
    assert "Up" in rendered
    assert "Down" in rendered
    assert "Public" not in rendered
    assert "Sent" not in rendered
    assert len(lines) <= 24


def test_compact_layout_fits_into_a_small_terminal():
    rendered = _snapshot_text(_sample_network_info(), 80, 25)
    lines = rendered.splitlines()

    assert "Network" in rendered
    assert all(len(line) <= 80 for line in lines)
    assert len(lines) <= 25


def test_layout_without_network_info_has_no_network_panel():
    rendered = _snapshot_text(None, 160, 40)

    assert "Network" not in rendered
    assert "CPU" in rendered
    assert "GPU" in rendered


def test_extra_interfaces_are_summarised_with_a_more_row():
    info = NetworkInfo(
        interfaces=(
            InterfaceInfo("en0", "192.168.1.23", None, True),
            InterfaceInfo("en1", "10.0.0.5"),
            InterfaceInfo("en2", "10.0.0.6"),
        ),
        extra_interfaces=2,
    )
    rendered = _snapshot_text(info, 160, 40)

    assert "en1" in rendered
    assert "10.0.0.5" in rendered
    assert "+2 more" in rendered


# --- CLI (AC-17, AC-18) ------------------------------------------------------


def test_cli_parses_the_no_network_switch():
    from gpu_clock.cli import build_parser

    parser = build_parser()

    assert parser.parse_args([]).no_network is False
    assert parser.parse_args(["--no-network"]).no_network is True


def test_once_mode_renders_the_network_panel_and_exits_with_zero(monkeypatch, capsys):
    from gpu_clock import app

    monkeypatch.setattr(
        app,
        "collect_cpu_info",
        lambda: CpuInfo(
            "Apple M4 Pro", 42.0, [10.0] * 12, 12.3, 24.0, (1.2, 1.5, 1.6), 14, 4.4, 45.0
        ),
    )
    monkeypatch.setattr(
        app, "collect_gpu_info", lambda include_processes=False: GpuInfo(False, None, [], [])
    )
    monkeypatch.setattr(app, "collect_network_info", _sample_network_info)
    monkeypatch.setattr(app, "wait_for_public_ip", lambda timeout=1.5: "203.0.113.7")

    args = type(
        "Args",
        (),
        {
            "once": True,
            "no_cpu": False,
            "no_network": False,
            "no_processes": False,
            "clock": "12h",
            "show_seconds": True,
            "font": "terrace",
            "theme": "rainbow",
        },
    )()

    assert app.run_app(args) == 0
    assert "Network" in capsys.readouterr().out


def test_no_network_switch_skips_the_collection(monkeypatch):
    from gpu_clock import app

    def fail(*args, **kwargs):
        raise AssertionError("the network module must not be collected")

    monkeypatch.setattr(app, "collect_network_info", fail)
    monkeypatch.setattr(
        app,
        "collect_cpu_info",
        lambda: CpuInfo("cpu", 1.0, [], 1.0, 2.0, None, 1, None, None),
    )
    monkeypatch.setattr(
        app, "collect_gpu_info", lambda include_processes=False: GpuInfo(False, None, [], [])
    )

    args = type(
        "Args",
        (),
        {
            "once": True,
            "no_cpu": False,
            "no_network": True,
            "no_processes": False,
            "clock": "12h",
            "show_seconds": True,
            "font": "terrace",
            "theme": "rainbow",
        },
    )()

    assert app.run_app(args) == 0


# --- D4: redirects must never leave HTTPS or the endpoint allow list --------


def test_redirect_handler_refuses_a_plain_http_target():
    handler = net._RestrictedRedirectHandler()
    request = urllib.request.Request("https://api.ipify.org")

    assert handler.redirect_request(
        request, None, 302, "Found", {}, "http://example.invalid/"
    ) is None


def test_redirect_handler_refuses_a_host_outside_the_allow_list():
    handler = net._RestrictedRedirectHandler()
    request = urllib.request.Request("https://api.ipify.org")

    assert handler.redirect_request(
        request, None, 302, "Found", {}, "https://example.invalid/ip"
    ) is None


def test_redirect_handler_allows_a_https_target_inside_the_allow_list():
    handler = net._RestrictedRedirectHandler()
    request = urllib.request.Request("https://api.ipify.org")

    redirected = handler.redirect_request(
        request, None, 302, "Found", {}, "https://ifconfig.me/ip"
    )

    assert redirected is not None
    assert redirected.full_url == "https://ifconfig.me/ip"


def test_only_https_endpoints_are_allow_listed():
    hosts = {host for _scheme, host, _port, _path in net._allowed_endpoint_targets()}

    assert hosts == {"api.ipify.org", "ifconfig.me", "cloudflare.com"}
    assert net._is_allowed_endpoint_url("https://api.ipify.org") is True
    assert net._is_allowed_endpoint_url("http://api.ipify.org") is False
    assert net._is_allowed_endpoint_url("https://example.invalid") is False


def test_the_allow_list_requires_the_default_port_and_the_configured_path():
    assert net._is_allowed_endpoint_url("https://api.ipify.org:8443/") is False
    assert net._is_allowed_endpoint_url("https://api.ipify.org/unconfigured") is False
    assert net._is_allowed_endpoint_url("https://ifconfig.me/ip") is True
    assert net._is_allowed_endpoint_url("https://cloudflare.com/cdn-cgi/trace") is True


def test_redirect_to_plain_http_is_not_followed():
    """A 302 towards http:// must fail without requesting the target."""

    class _Handler(_BaseHTTPRequestHandler):
        leak_hits = 0

        def do_GET(self):  # noqa: N802 - http.server API
            if self.path == "/leak":
                _Handler.leak_hits += 1
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"leaked")
                return
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{self.server.server_port}/leak")
            self.end_headers()

        def log_message(self, *args):
            return

    server = _ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        body = net._request_body(f"http://127.0.0.1:{server.server_port}/redirect")
    finally:
        server.shutdown()
        server.server_close()

    assert body is None
    assert _Handler.leak_hits == 0


# --- D6: the public address must be a single plain IPv4 address ---------------


def test_parse_public_ip_rejects_an_ipv6_address():
    assert net._parse_public_ip("2001:4860::1", "plain") is None
    assert net._parse_public_ip("2001:4860::1", "trace") is None


def test_parse_public_ip_rejects_a_body_with_more_than_one_line():
    assert net._parse_public_ip("198.51.100.1\nnot-an-ip", "plain") is None
    assert net._parse_public_ip("198.51.100.1 198.51.100.2", "plain") is None


def test_parse_public_ip_accepts_a_single_ipv4_address():
    assert net._parse_public_ip("198.51.100.1", "plain") == "198.51.100.1"
    assert net._parse_public_ip(" 198.51.100.1\n", "plain") == "198.51.100.1"
    assert net._parse_public_ip("ip=198.51.100.1\nts=1\n", "trace") == "198.51.100.1"


def test_public_ipv4_cache_never_stores_an_ipv6_address(monkeypatch):
    _install_fake_opener(
        monkeypatch,
        lambda request, timeout=None: _FakeResponse("2001:4860::1"),
    )

    assert net._fetch_public_ip() is None


# --- D1: the GPU panel must not change when the Network panel is disabled ----


#: The tag with the layout module of the revision before the Network panel.
#: The test compares against the tag, not against HEAD: after the commit HEAD
#: would hold the new code and the test would compare the code with itself.
BASELINE_TAG = "baseline-pre-network"


def _head_layout_module():
    """Load the layout module of the baseline tag to compare against."""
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
    module = types.ModuleType("head_layout")
    exec(compile(source, "head_layout.py", "exec"), module.__dict__)
    return module


def _render(module, args, cpu_info, gpu_info, width, height):
    console = Console(width=width, height=height, file=io.StringIO())
    console.print(module.build_snapshot(args, cpu_info, gpu_info, False, width, height))
    return console.file.getvalue()


def test_no_network_gpu_panel_matches_the_head_baseline(monkeypatch):
    head = _head_layout_module()
    if head is None:
        pytest.skip(f"git or the tag {BASELINE_TAG} is not available")

    from gpu_clock import layout as current

    class _FixedDatetime:
        @staticmethod
        def now():
            return datetime(2026, 5, 14, 19, 20, 9)

    monkeypatch.setattr(current, "datetime", _FixedDatetime)
    monkeypatch.setattr(head, "datetime", _FixedDatetime)

    args = type(
        "Args",
        (),
        {"clock": "12h", "show_seconds": True, "font": "terrace", "theme": "rainbow"},
    )()
    gpu_info = GpuInfo(
        True,
        None,
        [GpuSummary(LONG_GPU_NAME, 33.0, 4096.0, 12288.0, 45.0, 5.2, 21.0, 30.0, "550", "NVIDIA")],
        [],
    )

    for width, height in ((90, 24), (140, 40)):
        baseline = _render(head, args, None, gpu_info, width, height)
        current_render = _render(current, args, None, gpu_info, width, height)

        assert current_render == baseline, f"the GPU panel changed at {width}x{height}"
        assert "Accele…" not in current_render


def test_long_gpu_name_is_not_cut_off_without_the_network_panel():
    rendered = _snapshot_text(None, 90, 24, gpu_name=LONG_GPU_NAME, with_cpu=False)
    gpu_lines = _panel_lines(rendered, "GPU")

    assert any("Hardware Edition" in line for line in gpu_lines)
    assert not any("…" in line for line in gpu_lines)


# --- D2: a long IPv6 must never be truncated ---------------------------------


def _long_ipv6_network_info() -> NetworkInfo:
    return NetworkInfo(
        interfaces=(InterfaceInfo("en0", "192.168.1.23", LONG_IPV6, True),),
        default_interface="en0",
        public_ipv4="203.0.113.7",
        upload_bps=1.2 * 1024 * 1024,
        download_bps=5.6 * 1024 * 1024,
        bytes_sent=12 * 1024**3,
        bytes_recv=104 * 1024**3,
    )


@pytest.mark.parametrize(("width", "height"), [(140, 40), (120, 40), (100, 40), (100, 30)])
def test_long_ipv6_is_rendered_completely(width, height):
    rendered = _snapshot_text(_long_ipv6_network_info(), width, height)
    network_lines = _panel_lines(rendered, "Network")

    # R3-5: the Network panel shares the row with the CPU and the GPU panel,
    # the address folds inside the panel instead of being cut off.
    joined = _panel_text(rendered, "Network")
    assert LONG_IPV6 in joined
    assert not any("…" in line for line in network_lines)


def _assert_panels_keep_their_values(rendered: str) -> None:
    """The CPU and the GPU panel keep their own values (R4-7).

    Every value is searched in its own panel column, a neighbour panel must
    not make the check pass.
    """
    cpu_content = _panel_cell(rendered, "CPU")
    assert cpu_content, "the CPU panel is missing"
    assert not any("…" in line for line in cpu_content)
    assert any("12.3/24.0 GiB" in line for line in cpu_content)
    assert any("42%" in line for line in cpu_content)

    gpu_content = _panel_cell(rendered, "GPU")
    assert gpu_content, "the GPU panel is missing"
    assert not any("…" in line for line in gpu_content)
    assert any("Apple M4 Pro" in line for line in gpu_content)
    assert any("4096 / 12288 MiB" in line for line in gpu_content)


@pytest.mark.parametrize(("width", "height"), [(140, 40), (100, 40), (100, 30)])
def test_cpu_and_gpu_panels_are_not_squeezed_by_the_network_panel(width, height):
    with_network = _snapshot_text(_long_ipv6_network_info(), width, height)
    without_network = _snapshot_text(None, width, height)

    assert "Network" not in without_network

    # R3-5/R4-7: the three panels share the row from 100 columns on, the CPU
    # and the GPU panel give their room to the values instead of cutting them
    # off.
    _assert_panels_keep_their_values(with_network)


@pytest.mark.parametrize(("width", "height"), [(140, 40), (100, 40), (100, 30)])
def test_the_panel_check_fails_for_a_broken_gpu_name(width, height):
    """The negative control: a wrong GPU name must make the check fail (R4-7)."""
    rendered = _snapshot_text(
        _long_ipv6_network_info(), width, height, gpu_name="BROKEN MODEL"
    )

    with pytest.raises(AssertionError):
        _assert_panels_keep_their_values(rendered)


# --- R4-4: no field of the panel disappears silently ------------------------


PUBLIC_IPV6 = "2001:db8:abcd:1234:5678:abcd:5678:5678"


def _worst_case_network_info() -> NetworkInfo:
    """The worst case of the report: a long address, a public IPv6 and two
    long secondary interfaces."""
    return NetworkInfo(
        interfaces=(
            InterfaceInfo("en0", "192.168.1.23", LONG_IPV6, True),
            InterfaceInfo("en1", None, LONG_IPV6, False),
            InterfaceInfo("en2", None, LONG_IPV6, False),
        ),
        default_interface="en0",
        public_ipv4="203.0.113.7",
        public_ipv6=PUBLIC_IPV6,
        upload_bps=1.2 * 1024 * 1024,
        download_bps=5.6 * 1024 * 1024,
        bytes_sent=12 * 1024**3,
        bytes_recv=104 * 1024**3,
        extra_interfaces=2,
    )


@pytest.mark.parametrize(("width", "height"), [(100, 40), (120, 40), (140, 40)])
def test_the_network_panel_does_not_lose_a_field(width, height):
    """No row is cut off, the hidden interfaces are counted (R4-4)."""
    rendered = _snapshot_text(_worst_case_network_info(), width, height)
    panel = _panel_cell(rendered, "Network")
    content = _panel_lines(rendered, "Network")[1:-1]

    # the panel content fits into the panel, the border cuts nothing off
    assert len(content) <= layout._panel_height(False) - 2

    # the core rows are always there
    for label in ("If", "IPv4", "Up", "Down"):
        assert any(line.startswith(label) for line in panel), f"{label} is missing"

    joined = "".join(panel).replace(" ", "")

    # every address in the panel is complete, a cut off address would leave a
    # prefix of the address behind
    for match in re.finditer("2001:", joined):
        tail = joined[match.start() :]
        assert tail.startswith(LONG_IPV6) or tail.startswith(PUBLIC_IPV6), (
            f"an address is cut off: {tail[:20]}"
        )

    # the secondary interfaces are either shown completely or counted
    shown_extras = [line for line in panel if line.startswith(("en1", "en2"))]
    more_line = next((line for line in panel if line.startswith("+")), "")
    if more_line:
        count = int(re.search(r"\+(\d+) more", more_line).group(1))
        assert count == (2 - len(shown_extras)) + 2
    else:
        assert len(shown_extras) == 2

    # a row that did not fit leaves a marker behind
    if PUBLIC_IPV6 in joined:
        assert not any(line.strip() == layout.NETWORK_MISSING_MARKER for line in panel)
    else:
        assert any(line.strip() == layout.NETWORK_MISSING_MARKER for line in panel)


# --- D3: without a usable interface nothing is reported ----------------------


def test_without_any_interface_the_public_address_and_rates_are_dropped(monkeypatch):
    counters = [snetio(100, 100, 0, 0, 0, 0, 0, 0), snetio(150, 160, 0, 0, 0, 0, 0, 0)]

    monkeypatch.setattr(net.psutil, "net_io_counters", lambda: counters.pop(0))
    monkeypatch.setattr(net.psutil, "net_if_addrs", lambda: {})
    monkeypatch.setattr(net.psutil, "net_if_stats", lambda: {})
    monkeypatch.setattr(net, "_default_interface", lambda: None)
    monkeypatch.setattr(net, "_public_ipv4", lambda: "203.0.113.7")

    info = net.collect_network_info()

    assert info.interfaces == ()
    assert info.public_ipv4 is None
    assert info.upload_bps is None
    assert info.download_bps is None


def test_the_default_interface_is_dropped_when_the_interface_goes_down(monkeypatch):
    resolver = net._DefaultInterfaceResolver()
    states = {"en0": type("Stat", (), {"isup": True})()}

    monkeypatch.setattr(net.psutil, "net_if_stats", lambda: states)
    monkeypatch.setattr(net, "_detect_default_interface", lambda: "en0")
    monkeypatch.setattr(net, "_default_route_interface", lambda: None)

    assert resolver.name() == "en0"

    states["en0"] = type("Stat", (), {"isup": False})()

    assert resolver.name() is None


def test_the_default_interface_cache_is_short_lived():
    assert net.DEFAULT_INTERFACE_TTL_SECONDS <= 10


# --- D5: interface and route filtering --------------------------------------


def test_vpn_interfaces_are_treated_as_virtual():
    for name in ("tailscale0", "utun4", "wg0", "nordlynx0", "tap0", "docker0", "br-lab"):
        assert net._is_virtual_interface(name) is True
    assert net._is_virtual_interface("en0") is False
    assert net._is_virtual_interface("eth0") is False


def test_linux_default_route_needs_the_up_and_gateway_flags(tmp_path):
    route_file = tmp_path / "route"
    route_file.write_text(
        "Iface\tDestination\tGateway\tFlags\tRefCnt\tUse\tMetric\tMask\n"
        "eth9\t00000000\t0102A8C0\t0000\t0\t0\t900\t00000000\t0\t0\t0\n"
        "eth0\t00000000\t0102A8C0\t0003\t0\t0\t100\t00000000\t0\t0\t0\n"
        "eth1\t00000000\t0102A8C0\t0001\t0\t0\t50\t00000000\t0\t0\t0\n",
        encoding="utf-8",
    )

    assert net._default_interface_linux(str(route_file)) == "eth0"


def test_linux_default_route_without_the_gateway_flag_is_ignored(tmp_path):
    route_file = tmp_path / "route"
    route_file.write_text(
        "Iface\tDestination\tGateway\tFlags\tRefCnt\tUse\tMetric\tMask\n"
        "eth9\t00000000\t00000000\t0001\t0\t0\t900\t00000000\t0\t0\t0\n",
        encoding="utf-8",
    )

    assert net._default_interface_linux(str(route_file)) is None


# --- D7: the route lookup must not block the refresh loop --------------------


def test_a_slow_route_command_does_not_block_the_collection(monkeypatch):
    def slow_run(args, **kwargs):
        import time as time_module

        time_module.sleep(0.04)
        return subprocess.CompletedProcess(args, 0, "interface: en0\n", "")

    monkeypatch.setattr(net.subprocess, "run", slow_run)
    monkeypatch.setattr(net.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(
        net.psutil,
        "net_if_addrs",
        lambda: _addresses({"en0": [(socket.AF_INET, "192.168.1.23")]}),
    )
    monkeypatch.setattr(
        net.psutil,
        "net_if_stats",
        lambda: {"en0": type("Stat", (), {"isup": True})()},
    )

    started = time.monotonic()
    net.collect_network_info()
    elapsed = (time.monotonic() - started) * 1000

    assert elapsed < 10, f"the collection waited {elapsed:.1f} ms"


def test_the_route_command_uses_a_short_timeout():
    assert net.DEFAULT_INTERFACE_TIMEOUT_SECONDS <= 0.2


# --- R2-1: the module private opener must not touch the global opener --------


@pytest.mark.parametrize(
    "location",
    [
        "http://api.ipify.org/",
        "https://example.invalid/ip",
        "https://api.ipify.org:8443/",
        "https://api.ipify.org/unconfigured",
        "https://ifconfig.me/other",
    ],
)
def test_a_redirect_outside_the_endpoints_is_not_followed(monkeypatch, location):
    """A redirect that leaves the endpoint list must not reach the target."""
    calls: list[str] = []
    monkeypatch.setattr(net, "_OPENER", _redirect_opener(location, calls))

    assert net._request_body("https://api.ipify.org") is None
    assert calls == ["https://api.ipify.org"]


def test_a_redirect_to_a_configured_endpoint_is_followed(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(net, "_OPENER", _redirect_opener("https://ifconfig.me/ip", calls))

    assert net._request_body("https://api.ipify.org") == "203.0.113.7"
    assert calls == ["https://api.ipify.org", "https://ifconfig.me/ip"]


def test_importing_the_network_module_keeps_the_global_opener():
    """A caller that installed its own opener keeps it (R2-1)."""
    original = urllib.request._opener
    sentinel = urllib.request.build_opener()
    urllib.request.install_opener(sentinel)
    try:
        spec = importlib.util.spec_from_file_location("gpu_clock_net_fresh", net.__file__)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        try:
            spec.loader.exec_module(module)

            assert urllib.request._opener is sentinel
            assert module._OPENER is not sentinel
        finally:
            sys.modules.pop(spec.name, None)
    finally:
        if original is None:
            urllib.request._opener = None
        else:
            urllib.request.install_opener(original)


def test_an_unrelated_urllib_call_is_not_affected(monkeypatch):
    original = urllib.request._opener
    sentinel = urllib.request.build_opener()
    urllib.request.install_opener(sentinel)
    try:
        calls: list[str] = []
        monkeypatch.setattr(net, "_OPENER", _redirect_opener("https://example.invalid/ip", calls))

        assert net._request_body("https://api.ipify.org") is None
        assert calls == ["https://api.ipify.org"]
        assert urllib.request._opener is sentinel
    finally:
        if original is None:
            urllib.request._opener = None
        else:
            urllib.request.install_opener(original)


# --- R2-2: no interface means no public address, the route switch is fast ----


def test_the_cached_public_address_is_dropped_without_a_usable_interface(monkeypatch):
    _install_fake_opener(
        monkeypatch,
        lambda request, timeout=None: _FakeResponse("198.51.100.42"),
    )
    net._PUBLIC_IP.start_refresh(time.monotonic())
    assert net._PUBLIC_IP.wait(2.0) == "198.51.100.42"

    monkeypatch.setattr(net.psutil, "net_if_addrs", lambda: {})
    monkeypatch.setattr(net.psutil, "net_if_stats", lambda: {})
    monkeypatch.setattr(net, "_default_interface", lambda: None)

    info = net.collect_network_info()

    assert info.interfaces == ()
    assert info.public_ipv4 is None
    assert info.upload_bps is None
    assert net._PUBLIC_IP.cached() is None
    assert net.wait_for_public_ip(0.2) is None


def test_the_once_mode_does_not_show_the_cached_public_address(monkeypatch, capsys):
    from gpu_clock import app

    _install_fake_opener(
        monkeypatch,
        lambda request, timeout=None: _FakeResponse("198.51.100.42"),
    )
    net._PUBLIC_IP.start_refresh(time.monotonic())
    assert net._PUBLIC_IP.wait(2.0) == "198.51.100.42"

    monkeypatch.setattr(net.psutil, "net_if_addrs", lambda: {})
    monkeypatch.setattr(net.psutil, "net_if_stats", lambda: {})
    monkeypatch.setattr(net, "_default_interface", lambda: None)
    monkeypatch.setattr(
        app,
        "collect_cpu_info",
        lambda: CpuInfo(
            "Apple M4 Pro", 42.0, [10.0] * 12, 12.3, 24.0, (1.2, 1.5, 1.6), 14, 4.4, 45.0
        ),
    )
    monkeypatch.setattr(
        app, "collect_gpu_info", lambda include_processes=False: GpuInfo(False, None, [], [])
    )

    args = type(
        "Args",
        (),
        {
            "once": True,
            "no_cpu": False,
            "no_network": False,
            "no_processes": False,
            "clock": "12h",
            "show_seconds": True,
            "font": "terrace",
            "theme": "rainbow",
        },
    )()

    assert app.run_app(args) == 0
    output = capsys.readouterr().out
    assert "Network" in output
    assert "198.51.100.42" not in output


def test_the_default_interface_switches_when_the_route_moves(monkeypatch):
    """The old interface is still up, the switch must not wait for the TTL."""
    resolver = net._DefaultInterfaceResolver()
    states = {
        "en0": type("Stat", (), {"isup": True})(),
        "en7": type("Stat", (), {"isup": True})(),
    }

    monkeypatch.setattr(net.psutil, "net_if_stats", lambda: states)
    monkeypatch.setattr(net, "_detect_default_interface", lambda: "en0")
    monkeypatch.setattr(net, "_default_route_interface", lambda: "en0")

    assert resolver.name() == "en0"

    # the system moves the default route to another interface
    monkeypatch.setattr(net, "_detect_default_interface", lambda: "en7")
    monkeypatch.setattr(net, "_default_route_interface", lambda: "en7")

    assert resolver.name() == "en7"


# --- R2-3: a port without a carrier is not an active interface --------------


def test_a_link_local_only_interface_is_not_online():
    assert net._interface_is_online_by_address(None, "fe80::2") is False
    assert net._interface_is_online_by_address("192.168.1.23", "fe80::1") is True
    assert net._interface_is_online_by_address(None, "2001:4860:dead:9f2b:1:2:3:4") is True
    assert net._interface_is_online_by_address(None, None) is False


def test_the_interfaces_without_a_carrier_are_not_displayed(monkeypatch):
    """The en4/en5 ports of the local machine only carry a link local address."""
    monkeypatch.setattr(
        net.psutil,
        "net_if_addrs",
        lambda: _addresses(
            {
                "en4": [(socket.AF_INET6, "fe80::2%en4")],
                "en5": [(socket.AF_INET6, "fe80::3%en5")],
            }
        ),
    )
    monkeypatch.setattr(
        net.psutil,
        "net_if_stats",
        lambda: {
            name: type("Stat", (), {"isup": True})() for name in ("en4", "en5")
        },
    )
    monkeypatch.setattr(net, "_default_interface", lambda: None)

    interfaces, extra = net._collect_interfaces()

    assert interfaces == ()
    assert extra == 0


def test_an_interface_with_a_usable_address_is_displayed(monkeypatch):
    """An interface that is up and has an address is displayed (R4-3)."""
    monkeypatch.setattr(
        net.psutil,
        "net_if_addrs",
        lambda: _addresses(
            {
                "en0": [(socket.AF_INET, "192.168.1.23")],
                "en5": [(socket.AF_INET6, "2001:4860:dead:9f2b::5%en5")],
            }
        ),
    )
    monkeypatch.setattr(
        net.psutil,
        "net_if_stats",
        lambda: {
            name: type("Stat", (), {"isup": True})() for name in ("en0", "en5")
        },
    )
    monkeypatch.setattr(net, "_default_interface", lambda: "en0")

    interfaces, extra = net._collect_interfaces()

    assert [interface.name for interface in interfaces] == ["en0", "en5"]
    assert extra == 0


def _forbidden_run(args, **kwargs):
    """A helper command that must not run inside the refresh loop."""
    raise AssertionError(f"a helper command ran inside the refresh loop: {args}")


def _stub_machine(monkeypatch):
    """A machine with one active interface, no helper command, no network."""
    monkeypatch.setattr(
        net.psutil,
        "net_if_addrs",
        lambda: _addresses({"en0": [(socket.AF_INET, "192.168.1.23")]}),
    )
    monkeypatch.setattr(
        net.psutil,
        "net_if_stats",
        lambda: {"en0": type("Stat", (), {"isup": True})()},
    )
    monkeypatch.setattr(net, "_default_interface", lambda: "en0")
    monkeypatch.setattr(net, "_fetch_public_ip", lambda: None)


def test_the_collection_starts_no_helper_command(monkeypatch):
    """No subprocess may run while the panel data is collected (R4-2)."""
    monkeypatch.setattr(net.subprocess, "run", _forbidden_run)
    _stub_machine(monkeypatch)

    net.collect_network_info()


def test_the_cold_start_tick_stays_below_ten_milliseconds(monkeypatch):
    """The first tick must not wait for a helper command (R4-2, AC-20)."""
    monkeypatch.setattr(net.subprocess, "run", _forbidden_run)
    _stub_machine(monkeypatch)

    started = time.perf_counter()
    info = net.collect_network_info()
    elapsed = (time.perf_counter() - started) * 1000

    assert [interface.name for interface in info.interfaces] == ["en0"]
    assert elapsed < 10, f"the first tick took {elapsed:.1f} ms"


# --- R3-1: the module must never kill a process it did not start -------------


def _pid_exists(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def test_an_unrelated_child_process_survives_the_exit():
    """A process of the caller must not be killed when the CLI exits (R3-1)."""
    script = textwrap.dedent(
        """
        import subprocess
        import time

        from gpu_clock import net

        child = subprocess.Popen(
            ["/bin/sleep", "5"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        print(child.pid, flush=True)
        net.collect_network_info()
        time.sleep(0.1)
        """
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
    )
    assert result.returncode == 0, result.stderr
    pid = int(result.stdout.strip())
    try:
        assert _pid_exists(pid), "the unrelated child process was killed"
    finally:
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def test_the_module_does_not_register_an_exit_hook():
    """No exit hook may terminate processes (R3-1)."""
    assert not hasattr(net, "_terminate_helper_processes")
    assert not hasattr(net, "_child_pids")
    assert not hasattr(net, "atexit")


# --- R3-2: only the default port may be redirected to ------------------------


@pytest.mark.parametrize(
    "location",
    [
        "https://api.ipify.org:0/",
        "https://api.ipify.org:65536/",
        "https://api.ipify.org:abc/",
        "https://api.ipify.org:8443/",
        "https://api.ipify.org/?fixture=1",
    ],
)
def test_a_redirect_to_a_port_outside_443_is_not_followed(monkeypatch, location):
    """The target must not be requested a second time (R3-2)."""
    calls: list[str] = []
    monkeypatch.setattr(net, "_OPENER", _redirect_opener(location, calls))

    assert net._request_body("https://api.ipify.org") is None
    assert calls == ["https://api.ipify.org"]


def test_the_port_of_a_redirect_target_is_checked_before_the_request():
    assert net._is_allowed_endpoint_url("https://api.ipify.org:0/") is False
    assert net._is_allowed_endpoint_url("https://api.ipify.org:65536/") is False
    assert net._is_allowed_endpoint_url("https://api.ipify.org:abc/") is False
    assert net._is_allowed_endpoint_url("https://api.ipify.org:8443/") is False
    assert net._is_allowed_endpoint_url("https://api.ipify.org/") is True


# --- R3-3: the carrier state decides, an unknown state decides nothing -------


def test_a_down_interface_with_an_ipv4_is_not_shown(monkeypatch):
    """A port that psutil reports as down stays hidden (R4-3)."""
    monkeypatch.setattr(
        net.psutil,
        "net_if_addrs",
        lambda: _addresses({"en4": [(socket.AF_INET, "192.168.1.23")]}),
    )
    monkeypatch.setattr(
        net.psutil,
        "net_if_stats",
        lambda: {"en4": type("Stat", (), {"isup": False})()},
    )
    monkeypatch.setattr(net, "_default_interface", lambda: None)

    interfaces, extra = net._collect_interfaces()

    assert interfaces == ()
    assert extra == 0


def test_a_down_interface_brings_no_public_address_and_no_rate(monkeypatch):
    """A port that is down brings neither a public address nor a rate (R4-3)."""
    monkeypatch.setattr(
        net.psutil,
        "net_if_addrs",
        lambda: _addresses({"en4": [(socket.AF_INET, "192.168.1.23")]}),
    )
    monkeypatch.setattr(
        net.psutil,
        "net_if_stats",
        lambda: {"en4": type("Stat", (), {"isup": False})()},
    )
    monkeypatch.setattr(net, "_default_interface", lambda: None)
    monkeypatch.setattr(
        net.psutil,
        "net_io_counters",
        lambda: snetio(1000, 2000, 0, 0, 0, 0, 0, 0),
    )
    net._PUBLIC_IP._value = "203.0.113.7"

    info = net.collect_network_info()

    assert info.interfaces == ()
    assert info.public_ipv4 is None
    assert info.upload_bps is None
    assert info.download_bps is None


def test_a_link_local_only_interface_is_not_shown_and_does_not_count(monkeypatch):
    """A port with only a link local address is not an interface (R4-3).

    The Thunderbolt ports of the local machine report ``isup`` but carry only
    ``fe80::``: they must not show up and must not fill the "+N more" row.
    """
    monkeypatch.setattr(
        net.psutil,
        "net_if_addrs",
        lambda: _addresses(
            {
                "en0": [(socket.AF_INET, "192.168.1.23")],
                "en4": [(socket.AF_INET6, "fe80::2%en4")],
                "en5": [(socket.AF_INET6, "fe80::3%en5")],
            }
        ),
    )
    monkeypatch.setattr(
        net.psutil,
        "net_if_stats",
        lambda: {
            name: type("Stat", (), {"isup": True})() for name in ("en0", "en4", "en5")
        },
    )
    monkeypatch.setattr(net, "_default_interface", lambda: "en0")

    interfaces, extra = net._collect_interfaces()

    assert [interface.name for interface in interfaces] == ["en0"]
    assert extra == 0


# --- R3-4: reconnect and generations ----------------------------------------


def test_the_public_address_is_looked_up_again_after_a_reconnect(monkeypatch):
    """The success TTL must not keep the address empty for ten minutes."""
    calls: list[str] = []

    def fake_open(request, timeout=None):
        calls.append(request.full_url)
        return _FakeResponse("203.0.113.7")

    _install_fake_opener(monkeypatch, fake_open)
    clock = _Clock()
    monkeypatch.setattr(net.time, "monotonic", clock)

    net._PUBLIC_IP.start_refresh(clock())
    assert net._PUBLIC_IP.wait(2.0) == "203.0.113.7"
    assert len(calls) == 1

    # the network is gone
    monkeypatch.setattr(net.psutil, "net_if_addrs", lambda: {})
    monkeypatch.setattr(net.psutil, "net_if_stats", lambda: {})
    monkeypatch.setattr(net, "_default_interface", lambda: None)
    assert net.collect_network_info().public_ipv4 is None

    # the network is back
    monkeypatch.setattr(
        net.psutil,
        "net_if_addrs",
        lambda: _addresses({"en0": [(socket.AF_INET, "192.168.1.23")]}),
    )
    monkeypatch.setattr(
        net.psutil,
        "net_if_stats",
        lambda: {"en0": type("Stat", (), {"isup": True})()},
    )
    net.collect_network_info()

    assert net._PUBLIC_IP.wait(2.0) == "203.0.113.7"
    assert len(calls) == 2


def test_an_answer_of_an_older_generation_is_dropped(monkeypatch):
    """A reply that arrives after the interface went away is stale (R3-4)."""
    release = threading.Event()

    def fake_open(request, timeout=None):
        release.wait(2.0)
        return _FakeResponse("203.0.113.7")

    _install_fake_opener(monkeypatch, fake_open)
    clock = _Clock()
    monkeypatch.setattr(net.time, "monotonic", clock)

    net._PUBLIC_IP.start_refresh(clock())
    net._PUBLIC_IP.block()
    release.set()
    net._PUBLIC_IP.wait(2.0)

    assert net._PUBLIC_IP.cached() is None


def test_the_route_probe_does_not_fall_back_to_the_old_interface(monkeypatch):
    """en0 -> en7 -> no answer must not end up at en0 again (R3-4)."""
    resolver = net._DefaultInterfaceResolver()
    states = {
        "en0": type("Stat", (), {"isup": True})(),
        "en7": type("Stat", (), {"isup": True})(),
    }
    route = {"value": "en0"}

    monkeypatch.setattr(net.psutil, "net_if_stats", lambda: states)
    monkeypatch.setattr(net, "_detect_default_interface", lambda: "en0")
    monkeypatch.setattr(net, "_default_route_interface", lambda: route["value"])

    assert resolver.name() == "en0"

    route["value"] = "en7"
    assert resolver.name() == "en7"

    # no answer at all, the last known good interface stays
    route["value"] = None
    assert resolver.name() == "en7"


# --- R4-5: the public address and the default route come back ---------------


def _wait_until(predicate, timeout: float = 2.0) -> bool:
    """Wait for a background worker, the real clock is used on purpose."""
    deadline = time.perf_counter() + timeout
    while time.perf_counter() < deadline:
        if predicate():
            return True
        time.sleep(0.005)
    return predicate()


def test_the_first_lookup_is_not_swallowed_by_the_ttl(monkeypatch):
    """A machine with a small uptime must still look the address up (R4-5)."""
    calls: list[str] = []

    def fake_open(request, timeout=None):
        calls.append(request.full_url)
        return _FakeResponse("203.0.113.7")

    _install_fake_opener(monkeypatch, fake_open)
    clock = _Clock(100.0)
    monkeypatch.setattr(net.time, "monotonic", clock)

    cache = net._PublicIPCache()
    cache.start_refresh(clock())

    assert cache.wait(2.0) == "203.0.113.7"
    assert len(calls) == 1

    # the success TTL still applies for the next lookup
    cache.start_refresh(clock())
    assert len(calls) == 1


def test_a_reconnect_starts_a_new_lookup_while_the_old_one_is_running(monkeypatch):
    """A running lookup must not block the one after the reconnect (R4-5)."""
    release = threading.Event()
    calls: list[str] = []

    def fake_open(request, timeout=None):
        calls.append(request.full_url)
        release.wait(2.0)
        return _FakeResponse("203.0.113.7")

    _install_fake_opener(monkeypatch, fake_open)
    clock = _Clock()
    monkeypatch.setattr(net.time, "monotonic", clock)

    cache = net._PublicIPCache()
    cache.start_refresh(clock())  # the first lookup is still running
    cache.block()  # the network is gone
    cache.unblock()  # and back again
    cache.start_refresh(clock())  # must start a second lookup
    release.set()

    assert cache.wait(2.0) == "203.0.113.7"
    assert len(calls) == 2


def test_the_route_worker_is_refreshed_on_the_ttl(monkeypatch):
    """The authoritative lookup must run again after the TTL (R4-5)."""
    clock = _Clock()
    monkeypatch.setattr(net.time, "monotonic", clock)
    calls: list[str] = []

    def detect():
        calls.append("detect")
        return "en0"

    monkeypatch.setattr(
        net.psutil,
        "net_if_stats",
        lambda: {"en0": type("Stat", (), {"isup": True})()},
    )
    monkeypatch.setattr(net, "_detect_default_interface", detect)
    monkeypatch.setattr(net, "_default_route_interface", lambda: None)

    resolver = net._DefaultInterfaceResolver()

    resolver.name()
    assert _wait_until(lambda: len(calls) == 1)
    assert resolver.name() == "en0"

    # the cheap lookup has no answer, the last known good interface stays
    assert resolver.name() == "en0"

    # after the TTL the authoritative lookup runs again
    clock.advance(net.DEFAULT_INTERFACE_TTL_SECONDS + 1)
    resolver.name()
    assert _wait_until(lambda: len(calls) == 2)


# --- R3-7: a thread that does not start must not block the next tick --------


class _FailingThread:
    """A thread that refuses to start."""

    def __init__(self, *args, **kwargs) -> None:
        pass

    def start(self) -> None:
        raise RuntimeError("can't start new thread")


def test_a_failing_thread_start_resets_the_in_flight_flag(monkeypatch):
    monkeypatch.setattr(net.threading, "Thread", _FailingThread)

    cache = net._PublicIPCache()
    cache.start_refresh(1000.0)
    assert cache._in_flight is False

    resolver = net._DefaultInterfaceResolver()
    resolver._start_refresh()
    assert resolver._in_flight is False
