"""Current IP address and internet traffic collection.

The module keeps the collection side free of rendering concerns:

* local addresses and traffic counters come from :mod:`psutil` (local syscalls only)
* the public IPv4 address is resolved over HTTPS with a TTL cache and a
  background worker, so the refresh loop never blocks on the network
* every helper degrades to ``None``/``N/A`` instead of raising into the
  render loop, mirroring the ``GpuInfo`` failure pattern
"""

from __future__ import annotations

from dataclasses import dataclass
import ipaddress
import platform
import re
import socket
import subprocess
import threading
import time
from typing import Any
import urllib.error
import urllib.parse
import urllib.request

import psutil

from gpu_clock import __version__


USER_AGENT = f"nvclocktop/{__version__}"

#: How long a successful public IP answer stays valid (NFR-6).
PUBLIC_IP_TTL_SECONDS = 600.0
#: Retry delay after a failed public IP lookup.
PUBLIC_IP_RETRY_SECONDS = 60.0
#: Hard timeout of a single public IP request (NFR-1).
PUBLIC_IP_TIMEOUT_SECONDS = 2.0
#: How long the detected default interface is reused.
DEFAULT_INTERFACE_TTL_SECONDS = 5.0
#: Timeout of the background default route lookup.
DEFAULT_INTERFACE_TIMEOUT_SECONDS = 0.2
#: How long the physical link states stay valid.
LINK_STATE_TTL_SECONDS = 5.0
#: Timeout of the background link state probe.
LINK_STATE_TIMEOUT_SECONDS = 0.2
#: How long the first link state detection may delay a tick (R3-3).
LINK_STATE_WAIT_SECONDS = 0.3
#: Maximum number of interfaces rendered in the panel (FR-1.6).
MAX_INTERFACES = 3

LOOPBACK_INTERFACES = frozenset({"lo", "lo0"})

#: Interfaces that are virtual/tunnel style and never interesting for a status board.
VIRTUAL_INTERFACE_PREFIXES = (
    "anpi",
    "ap",
    "awdl",
    "br-",
    "bridge",
    "docker",
    "expressbee",
    "gif",
    "ham",
    "ipsec",
    "l2tp",
    "llw",
    "nordlynx",
    "ppp",
    "sstp",
    "stf",
    "tap",
    "tailscale",
    "tun",
    "utun",
    "vboxnet",
    "veth",
    "virbr",
    "vmnet",
    "wg",
    "zt",
)

#: Public IP endpoints in failover order (Q-6). ``api.ipify.org`` is first so the
#: displayed address matches the reference endpoint used by the acceptance list.
PUBLIC_IP_ENDPOINTS: tuple[tuple[str, str], ...] = (
    ("https://api.ipify.org", "plain"),
    ("https://ifconfig.me/ip", "plain"),
    ("https://cloudflare.com/cdn-cgi/trace", "trace"),
)

#: Linux route flags of a usable default route (see ``/proc/net/route``).
RTF_UP = 0x0001
RTF_GATEWAY = 0x0002


class _RestrictedRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Refuse redirects that leave the configured endpoints (NFR-4).

    The default handler happily follows a ``302`` towards ``http://`` which
    would leak the request to a cleartext destination, so every redirect is
    checked against the endpoint list before it is followed.
    """

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        if not _is_allowed_endpoint_url(newurl):
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _allowed_endpoint_targets() -> frozenset[tuple[str, str, int, str]]:
    """The only redirect targets we accept: the configured endpoints."""
    targets = set()
    for url, _kind in PUBLIC_IP_ENDPOINTS:
        targets.add(_endpoint_target(url))
    return frozenset(targets)


def _endpoint_target(url: str) -> tuple[str, str, int, str]:
    """Normalise a URL into (scheme, host, port, path) for the allow list.

    An invalid port (not a number or out of range) can never match, and an
    explicit port is never silently replaced by the default one (R3-2).
    """
    parsed = urllib.parse.urlsplit(url)
    try:
        port = parsed.port
    except ValueError:
        return ("", "", -1, "")
    return (
        parsed.scheme.lower(),
        (parsed.hostname or "").lower(),
        443 if port is None else port,
        parsed.path or "/",
    )


def _is_allowed_endpoint_url(url: str) -> bool:
    """Whether the URL is one of the configured endpoints (https, host, 443).

    A query is never part of a configured endpoint, so a redirect that adds
    one is refused as well (R3-2).
    """
    try:
        parsed = urllib.parse.urlsplit(url)
    except ValueError:
        return False
    if parsed.query:
        return False
    return _endpoint_target(url) in _allowed_endpoint_targets()


#: Module private opener, the global urllib opener is never replaced (R2-1).
_OPENER = urllib.request.build_opener(_RestrictedRedirectHandler())


@dataclass(frozen=True)
class InterfaceInfo:
    """A single non-loopback network interface."""

    name: str
    ipv4: str | None = None
    ipv6: str | None = None
    is_default: bool = False


@dataclass(frozen=True)
class NetworkInfo:
    """Snapshot of local addresses and internet traffic."""

    available: bool = True
    error: str | None = None
    interfaces: tuple[InterfaceInfo, ...] = ()
    default_interface: str | None = None
    public_ipv4: str | None = None
    public_ipv6: str | None = None
    upload_bps: float | None = None
    download_bps: float | None = None
    bytes_sent: int | None = None
    bytes_recv: int | None = None
    extra_interfaces: int = 0

    @property
    def primary(self) -> InterfaceInfo | None:
        """The interface used for the headline address rows."""
        return self.interfaces[0] if self.interfaces else None


class _RateTracker:
    """Keeps the previous counter sample to derive per second rates."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._sent: int | None = None
        self._recv: int | None = None
        self._timestamp: float | None = None

    def rates(self, sent: int, recv: int, now: float) -> tuple[float | None, float | None]:
        """Return the upload/download rates for the interval since the last sample."""
        with self._lock:
            previous_sent, previous_recv = self._sent, self._recv
            previous_timestamp = self._timestamp
            self._sent, self._recv, self._timestamp = sent, recv, now

        if previous_sent is None or previous_recv is None or previous_timestamp is None:
            return None, None

        elapsed = now - previous_timestamp
        if elapsed <= 0:
            return None, None

        delta_sent = sent - previous_sent
        delta_recv = recv - previous_recv
        if delta_sent < 0 or delta_recv < 0:
            # The counter went backwards (reboot or reset): this tick has no baseline.
            return None, None

        return delta_sent / elapsed, delta_recv / elapsed

    def reset(self) -> None:
        """Drop the baseline so the next sample reports no rate again."""
        with self._lock:
            self._sent = None
            self._recv = None
            self._timestamp = None


class _PublicIPCache:
    """TTL cache for the public IPv4 address backed by a background worker."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._value: str | None = None
        self._attempted_at: float = 0.0
        self._succeeded = False
        self._in_flight = False
        self._blocked = False
        self._generation = 0
        self._completed = threading.Event()

    def cached(self) -> str | None:
        with self._lock:
            return self._value

    def blocked(self) -> bool:
        """Whether the cache is blocked because no interface is left."""
        with self._lock:
            return self._blocked

    def block(self) -> None:
        """Drop the cached address, no usable interface is left (FR-2.5).

        The generation is raised, an answer that is already on its way
        belongs to the previous generation and must not be stored (R3-4).
        """
        with self._lock:
            self._value = None
            self._blocked = True
            self._generation += 1

    def unblock(self) -> None:
        """Allow the lookup again, a usable interface is back (R3-4).

        The lookup starts right away, the success TTL of the previous run
        must not keep the address empty for another ten minutes.
        """
        with self._lock:
            if not self._blocked:
                return
            self._blocked = False
            self._attempted_at = 0.0

    def start_refresh(self, now: float) -> None:
        """Start a background lookup when the cached answer is due for a refresh."""
        with self._lock:
            if self._in_flight or self._blocked:
                return
            interval = PUBLIC_IP_TTL_SECONDS if self._succeeded else PUBLIC_IP_RETRY_SECONDS
            if now - self._attempted_at < interval:
                return
            self._in_flight = True
            self._attempted_at = now
            self._generation += 1
            generation = self._generation
            self._completed.clear()

        thread = threading.Thread(
            target=self._worker,
            args=(generation,),
            name="nvclocktop-public-ip",
            daemon=True,
        )
        try:
            thread.start()
        except RuntimeError:
            # The thread could not be started, the next tick may try again.
            with self._lock:
                self._in_flight = False
                self._attempted_at = 0.0

    def wait(self, timeout: float) -> str | None:
        """Wait for a running lookup to finish and return the cached address."""
        self._completed.wait(timeout)
        return self.cached()

    def _worker(self, generation: int) -> None:
        try:
            value = _fetch_public_ip()
        except Exception:  # noqa: BLE001 - a worker must never raise
            value = None
        try:
            with self._lock:
                self._in_flight = False
                if generation != self._generation:
                    # The interface went away while the answer was on its way,
                    # the answer belongs to an older generation (R3-4).
                    return
                if value:
                    self._value = value
                    self._succeeded = True
                elif self._succeeded:
                    # Keep the previous value but retry sooner than the full TTL.
                    self._succeeded = False
        finally:
            self._completed.set()


class _DefaultInterfaceResolver:
    """Keeps the default route interface without blocking the refresh loop.

    The authoritative lookup (``route -n get default`` on macOS,
    ``/proc/net/route`` on Linux) runs in a background thread. The refresh loop
    only reads the cached result or the cheap UDP route lookup, so a slow route
    command can never stall a tick (NFR-1).

    The cheap UDP lookup is the fresher answer: it follows the route the
    system actually uses for outbound traffic. When it reports a different
    interface than the cached one the default route moved, so the cached
    answer is dropped right away instead of waiting for the TTL (R2-2).
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._name: str | None = None
        self._checked_at: float = 0.0
        self._in_flight = False
        self._pending: str | None = None
        self._last_good: str | None = None

    def name(self) -> str | None:
        """Return the default route interface, never waiting for a subprocess."""
        now = time.monotonic()
        with self._lock:
            cached = self._name
            last_good = self._last_good
            stale = (now - self._checked_at) >= DEFAULT_INTERFACE_TTL_SECONDS
            in_flight = self._in_flight

        quick = _default_route_interface()
        if quick and not _interface_is_up(quick):
            quick = None

        if quick:
            with self._lock:
                self._last_good = quick
                pending = self._pending
                self._pending = quick
            if quick != cached and pending != quick:
                # The route moved to another interface: refresh the authoritative
                # answer right away instead of waiting for the TTL.
                self._start_refresh()
        else:
            with self._lock:
                self._pending = None

        if quick:
            return quick
        if last_good and _interface_is_up(last_good):
            # No fresh answer, the last known good interface stays until a new
            # result replaces it (R3-4).
            return last_good
        if cached is not None and not stale:
            if _interface_is_up(cached):
                return cached
            # The cached interface is gone: drop it right away.
            self._invalidate(cached)

        if stale and not in_flight:
            self._start_refresh()

        with self._lock:
            return self._name

    def _invalidate(self, name: str) -> None:
        with self._lock:
            if self._name == name:
                self._name = None

    def _start_refresh(self) -> None:
        with self._lock:
            if self._in_flight:
                return
            self._in_flight = True
        thread = threading.Thread(
            target=self._worker, name="nvclocktop-default-interface", daemon=True
        )
        try:
            thread.start()
        except RuntimeError:
            # The thread could not be started, the next tick may try again.
            with self._lock:
                self._in_flight = False

    def _worker(self) -> None:
        try:
            detected = _detect_default_interface()
        except Exception:  # noqa: BLE001 - a worker must never raise
            detected = None
        with self._lock:
            self._in_flight = False
            if detected:
                self._name = detected
            self._checked_at = time.monotonic()


class _LinkStateProbe:
    """Keeps the physical link state of the interfaces out of the refresh loop.

    macOS reports the carrier state in ``ifconfig -a`` (``status: active`` and
    ``media:``), Linux in ``ip -o link show`` (``state UP``). Both commands run
    in a background thread with a short timeout, the refresh loop only reads
    the cached result (R2-3).

    An interface that the probe does not know is "unknown", never "down": a
    broken output must not hide a working interface (R3-7).
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._states: dict[str, bool] = {}
        self._checked_at: float = 0.0
        self._in_flight = False
        self._ready = threading.Event()

    def states(self) -> dict[str, bool]:
        """Return the cached link states, refreshing them in the background."""
        now = time.monotonic()
        with self._lock:
            stale = (now - self._checked_at) >= LINK_STATE_TTL_SECONDS
            in_flight = self._in_flight
        if stale and not in_flight:
            self._start_refresh()
        with self._lock:
            return dict(self._states)

    def ensure_started(self) -> None:
        """Start the first detection round, it runs in the background."""
        self._start_refresh()

    def wait_for_first_result(self, timeout: float) -> bool:
        """Wait for the first detection round, ``False`` on a timeout.

        The caller may wait a moment for the carrier state, the command
        itself always runs in the background thread (R3-3).
        """
        return self._ready.wait(timeout)

    def _start_refresh(self) -> None:
        with self._lock:
            if self._in_flight:
                return
            self._in_flight = True
        thread = threading.Thread(target=self._worker, name="nvclocktop-link-state", daemon=True)
        try:
            thread.start()
        except RuntimeError:
            # The thread could not be started, the next tick may try again.
            with self._lock:
                self._in_flight = False
            self._ready.set()

    def _worker(self) -> None:
        try:
            states = _detect_link_states()
        except Exception:  # noqa: BLE001 - a worker must never raise
            states = None
        with self._lock:
            self._in_flight = False
            if states is not None:
                self._states = states
            self._checked_at = time.monotonic()
        self._ready.set()


_RATE_TRACKER = _RateTracker()
_PUBLIC_IP = _PublicIPCache()
_DEFAULT_INTERFACE_RESOLVER = _DefaultInterfaceResolver()
_LINK_STATE_PROBE = _LinkStateProbe()


def collect_network_info() -> NetworkInfo:
    """Collect local addresses and internet traffic for one refresh tick."""
    error: str | None = None
    counters = None
    try:
        counters = psutil.net_io_counters()
    except Exception as exc:  # noqa: BLE001 - degrade instead of breaking the render loop
        error = f"traffic counters unavailable: {exc}"

    # The carrier state is read by a background thread, the first tick waits a
    # moment for it, the other ticks read the cached result (R3-3).
    link_states, probe_answered = _link_states()

    interfaces: tuple[InterfaceInfo, ...] = ()
    extra_interfaces = 0
    try:
        interfaces, extra_interfaces = _collect_interfaces(link_states, probe_answered)
    except Exception as exc:  # noqa: BLE001 - degrade instead of breaking the render loop
        error = f"interface collection failed: {exc}"

    upload_bps: float | None = None
    download_bps: float | None = None
    bytes_sent: int | None = None
    bytes_recv: int | None = None
    if counters is not None:
        bytes_sent = int(counters.bytes_sent)
        bytes_recv = int(counters.bytes_recv)
        upload_bps, download_bps = _RATE_TRACKER.rates(bytes_sent, bytes_recv, time.monotonic())

    primary = interfaces[0] if interfaces else None
    public_ipv6 = _public_ipv6(primary)

    if not interfaces:
        # Without a usable interface there is no internet traffic and no
        # meaningful public address, so both degrade to "no value" (FR-2.5).
        # The cached address is dropped as well, so that a one shot run and the
        # resident mode show the same thing (R2-2).
        _PUBLIC_IP.block()
        public_ipv4 = None
        public_ipv6 = None
        upload_bps = None
        download_bps = None
        _RATE_TRACKER.reset()
    else:
        _PUBLIC_IP.unblock()
        public_ipv4 = _public_ipv4()

    return NetworkInfo(
        available=error is None,
        error=error,
        interfaces=interfaces,
        default_interface=primary.name if primary else None,
        public_ipv4=public_ipv4,
        public_ipv6=public_ipv6,
        upload_bps=upload_bps,
        download_bps=download_bps,
        bytes_sent=bytes_sent,
        bytes_recv=bytes_recv,
        extra_interfaces=extra_interfaces,
    )


def wait_for_public_ip(timeout: float = 1.5) -> str | None:
    """Start (if due) and wait for the public IP lookup, returning the cached address."""
    if _PUBLIC_IP.blocked():
        # No usable interface: there is no internet traffic to report and the
        # cached address must not be shown (FR-2.5, R2-2).
        return None
    _PUBLIC_IP.start_refresh(time.monotonic())
    return _PUBLIC_IP.wait(timeout)


def _link_states() -> tuple[dict[str, bool], bool]:
    """The carrier states of the interfaces and whether the probe answered.

    The first detection round runs in the background thread, the caller may
    wait a moment for it. The wait is bounded, a slow or missing command
    never blocks the refresh loop for long (R3-3).
    """
    probe = _LINK_STATE_PROBE
    starter = getattr(probe, "ensure_started", None)
    if starter is not None:
        starter()
    waiter = getattr(probe, "wait_for_first_result", None)
    answered = True if waiter is None else bool(waiter(LINK_STATE_WAIT_SECONDS))
    return probe.states(), answered


def _collect_interfaces(
    link_states: dict[str, bool] | None = None,
    probe_answered: bool = True,
) -> tuple[tuple[InterfaceInfo, ...], int]:
    """Return the displayed interfaces and the number of hidden ones."""
    default_name = _default_interface()
    addresses = psutil.net_if_addrs()
    stats = psutil.net_if_stats()
    if link_states is None:
        link_states = _LINK_STATE_PROBE.states()

    candidates: list[InterfaceInfo] = []
    for name, entries in addresses.items():
        if name in LOOPBACK_INTERFACES:
            continue
        if name != default_name and _is_virtual_interface(name):
            continue
        state = stats.get(name)
        if state is not None and not state.isup:
            continue
        ipv4 = _first_ipv4(entries)
        ipv6 = _best_ipv6(entries)
        if ipv4 is None and ipv6 is None:
            continue
        if not _interface_is_online(name, ipv4, ipv6, link_states, probe_answered):
            # The carrier is down, the interface must not be shown (R2-3).
            continue
        candidates.append(
            InterfaceInfo(name=name, ipv4=ipv4, ipv6=ipv6, is_default=name == default_name)
        )

    candidates.sort(key=lambda item: (not item.is_default, item.ipv4 is None, item.name))

    primary: InterfaceInfo | None = None
    if default_name is not None:
        primary = next((item for item in candidates if item.name == default_name), None)
    if primary is None:
        fallback = next((item for item in candidates if item.ipv4 is not None), None)
        if fallback is None and candidates:
            fallback = candidates[0]
        if fallback is not None:
            primary = InterfaceInfo(
                name=fallback.name,
                ipv4=fallback.ipv4,
                ipv6=fallback.ipv6,
                is_default=True,
            )

    ordered: list[InterfaceInfo] = []
    if primary is not None:
        ordered.append(primary)
    primary_name = primary.name if primary else None
    others = [item for item in candidates if item.name != primary_name and (item.ipv4 or item.ipv6)]
    selected = others[: max(0, MAX_INTERFACES - len(ordered))]
    ordered.extend(selected)
    return tuple(ordered), len(others) - len(selected)


def _is_virtual_interface(name: str) -> bool:
    lowered = name.lower()
    return any(lowered.startswith(prefix) for prefix in VIRTUAL_INTERFACE_PREFIXES)


def _interface_is_online(
    name: str,
    ipv4: str | None,
    ipv6: str | None,
    link_states: dict[str, bool],
    probe_answered: bool = True,
) -> bool:
    """Whether the interface may be shown as an active interface (R2-3, R3-3).

    The background probe is authoritative for the interfaces it knows: an
    interface whose carrier is down is never shown, not even when it still
    owns an IPv4 address.

    An interface the probe does not know falls back to the address
    heuristic. While the first detection round is still running the verdict
    is unknown, an unknown carrier must not be read as "no interface".
    """
    state = link_states.get(name)
    if state is not None:
        return state
    if not probe_answered:
        return True
    return _interface_is_online_by_address(ipv4, ipv6)


def _interface_is_online_by_address(ipv4: str | None, ipv6: str | None) -> bool:
    """Heuristic used when the link state probe is unavailable.

    An interface with a link local IPv6 address and without an IPv4 address
    has no usable carrier on macOS (the Thunderbolt ports report ``isup`` but
    only carry ``fe80::``), so it is not an active interface.
    """
    if ipv4:
        return True
    if not ipv6:
        return False
    try:
        parsed = ipaddress.ip_address(ipv6)
    except ValueError:
        return False
    return not parsed.is_link_local


def _detect_link_states() -> dict[str, bool] | None:
    """Read the carrier state of every interface, ``None`` when unavailable."""
    system = platform.system()
    if system == "Darwin":
        output = _run_helper_command(["ifconfig", "-a"], LINK_STATE_TIMEOUT_SECONDS)
        if output is None:
            return None
        return _parse_macos_link_states(output)
    if system == "Linux":
        output = _run_helper_command(["ip", "-o", "link", "show"], LINK_STATE_TIMEOUT_SECONDS)
        if output is None:
            return None
        return _parse_linux_link_states(output)
    return None


def _parse_macos_link_states(output: str) -> dict[str, bool]:
    """Parse ``ifconfig -a`` into a mapping of interface name to carrier state.

    A port without a cable reports ``media: none`` and ``status: inactive``,
    a working port reports ``status: active``. Only an interface with a
    known status is part of the result, a broken line must not hide a
    working interface (R3-7).
    """
    states: dict[str, bool] = {}
    name: str | None = None
    active: bool | None = None
    media_ok = True

    for line in output.splitlines():
        if line[:1].strip() and "flags=" in line:
            # A new interface block starts, the previous one is complete.
            if name is not None and active is not None:
                states[name] = active and media_ok
            name = line.split(":", 1)[0].strip()
            active = None
            media_ok = True
            continue
        if name is None:
            continue
        stripped = line.strip()
        if stripped.startswith("status:"):
            active = stripped.split(":", 1)[1].strip() == "active"
        elif stripped.startswith("media:"):
            media_ok = stripped.split(":", 1)[1].strip() != "none"
    if name is not None and active is not None:
        states[name] = active and media_ok
    return states


def _parse_linux_link_states(output: str) -> dict[str, bool]:
    """Parse ``ip -o link show`` into a mapping of interface name to carrier state.

    ``state UP`` is an active carrier, ``state DOWN`` (and the similar
    states) is a port without a cable. Every other state is unknown and
    therefore not part of the result (R3-7).
    """
    states: dict[str, bool] = {}
    for line in output.splitlines():
        _number, _, rest = line.partition(":")
        name, _, rest = rest.partition(":")
        name = name.strip()
        if not name:
            continue
        match = re.search(r"\bstate\s+(\S+)", rest)
        if not match:
            continue
        state = match.group(1).upper()
        if state == "UP":
            states[name] = True
        elif state in ("DOWN", "NOTPRESENT", "LOWERLAYERDOWN"):
            states[name] = False
    return states


def _run_helper_command(args: list[str], timeout: float) -> str | None:
    """Run a helper command with a short timeout, ``None`` when it fails."""
    try:
        result = subprocess.run(
            args,
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError, TimeoutError):
        return None
    if result.returncode != 0:
        return None
    return result.stdout


def _first_ipv4(entries: list[Any]) -> str | None:
    for entry in entries:
        if entry.family == socket.AF_INET:
            address = entry.address.split("%")[0]
            if address.startswith("127."):
                continue
            return address
    return None


def _best_ipv6(entries: list[Any]) -> str | None:
    link_local: str | None = None
    for entry in entries:
        if entry.family != socket.AF_INET6:
            continue
        address = entry.address.split("%")[0]
        if not address or address == "::1":
            continue
        try:
            parsed = ipaddress.ip_address(address)
        except ValueError:
            continue
        if parsed.is_link_local:
            if link_local is None:
                link_local = address
            continue
        return address
    return link_local


def _public_ipv6(primary: InterfaceInfo | None) -> str | None:
    """The public IPv6 of the primary interface, when it owns a global address."""
    if primary is None or not primary.ipv6:
        return None
    try:
        parsed = ipaddress.ip_address(primary.ipv6)
    except ValueError:
        return None
    if parsed.version != 6 or not parsed.is_global:
        return None
    return primary.ipv6


def _public_ipv4() -> str | None:
    """Return the cached public IPv4 address and refresh it in the background."""
    _PUBLIC_IP.start_refresh(time.monotonic())
    return _PUBLIC_IP.cached()


def _fetch_public_ip() -> str | None:
    """Query the public IP endpoints in order and return the first valid answer."""
    for url, kind in PUBLIC_IP_ENDPOINTS:
        body = _request_body(url)
        if body is None:
            continue
        candidate = _parse_public_ip(body, kind)
        if candidate:
            return candidate
    return None


def _request_body(url: str) -> str | None:
    """Fetch an endpoint with the module private opener (R2-1)."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with _OPENER.open(request, timeout=PUBLIC_IP_TIMEOUT_SECONDS) as response:
            body = response.read(512).decode("utf-8", "replace")
            final_url = getattr(response, "url", None)
    except (urllib.error.URLError, OSError, ValueError):
        return None
    if isinstance(final_url, str) and not _is_allowed_endpoint_url(final_url):
        return None
    return body


def _parse_public_ip(body: str, kind: str) -> str | None:
    """Validate a response body as a plain IPv4 address (NFR-6).

    Only a single IPv4 address is accepted: an IPv6 address, a body with
    several lines or any other text makes the endpoint fail.
    """
    text = body.strip()
    if kind == "trace":
        for line in text.splitlines():
            key, _, value = line.partition("=")
            if key.strip() == "ip":
                text = value.strip()
                break
    try:
        address = ipaddress.IPv4Address(text)
    except ValueError:
        return None
    return str(address)


def _default_interface() -> str | None:
    """Return the default route interface without blocking the refresh loop."""
    return _DEFAULT_INTERFACE_RESOLVER.name()


def _detect_default_interface() -> str | None:
    """Authoritative default route lookup, only used by the background worker."""
    system = platform.system()
    if system == "Darwin":
        name = _default_interface_macos()
    elif system == "Linux":
        name = _default_interface_linux()
    else:
        name = None
    if name:
        return name

    return _default_route_interface()


def _default_interface_macos() -> str | None:
    output = _run_helper_command(
        ["route", "-n", "get", "default"], DEFAULT_INTERFACE_TIMEOUT_SECONDS
    )
    if output is None:
        return None
    for line in output.splitlines():
        stripped = line.strip()
        if stripped.startswith("interface:"):
            return stripped.split(":", 1)[1].strip()
    return None


def _default_interface_linux(path: str = "/proc/net/route") -> str | None:
    """Pick the default route with the lowest metric from ``/proc/net/route``."""
    try:
        with open(path, encoding="utf-8") as route_file:
            lines = route_file.read().splitlines()
    except OSError:
        return None

    best_name: str | None = None
    best_metric: int | None = None
    for line in lines[1:]:
        fields = line.split()
        if len(fields) < 7:
            continue
        if fields[1] != "00000000":
            continue
        try:
            flags = int(fields[3], 16)
            metric = int(fields[6])
        except ValueError:
            continue
        if not flags & RTF_UP or not flags & RTF_GATEWAY:
            continue
        if best_metric is None or metric < best_metric:
            best_name = fields[0]
            best_metric = metric
    return best_name


def _default_route_interface() -> str | None:
    """Interface of the default route via a connectionless UDP socket."""
    local_address = _default_route_ipv4()
    if not local_address:
        return None
    return _interface_for_ipv4(local_address)


def _default_route_ipv4() -> str | None:
    """Local address of the default route via a connectionless UDP socket."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("8.8.8.8", 80))
        return sock.getsockname()[0]
    except OSError:
        return None
    finally:
        sock.close()


def _interface_is_up(name: str) -> bool:
    """Whether the named interface is still present and up."""
    try:
        stats = psutil.net_if_stats()
    except OSError:
        return False
    state = stats.get(name)
    return state is not None and bool(state.isup)


def _interface_for_ipv4(address: str) -> str | None:
    try:
        addresses = psutil.net_if_addrs()
    except OSError:
        return None
    for name, entries in addresses.items():
        for entry in entries:
            if entry.family == socket.AF_INET and entry.address == address:
                return name
    return None


def format_bytes(value: int | float | None) -> str:
    """Format a byte count with 1024 based units (FR-2.4)."""
    if value is None:
        return "N/A"
    size = float(value)
    if size < 0:
        size = 0.0
    if size < 1024:
        return f"{int(size)} B"
    if size < 1024**2:
        return f"{size / 1024:.1f} KB"
    if size < 1024**3:
        return f"{size / 1024**2:.1f} MB"
    return f"{size / 1024**3:.1f} GB"


def format_rate(value: float | None) -> str:
    """Format a per second rate (FR-2.4)."""
    if value is None:
        return "N/A"
    return f"{format_bytes(value)}/s"


#: Aliases matching the helper names used in the requirements document.
_format_bytes = format_bytes
_format_rate = format_rate
