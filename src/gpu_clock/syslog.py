"""The latest lines of the local run log (FR-4).

The log is read only, it is never written, never stored on disk and never
sent anywhere (FR-4.6). The lines live in a memory cache, a background
thread refreshes them when the cache is due (FR-4.5); the refresh loop never
runs the helper command itself (NFR-9).

The source depends on the platform: ``log show`` on macOS, ``journalctl``
with the system log as the fallback on Linux (FR-4.2).
"""

from __future__ import annotations

from dataclasses import dataclass
import platform
import re
import subprocess
import threading
import time


#: How long a log answer is reused before a new one is fetched (Q-10).
LOG_TTL_SECONDS = 8.0

#: The timeout of the log command (NFR-9).
LOG_TIMEOUT_SECONDS = 2.0

#: The number of lines that are shown (FR-4.7).
LOG_LINE_COUNT = 10

#: The longest line that is kept (FR-4.4).
MAX_LOG_LINE_LENGTH = 120

#: The file that is read when there is no journal (FR-4.2).
SYSLOG_PATH = "/var/log/syslog"

LEVEL_ERROR = "error"
LEVEL_WARNING = "warning"
LEVEL_INFO = "info"
LEVEL_DEBUG = "debug"
LEVEL_NONE = ""

#: The level of a line, the style of the panel follows it (FR-4.4).
LEVEL_STYLES = {
    LEVEL_ERROR: "bold red",
    LEVEL_WARNING: "yellow",
    LEVEL_INFO: "white",
    LEVEL_DEBUG: "dim",
    LEVEL_NONE: "white",
}

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TIME_RE = re.compile(r"^\d{2}:\d{2}:\d{2}")
_ISO_TIME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}")
_MONTH_RE = re.compile(r"^[A-Z][a-z]{2}$")

#: The level codes of the compact style of macOS.
_LEVEL_CODES = {
    "E": LEVEL_ERROR,
    "F": LEVEL_ERROR,
    "Df": LEVEL_DEBUG,
    "I": LEVEL_INFO,
    "A": LEVEL_NONE,
    "Ac": LEVEL_NONE,
}

_ERROR_WORDS = ("error", "err", "critical", "crit", "fatal", "fault")
_WARNING_WORDS = ("warning", "warn")
_INFO_WORDS = ("info", "notice")
_DEBUG_WORDS = ("debug", "trace")


@dataclass(frozen=True)
class LogLine:
    """A single log line with the level that was read from it."""

    text: str
    level: str = LEVEL_NONE


@dataclass(frozen=True)
class LogInfo:
    """The lines of the run log."""

    available: bool
    error: str | None
    lines: tuple[LogLine, ...]


def detect_level(text: str) -> str:
    """The level of a log line, empty when it cannot be read (FR-4.4)."""
    lowered = text.lower()
    for words, level in (
        (_ERROR_WORDS, LEVEL_ERROR),
        (_WARNING_WORDS, LEVEL_WARNING),
        (_INFO_WORDS, LEVEL_INFO),
        (_DEBUG_WORDS, LEVEL_DEBUG),
    ):
        for word in words:
            if re.search(rf"\b{word}\b", lowered):
                return level
    return LEVEL_NONE


def truncate_log_line(text: str, limit: int = MAX_LOG_LINE_LENGTH) -> str:
    """A long line is cut off, it never wraps (FR-4.4)."""
    if limit <= 0 or len(text) <= limit:
        return text
    return text[: max(0, limit - 1)] + "…"


def parse_log_line(raw: str) -> LogLine:
    """Split a raw log line into the time and the message (FR-4.2).

    The source of the line (the host, the process) is not part of the panel
    (Q-16), only the time and the message are shown.
    """
    text = raw.rstrip()
    if not text.strip():
        return LogLine("", LEVEL_NONE)

    tokens = text.split()
    index = 0
    time_text = ""

    if (
        index + 1 < len(tokens)
        and _DATE_RE.match(tokens[index])
        and _TIME_RE.match(tokens[index + 1])
    ):
        time_text = tokens[index + 1][:8]
        index += 2
    elif index < len(tokens) and _ISO_TIME_RE.match(tokens[index]):
        time_text = tokens[index][11:19]
        index += 1
    elif index < len(tokens) and _TIME_RE.match(tokens[index]):
        time_text = tokens[index][:8]
        index += 1
    elif (
        index + 2 < len(tokens)
        and _MONTH_RE.match(tokens[index])
        and _TIME_RE.match(tokens[index + 2])
    ):
        time_text = tokens[index + 2][:8]
        index += 3

    level = LEVEL_NONE
    if index < len(tokens) and tokens[index] in _LEVEL_CODES:
        level = _LEVEL_CODES[tokens[index]]
        index += 1

    # The message starts behind the process field of the line.
    for offset in range(index, min(index + 2, len(tokens))):
        if "[" in tokens[offset]:
            index = offset + 1
            break

    message = " ".join(tokens[index:]).strip()
    if not level:
        level = detect_level(message)

    return LogLine(text=f"{time_text} {message}".strip(), level=level)


def parse_log_output(output: str, limit: int = LOG_LINE_COUNT) -> tuple[LogLine, ...]:
    """The last lines of a command output, the newest ones first in the list."""
    raw_lines = [line for line in output.splitlines() if line.strip()]
    return tuple(parse_log_line(line) for line in raw_lines[-limit:])


class _LogCache:
    """The cached log lines, refreshed by a background thread (FR-4.5)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._lines: tuple[LogLine, ...] = ()
        self._error: str | None = None
        self._checked_at: float = 0.0
        self._in_flight = False
        self._generation = 0
        self._completed = threading.Event()

    def snapshot(self) -> LogInfo:
        """The cached lines, the call never waits for the command."""
        with self._lock:
            return LogInfo(
                available=self._error is None,
                error=self._error,
                lines=self._lines,
            )

    def start_refresh(self, now: float) -> None:
        """Start a fetch when the cache is due, only one fetch at a time."""
        with self._lock:
            if self._in_flight:
                return
            if self._checked_at and now - self._checked_at < LOG_TTL_SECONDS:
                # The cached answer is still valid (FR-4.5).
                return
            self._in_flight = True
            self._generation += 1
            generation = self._generation
            self._completed.clear()

        thread = threading.Thread(
            target=self._worker,
            args=(generation,),
            name="nvclocktop-log",
            daemon=True,
        )
        try:
            thread.start()
        except RuntimeError:
            # The thread could not be started, the next tick may try again.
            with self._lock:
                self._in_flight = False
                self._checked_at = now - LOG_TTL_SECONDS

    def wait(self, timeout: float) -> LogInfo:
        """Wait for a running fetch, used by the one shot mode."""
        with self._lock:
            completed = self._completed
        completed.wait(timeout)
        return self.snapshot()

    def _worker(self, generation: int) -> None:
        try:
            lines, error = fetch_log_lines()
        except Exception as exc:  # noqa: BLE001 - a worker must never raise
            lines, error = (), f"log unavailable: {exc}"
        try:
            with self._lock:
                if generation == self._generation:
                    self._in_flight = False
                    self._lines = lines
                    self._error = error
                    self._checked_at = time.monotonic()
        finally:
            self._completed.set()


_CACHE = _LogCache()


def collect_log_lines() -> LogInfo:
    """The cached log lines, a background fetch starts when the cache is due.

    The call returns at once, the refresh loop never waits for the command
    (FR-4.5, NFR-9).
    """
    _CACHE.start_refresh(time.monotonic())
    return _CACHE.snapshot()


def wait_for_log_lines(timeout: float = 1.5) -> LogInfo:
    """Start (if due) and wait for the log lines, used by the one shot mode."""
    _CACHE.start_refresh(time.monotonic())
    return _CACHE.wait(timeout)


def fetch_log_lines() -> tuple[tuple[LogLine, ...], str | None]:
    """Read the log lines of the platform, the error is empty on success."""
    system = platform.system()
    if system == "Darwin":
        output = _run_log_command(
            ["log", "show", "--last", "1m", "--style", "compact"],
        )
        if output is None:
            return (), "the log command failed"
        return parse_log_output(output), None

    if system == "Linux":
        output = _run_log_command(
            ["journalctl", "-n", str(LOG_LINE_COUNT), "-o", "short-iso", "--no-pager"],
        )
        if output is not None:
            return parse_log_output(output), None
        lines = read_syslog_tail()
        if lines is None:
            return (), "no journal and no readable system log"
        return lines, None

    return (), f"the platform {system} has no log source"


def _run_log_command(args: list[str]) -> str | None:
    """Run the log command with a timeout, ``None`` when it fails."""
    try:
        result = subprocess.run(
            args,
            check=False,
            capture_output=True,
            text=True,
            timeout=LOG_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.SubprocessError, TimeoutError):
        return None
    if result.returncode != 0:
        return None
    return result.stdout


def read_syslog_tail(path: str = SYSLOG_PATH) -> tuple[LogLine, ...] | None:
    """The last lines of the system log file, read only (FR-4.3)."""
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            lines = handle.readlines()
    except OSError:
        return None
    return tuple(
        parse_log_line(line) for line in lines[-LOG_LINE_COUNT:] if line.strip()
    )
