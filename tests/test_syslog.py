"""The tests of the Log panel: the source, the cache, the truncation."""

from __future__ import annotations

import pathlib
import subprocess
import threading
import time

import pytest

from gpu_clock import syslog


# --- the source of the log ---------------------------------------------------


def _fake_run(monkeypatch, output: str = "", returncode: int = 0, calls: list | None = None):
    """Replace the log command and record how it is called."""

    def run(args, **kwargs):
        if calls is not None:
            calls.append((args, kwargs))
        return subprocess.CompletedProcess(args, returncode, output, "")

    monkeypatch.setattr(syslog.subprocess, "run", run)


def test_the_macos_source_uses_the_log_command(monkeypatch):
    """FR-4.2/AC-38: macOS reads the unified log."""
    calls: list = []
    _fake_run(monkeypatch, "2026-11-27 12:01:02.000 E  kernel[0:1] message\n", calls=calls)
    monkeypatch.setattr(syslog.platform, "system", lambda: "Darwin")

    lines, error = syslog.fetch_log_lines()

    assert error is None
    assert lines
    args, kwargs = calls[0]
    assert args[0] == "log"
    assert "show" in args
    assert "--style" in args and "compact" in args
    # NFR-9/NFR-10: a timeout, no shell, the output is captured.
    assert kwargs["timeout"] == syslog.LOG_TIMEOUT_SECONDS
    assert kwargs["timeout"] <= 2.0
    assert "shell" not in kwargs or kwargs["shell"] is False


def test_the_linux_source_uses_the_journal(monkeypatch):
    """FR-4.2: Linux reads the journal."""
    calls: list = []
    _fake_run(monkeypatch, "2026-11-27T12:01:02+0800 host sshd[1]: hello\n", calls=calls)
    monkeypatch.setattr(syslog.platform, "system", lambda: "Linux")

    lines, error = syslog.fetch_log_lines()

    assert error is None
    assert lines
    args, _kwargs = calls[0]
    assert args[0] == "journalctl"
    assert "-n" in args and str(syslog.LOG_LINE_COUNT) in args
    assert "--no-pager" in args


def test_the_linux_source_falls_back_to_the_system_log(monkeypatch):
    """FR-4.2: without a journal the system log file is read."""
    _fake_run(monkeypatch, "", returncode=1)
    monkeypatch.setattr(syslog.platform, "system", lambda: "Linux")
    monkeypatch.setattr(
        syslog,
        "read_syslog_tail",
        lambda path=syslog.SYSLOG_PATH: (syslog.LogLine("12:01:02 hello", ""),),
    )

    lines, error = syslog.fetch_log_lines()

    assert error is None
    assert [line.text for line in lines] == ["12:01:02 hello"]


def test_every_source_failing_gives_n_a(monkeypatch):
    """FR-4.3: the panel shows N/A, nothing bubbles up."""
    _fake_run(monkeypatch, "", returncode=1)
    monkeypatch.setattr(syslog.platform, "system", lambda: "Linux")
    monkeypatch.setattr(syslog, "read_syslog_tail", lambda path=syslog.SYSLOG_PATH: None)

    lines, error = syslog.fetch_log_lines()

    assert lines == ()
    assert error


def test_a_timeout_is_caught(monkeypatch):
    """AC-40: a hanging command does not freeze the panel."""

    def slow_run(args, **kwargs):
        raise subprocess.TimeoutExpired(cmd=args, timeout=kwargs.get("timeout", 1))

    monkeypatch.setattr(syslog.subprocess, "run", slow_run)
    monkeypatch.setattr(syslog.platform, "system", lambda: "Darwin")

    lines, error = syslog.fetch_log_lines()

    assert lines == ()
    assert error


def test_a_missing_command_is_caught(monkeypatch):
    """FR-4.3: a missing command degrades to N/A."""

    def missing_run(args, **kwargs):
        raise OSError("no such file")

    monkeypatch.setattr(syslog.subprocess, "run", missing_run)
    monkeypatch.setattr(syslog.platform, "system", lambda: "Darwin")

    lines, error = syslog.fetch_log_lines()

    assert lines == ()
    assert error


def test_the_system_log_file_is_read_only(monkeypatch, tmp_path):
    """FR-4.3/AC-44: the file is opened for reading, never for writing."""
    path = tmp_path / "syslog"
    path.write_text("Nov 27 12:01:02 host sshd[1]: hello\n", encoding="utf-8")

    lines = syslog.read_syslog_tail(str(path))

    assert lines is not None
    assert lines[0].text.endswith("hello")
    assert path.read_text(encoding="utf-8") == "Nov 27 12:01:02 host sshd[1]: hello\n"


def test_an_unreadable_system_log_gives_nothing(monkeypatch, tmp_path):
    """FR-4.3: a file that cannot be read gives nothing, no exception."""
    assert syslog.read_syslog_tail(str(tmp_path / "missing")) is None


# --- the cache ---------------------------------------------------------------


def test_the_cache_is_not_refreshed_before_the_ttl(monkeypatch):
    """AC-39/FR-4.5: the command runs once per TTL, not once per tick."""
    calls: list = []
    _fake_run(monkeypatch, "2026-11-27 12:01:02.000 E  kernel[0:1] message\n", calls=calls)
    monkeypatch.setattr(syslog.platform, "system", lambda: "Darwin")

    cache = syslog._LogCache()
    # The same clock as the cache uses, the TTL is measured with it.
    now = time.monotonic()
    cache.start_refresh(now)
    assert _wait_until(lambda: len(calls) == 1)

    cache.start_refresh(now + 1.0)
    cache.start_refresh(now + 4.0)
    assert len(calls) == 1

    cache.start_refresh(now + syslog.LOG_TTL_SECONDS + 1)
    assert _wait_until(lambda: len(calls) == 2)


def test_only_one_fetch_runs_at_a_time(monkeypatch):
    """FR-4.5: the same moment only one fetch is running."""
    release = threading.Event()
    calls: list = []

    def slow_run(args, **kwargs):
        calls.append(args)
        release.wait(2.0)
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(syslog.subprocess, "run", slow_run)
    monkeypatch.setattr(syslog.platform, "system", lambda: "Darwin")

    cache = syslog._LogCache()
    cache.start_refresh(100.0)
    cache.start_refresh(100.0)
    cache.start_refresh(200.0)

    assert len(calls) == 1
    release.set()


def test_an_answer_of_an_older_generation_is_dropped(monkeypatch):
    """The answer of a fetch that is not the current one is dropped."""
    release = threading.Event()
    calls: list = []

    def slow_run(args, **kwargs):
        calls.append(args)
        release.wait(2.0)
        return subprocess.CompletedProcess(args, 0, "2026-11-27 12:01:02.000 E  k[0:1] old\n", "")

    monkeypatch.setattr(syslog.subprocess, "run", slow_run)
    monkeypatch.setattr(syslog.platform, "system", lambda: "Darwin")

    cache = syslog._LogCache()
    cache.start_refresh(100.0)
    assert _wait_until(lambda: len(calls) == 1)
    # A new generation starts while the first one is still running.
    cache._generation += 1
    cache.start_refresh(200.0)
    release.set()

    assert cache.snapshot().lines == ()


def test_the_collection_returns_at_once(monkeypatch):
    """NFR-9: the refresh loop never waits for the command."""

    def slow_run(args, **kwargs):
        time.sleep(0.5)
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(syslog.subprocess, "run", slow_run)
    monkeypatch.setattr(syslog.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(syslog, "_CACHE", syslog._LogCache())

    started = time.perf_counter()
    info = syslog.collect_log_lines()
    elapsed = (time.perf_counter() - started) * 1000

    assert elapsed < 50, f"the collection waited {elapsed:.1f} ms"
    assert info.lines == ()


# --- the lines ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "level"),
    [
        ("2026-11-27 12:01:02.000 E  kernel[0:1] something failed", syslog.LEVEL_ERROR),
        ("12:01:02 host app[1]: a warning happened", syslog.LEVEL_WARNING),
        ("12:01:02 host app[1]: some info", syslog.LEVEL_INFO),
        ("12:01:02 host app[1]: plain message", syslog.LEVEL_NONE),
    ],
)
def test_the_level_is_detected(text, level):
    """FR-4.4/AC-43: the level decides the colour of the line."""
    assert syslog.parse_log_line(text).level == level


def test_the_line_keeps_the_time_and_the_message():
    """FR-4.2/Q-16: the time and the message, no host and no command name."""
    line = syslog.parse_log_line(
        "2026-11-27 12:01:02.123 E  kernel[0:1eaaad2] the message body"
    )

    assert line.text == "12:01:02 the message body"
    assert "kernel" not in line.text
    assert line.level == syslog.LEVEL_ERROR


def test_a_long_line_is_cut_off():
    """FR-4.4/AC-42: a long line ends with an ellipsis."""
    text = "x" * 200

    cut = syslog.truncate_log_line(text, 40)

    assert len(cut) == 40
    assert cut.endswith("…")
    assert syslog.truncate_log_line("short", 40) == "short"


def test_only_the_newest_lines_are_kept():
    """FR-4.7: the newest ten lines, nothing more."""
    output = "".join(f"12:01:{index:02d} host app[1]: line {index}\n" for index in range(30))

    lines = syslog.parse_log_output(output)

    assert len(lines) == syslog.LOG_LINE_COUNT
    assert lines[-1].text.endswith("line 29")


# --- the privacy -------------------------------------------------------------


def test_the_module_never_writes_and_never_uploads():
    """FR-4.6/AC-44: no write access to the log, no network call."""
    source = pathlib.Path(syslog.__file__).read_text(encoding="utf-8")

    assert 'open(path, "w"' not in source
    assert 'open(path, "a"' not in source
    assert "urllib" not in source
    assert "requests" not in source
    assert "socket" not in source


def _wait_until(predicate, timeout: float = 2.0) -> bool:
    """Wait for a background worker."""
    deadline = time.perf_counter() + timeout
    while time.perf_counter() < deadline:
        if predicate():
            return True
        time.sleep(0.005)
    return predicate()
