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
import os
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

#: The bytes that are read in addition to the limit. They make it possible to
#: find the head of a record that the cut of the tail cuts in half (D4).
MAX_OUTPUT_SLACK_BYTES = 64 * 1024

#: The windows of the macOS log, a short one first (D5, the output of a
#: minute is megabytes), the longer one when the short one is too quiet.
MACOS_LOG_WINDOWS = ("10s", "1m")

#: The file that is read when there is no journal (FR-4.2).
SYSLOG_PATH = "/var/log/syslog"

#: The bytes of the system log file that are read. The file can be big, only
#: the last records are needed (NFR-9).
LOG_FILE_TAIL_BYTES = 64 * 1024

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

#: The same rule on the raw bytes, it finds the records inside the tail of
#: the output (D4).
_RECORD_START_BYTES_RE = re.compile(
    rb"^(?:\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}"
    rb"|[A-Z][a-z]{2}\s+\d{1,2}\s+\d{2}:\d{2}:\d{2})",
    re.MULTILINE,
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
    dropped. The header is only a header before the first record: a
    continuation line that starts with the same word belongs to the record
    above it (D3, AC-37).
    """
    records: list[str] = []
    seen_record = False
    for raw in output.splitlines():
        text = raw.strip()
        if not text:
            continue
        if not seen_record and _is_header(text):
            # The table header, it stands in front of the first record.
            continue
        if _is_record_start(text):
            records.append(text)
            seen_record = True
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
    enough for a busy machine. A quiet machine gets the longer window. The
    records of the short window stay when the longer window has nothing to
    add (D3, AC-37).
    """
    lines: tuple[LogLine, ...] = ()
    for window in MACOS_LOG_WINDOWS:
        if _SHUTDOWN.is_set():
            # The program exits, no new command is started (D2).
            break
        output = _run_log_command(["log", "show", "--last", window, "--style", "compact"])
        if output is None:
            # The command failed or timed out, the old records stay.
            continue
        candidates = parse_log_output(output)
        if len(candidates) > len(lines):
            # Only more records replace the ones that are already there.
            lines = candidates
        if len(lines) >= LOG_LINE_COUNT:
            break
    return lines


def _run_log_command(args: list[str]) -> str | None:
    """Run the log command, only the tail of the output is kept (D4).

    The helper is started with ``Popen``, so that this module owns the handle:
    only this process is terminated when the program exits, a process that
    somebody else started with the same name stays alive (D2).
    """
    process = _start_helper(args)
    if process is None:
        return None

    timer = threading.Timer(LOG_TIMEOUT_SECONDS, _terminate_process, args=(process,))
    timer.daemon = True
    try:
        timer.start()
    except RuntimeError:
        # The timer could not be started, the helper is stopped right away so
        # that it does not stay behind without a timeout (D2).
        _terminate_process(process)
        _unregister_process(process)
        return None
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


def _start_helper(args: list[str]) -> subprocess.Popen | None:
    """Start the helper and register it in one critical section (D2).

    The check of the shutdown flag, the start of the process and the
    registration of the handle happen under the same lock as the cleanup at
    the exit. A helper can therefore never be started behind the back of the
    cleanup and stay behind as an orphan (D2, AC-37).
    """
    with _HELPER_LOCK:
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
        _HELPER_PROCESSES.add(process)
        if _SHUTDOWN.is_set():
            # The cleanup ran while the process was started, it is stopped
            # right away (D2).
            _terminate_process(process)
            _HELPER_PROCESSES.discard(process)
            return None
        return process


def _read_tail(stream, limit: int) -> str:
    """Read a stream and keep the last bytes of it (D4).

    The command may write megabytes, only the tail is kept in the memory.
    The tail is exactly the last ``limit`` bytes. A little more is read, so
    that a record that the cut cuts in half can be found again.
    """
    if stream is None:
        return ""
    if limit <= 0:
        return ""
    keep = limit + MAX_OUTPUT_SLACK_BYTES
    buffer = bytearray()
    try:
        while True:
            chunk = stream.read(65536)
            if not chunk:
                break
            buffer.extend(chunk)
            if len(buffer) > keep:
                # Only the tail is kept, the command may write megabytes.
                del buffer[: len(buffer) - keep]
    except (OSError, ValueError):
        pass
    finally:
        try:
            stream.close()
        except (OSError, ValueError):
            pass
    return _cut_at_record(bytes(buffer), limit)


def _cut_at_record(data: bytes, limit: int) -> str:
    """Cut the data at the start of a record (D4).

    The cut of the tail may fall into a record. The head of that record is
    before the cut, the parser would drop the record without it. When the
    newest record was cut in half, the cut moves back to its head, at most
    ``MAX_OUTPUT_SLACK_BYTES`` further (D4, AC-37).
    """
    if len(data) <= limit:
        return data.decode("utf-8", "replace")

    boundary = len(data) - limit
    starts = [match.start() for match in _RECORD_START_BYTES_RE.finditer(data)]
    if starts and starts[-1] < boundary:
        # The newest record was cut in half, the cut moves back to its head.
        boundary = starts[-1]
    return data[boundary:].decode("utf-8", "replace")


#: The helper processes that this module started. Only these handles are
#: terminated when the program exits (D2).
_HELPER_PROCESSES: set[subprocess.Popen] = set()
_HELPER_LOCK = threading.RLock()

#: Set when the program exits. No helper is started after that, a worker that
#: is still running must not open a new command (D2).
_SHUTDOWN = threading.Event()


def _register_process(process: subprocess.Popen) -> None:
    with _HELPER_LOCK:
        if _SHUTDOWN.is_set():
            # The program is on its way out, the helper is stopped right away.
            _terminate_process(process)
            return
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

    The flag and the cleanup happen under the same lock as the start of a
    helper. A worker that is still running can therefore neither start a new
    command after the cleanup nor register a helper behind its back (D2).
    """
    with _HELPER_LOCK:
        _SHUTDOWN.set()
        processes = list(_HELPER_PROCESSES)
        _HELPER_PROCESSES.clear()
    for process in processes:
        _terminate_process(process)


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
    """The last lines of the system log file, read only (FR-4.3).

    The file is read from the end, only the last records are needed. The
    records are read like the records of a command: a line with a timestamp
    starts a record, a line without one continues it (D3, AC-37).
    """
    try:
        with open(path, "rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            start = max(0, size - LOG_FILE_TAIL_BYTES)
            handle.seek(start)
            data = handle.read()
    except OSError:
        return None

    text = data.decode("utf-8", "replace")
    lines = text.splitlines()
    if start > 0 and lines:
        # The first line may be cut off, it is not a record.
        lines = lines[1:]
    return parse_log_output("\n".join(lines))
