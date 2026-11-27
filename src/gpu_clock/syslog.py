"""The latest lines of the local run log (FR-4).

The log is read only, it is never written, never stored on disk and never
sent anywhere (FR-4.6). The lines live in a memory cache, a background
thread refreshes them when the cache is due (FR-4.5); the refresh loop never
runs the helper command itself (NFR-9).

The source depends on the platform: ``log show`` on macOS, ``journalctl``
with the system log as the fallback on Linux (FR-4.2).
"""

from __future__ import annotations

import atexit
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

#: The longest message that is kept in the cache (NFR-9, D4). The limit is
#: applied while parsing, the cache never holds more than this.
MAX_LOG_MESSAGE_LENGTH = 512

#: The bytes of the command output that are read (NFR-9, D4). Only the tail
#: of the output is kept, the command may write megabytes.
MAX_OUTPUT_BYTES = 2 * 1024 * 1024

#: The windows of the macOS log, a short one first (D5, the output of a
#: minute is megabytes), the longer one when the short one is too quiet.
MACOS_LOG_WINDOWS = ("10s", "1m")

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

#: A record of the log starts with a timestamp, a line without one continues
#: the record above it (D3).
_RECORD_START_RE = re.compile(
    r"^(?:\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}"
    r"|[A-Z][a-z]{2}\s+\d{1,2}\s+\d{2}:\d{2}:\d{2})"
)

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

    # The line is cut off here, the cache never holds a long message (D4).
    text = truncate_log_line(f"{time_text} {message}".strip(), MAX_LOG_MESSAGE_LENGTH)

    return LogLine(text=text, level=level)


def _is_record_start(text: str) -> bool:
    """Whether a line starts a new record (D3)."""
    return bool(_RECORD_START_RE.match(text))


def _is_header(text: str) -> bool:
    """The table header of the compact style and the markers of journalctl."""
    return text.startswith("Timestamp") or text.startswith("--")


def parse_log_output(output: str, limit: int = LOG_LINE_COUNT) -> tuple[LogLine, ...]:
    """The newest records of a command output (FR-4.7, D3).

    A record starts with a timestamp, a line without one continues the record
    above it. The table header of the compact style is not a record and is
    dropped.
    """
    records: list[str] = []
    for raw in output.splitlines():
        text = raw.strip()
        if not text or _is_header(text):
            continue
        if _is_record_start(text):
            records.append(text)
        elif records:
            # A continuation line belongs to the record above it.
            records[-1] = f"{records[-1]} {text}"
    return tuple(parse_log_line(record) for record in records[-limit:])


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
        lines = _fetch_macos_lines()
        if not lines:
            return (), "the log command failed"
        return lines, None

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


def _fetch_macos_lines() -> tuple[LogLine, ...]:
    """The macOS log, a short window first (D5).

    The window of a minute writes megabytes, the window of ten seconds is
    enough for a busy machine. A quiet machine gets the longer window.
    """
    lines: tuple[LogLine, ...] = ()
    for window in MACOS_LOG_WINDOWS:
        if _SHUTDOWN.is_set():
            # The program exits, no new command is started (D2).
            break
        output = _run_log_command(["log", "show", "--last", window, "--style", "compact"])
        if output is None:
            continue
        lines = parse_log_output(output)
        if len(lines) >= LOG_LINE_COUNT:
            break
    return lines


def _run_log_command(args: list[str]) -> str | None:
    """Run the log command, only the tail of the output is kept (D4).

    The helper is started with ``Popen``, so that this module owns the handle:
    only this process is terminated when the program exits, a process that
    somebody else started with the same name stays alive (D2).
    """
    if _SHUTDOWN.is_set():
        # The program is on its way out, no new helper is started (D2).
        return None
    try:
        process = subprocess.Popen(
            args,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            shell=False,
        )
    except OSError:
        return None

    _register_process(process)
    timer = threading.Timer(LOG_TIMEOUT_SECONDS, _terminate_process, args=(process,))
    timer.daemon = True
    timer.start()
    try:
        output = _read_tail(process.stdout, MAX_OUTPUT_BYTES)
        process.wait(timeout=LOG_TIMEOUT_SECONDS + 0.5)
    except (OSError, subprocess.SubprocessError, TimeoutError):
        _terminate_process(process)
        return None
    finally:
        timer.cancel()
        _unregister_process(process)

    if process.returncode != 0:
        return None
    return output


def _read_tail(stream, limit: int) -> str:
    """Read a stream and keep the last bytes of it (D4).

    The command may write megabytes, only the tail is kept in the memory.
    """
    if stream is None:
        return ""
    if limit <= 0:
        return ""
    chunks: list[bytes] = []
    size = 0
    try:
        while True:
            chunk = stream.read(65536)
            if not chunk:
                break
            chunks.append(chunk)
            size += len(chunk)
            while size > limit and len(chunks) > 1:
                size -= len(chunks.pop(0))
    except (OSError, ValueError):
        pass
    finally:
        try:
            stream.close()
        except (OSError, ValueError):
            pass
    data = b"".join(chunks)
    if len(data) > limit:
        # The last block alone may be bigger than the limit.
        data = data[-limit:]
    return data.decode("utf-8", "replace")


#: The helper processes that this module started. Only these handles are
#: terminated when the program exits (D2).
_HELPER_PROCESSES: set[subprocess.Popen] = set()
_HELPER_LOCK = threading.Lock()

#: Set when the program exits. No helper is started after that, a worker that
#: is still running must not open a new command (D2).
_SHUTDOWN = threading.Event()


def _register_process(process: subprocess.Popen) -> None:
    if _SHUTDOWN.is_set():
        # The program is on its way out, the helper is stopped right away.
        _terminate_process(process)
        return
    with _HELPER_LOCK:
        _HELPER_PROCESSES.add(process)


def _unregister_process(process: subprocess.Popen) -> None:
    with _HELPER_LOCK:
        _HELPER_PROCESSES.discard(process)


def terminate_helper_processes() -> None:
    """Stop the helper processes that this module started (D2).

    Only the handles that this module owns are stopped. A process that
    somebody else started with the same name is never touched.
    """
    with _HELPER_LOCK:
        processes = list(_HELPER_PROCESSES)
        _HELPER_PROCESSES.clear()
    for process in processes:
        _terminate_process(process)


def shutdown() -> None:
    """Stop the helpers when the program exits (D2).

    The flag keeps a worker that is still running from opening a new command
    after the cleanup.
    """
    _SHUTDOWN.set()
    terminate_helper_processes()


def _terminate_process(process: subprocess.Popen) -> None:
    """Stop one helper process, a short wait first, then kill."""
    if process.poll() is not None:
        return
    try:
        process.terminate()
    except (OSError, ValueError):
        return
    try:
        process.wait(timeout=0.2)
    except subprocess.TimeoutExpired:
        try:
            process.kill()
        except (OSError, ValueError):
            pass


atexit.register(shutdown)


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
