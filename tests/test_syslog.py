"""The tests of the Log panel: the source, the cache, the truncation."""

from __future__ import annotations

import io
import pathlib
import subprocess
import threading
import time

import pytest

from gpu_clock import syslog


# --- the source of the log ---------------------------------------------------


class _FakeProcess:
    """A helper process that answers with a fixed output."""

    def __init__(self, args, output: str = "", returncode: int = 0) -> None:
        self.args = args
        self.stdout = io.BytesIO(output.encode("utf-8"))
        self.returncode = returncode
        self._alive = True
        self.terminated = False
        self.killed = False

    def poll(self):
        return None if self._alive else self.returncode

    def wait(self, timeout=None):
        self._alive = False
        return self.returncode

    def terminate(self):
        self.terminated = True
        self._alive = False

    def kill(self):
        self.killed = True
        self._alive = False


def _fake_popen(monkeypatch, output: str = "", returncode: int = 0, calls: list | None = None):
    """Replace the helper process and record how it is started."""

    def popen(args, **kwargs):
        if calls is not None:
            calls.append((args, kwargs))
        return _FakeProcess(args, output, returncode)

    monkeypatch.setattr(syslog.subprocess, "Popen", popen)


def test_the_macos_source_uses_the_log_command(monkeypatch):
    """FR-4.2/AC-38: macOS reads the unified log."""
    calls: list = []
    _fake_popen(monkeypatch, "2026-11-27 12:01:02.000 E  kernel[0:1] message\n", calls=calls)
    monkeypatch.setattr(syslog.platform, "system", lambda: "Darwin")

    lines, error = syslog.fetch_log_lines()

    assert error is None
    assert lines
    args, kwargs = calls[0]
    assert args[0] == "log"
    assert "show" in args
    assert "--style" in args and "compact" in args
    # NFR-10: a parameter list, no shell.
    assert "shell" not in kwargs or kwargs["shell"] is False
    # The timeout is kept at two seconds at the most (NFR-9).
    assert syslog.LOG_TIMEOUT_SECONDS <= 2.0


def test_the_short_window_is_used_first(monkeypatch):
    """D5: a short window first, the output of a minute is megabytes."""
    calls: list = []
    _fake_popen(
        monkeypatch,
        "".join(
            f"2026-11-27 12:01:{index:02d}.000 E  kernel[0:1] line {index}\n"
            for index in range(10)
        ),
        calls=calls,
    )
    monkeypatch.setattr(syslog.platform, "system", lambda: "Darwin")

    lines, error = syslog.fetch_log_lines()

    assert error is None
    assert len(lines) == 10
    assert len(calls) == 1
    assert "10s" in calls[0][0]


def test_the_longer_window_is_the_fallback(monkeypatch):
    """D5: a quiet machine gets the longer window."""
    calls: list = []
    _fake_popen(monkeypatch, "2026-11-27 12:01:02.000 E  kernel[0:1] only one\n", calls=calls)
    monkeypatch.setattr(syslog.platform, "system", lambda: "Darwin")

    lines, error = syslog.fetch_log_lines()

    assert error is None
    assert len(lines) == 1
    assert len(calls) == 2
    assert "10s" in calls[0][0]
    assert "1m" in calls[1][0]


def test_the_linux_source_uses_the_journal(monkeypatch):
    """FR-4.2: Linux reads the journal."""
    calls: list = []
    _fake_popen(monkeypatch, "2026-11-27T12:01:02+0800 host sshd[1]: hello\n", calls=calls)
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
    _fake_popen(monkeypatch, "", returncode=1)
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
    _fake_popen(monkeypatch, "", returncode=1)
    monkeypatch.setattr(syslog.platform, "system", lambda: "Linux")
    monkeypatch.setattr(syslog, "read_syslog_tail", lambda path=syslog.SYSLOG_PATH: None)

    lines, error = syslog.fetch_log_lines()

    assert lines == ()
    assert error


def test_a_missing_command_is_caught(monkeypatch):
    """FR-4.3: a missing command degrades to N/A."""

    def missing_popen(args, **kwargs):
        raise OSError("no such file")

    monkeypatch.setattr(syslog.subprocess, "Popen", missing_popen)
    monkeypatch.setattr(syslog.platform, "system", lambda: "Darwin")

    lines, error = syslog.fetch_log_lines()

    assert lines == ()
    assert error


def test_a_hanging_command_is_stopped(monkeypatch):
    """AC-40: a hanging command is stopped, the panel does not freeze."""

    class _HangingProcess(_FakeProcess):
        def wait(self, timeout=None):
            raise subprocess.TimeoutExpired(cmd=self.args, timeout=timeout or 0)

    def popen(args, **kwargs):
        return _HangingProcess(args)

    monkeypatch.setattr(syslog.subprocess, "Popen", popen)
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


# --- the cleanup of the helper -----------------------------------------------


def test_only_our_own_helper_is_terminated():
    """D2: the exit stops the helper that we started, nothing else."""
    sentinel = subprocess.Popen(
        ["/bin/sleep", "30"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )
    helper = subprocess.Popen(
        ["/bin/sleep", "30"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )
    try:
        syslog._register_process(helper)
        syslog.terminate_helper_processes()

        # The helper that this module started is gone.
        assert helper.poll() is not None
        # A process that somebody else started stays alive.
        assert sentinel.poll() is None
    finally:
        for process in (helper, sentinel):
            try:
                process.kill()
            except OSError:
                pass


def test_the_helper_registry_is_empty_after_the_cleanup():
    """D2: the registry does not keep the handles of a finished helper."""
    helper = subprocess.Popen(
        ["/bin/sleep", "30"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )
    try:
        syslog._register_process(helper)
        syslog.terminate_helper_processes()
        syslog._register_process(helper)
        syslog.terminate_helper_processes()

        assert helper.poll() is not None
    finally:
        try:
            helper.kill()
        except OSError:
            pass


def test_the_shutdown_stops_the_helper(monkeypatch):
    """D2: the exit stops the helper of this module, nothing else."""
    helper = subprocess.Popen(
        ["/bin/sleep", "30"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )
    sentinel = subprocess.Popen(
        ["/bin/sleep", "30"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )
    flag = threading.Event()
    monkeypatch.setattr(syslog, "_SHUTDOWN", flag)
    try:
        syslog._register_process(helper)
        syslog.shutdown()

        assert flag.is_set()
        assert helper.poll() is not None
        assert sentinel.poll() is None
    finally:
        for process in (helper, sentinel):
            try:
                process.kill()
            except OSError:
                pass


def test_no_helper_is_started_after_the_shutdown(monkeypatch):
    """D2: a worker that runs during the exit opens no new command.

    The fallback window of the macOS source must not start a second helper
    after the cleanup, that helper would stay behind as an orphan.
    """
    calls: list = []
    _fake_popen(monkeypatch, "2026-11-27 12:01:02.000 E  kernel[0:1] message\n", calls=calls)
    monkeypatch.setattr(syslog.platform, "system", lambda: "Darwin")
    flag = threading.Event()
    monkeypatch.setattr(syslog, "_SHUTDOWN", flag)

    # The program is on its way out.
    flag.set()
    lines, error = syslog.fetch_log_lines()

    assert calls == []
    assert lines == ()
    assert error


def test_a_helper_that_is_started_during_the_cleanup_does_not_stay_behind(monkeypatch):
    """D2: a helper that is started while the cleanup runs is stopped.

    The check of the shutdown flag, the start of the process and the
    registration of the handle are one critical section. The cleanup at the
    exit waits for it, a helper can therefore never be registered behind the
    back of the cleanup and stay behind as an orphan (D2).
    """
    started = threading.Event()
    release = threading.Event()
    helpers: list = []
    real_popen = subprocess.Popen

    def popen(args, **kwargs):
        # The worker holds the lock while the process is started.
        started.set()
        release.wait(3.0)
        process = real_popen(
            ["/bin/sleep", "30"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
        )
        helpers.append(process)
        return process

    monkeypatch.setattr(syslog.subprocess, "Popen", popen)
    flag = threading.Event()
    monkeypatch.setattr(syslog, "_SHUTDOWN", flag)

    worker = threading.Thread(target=syslog._run_log_command, args=(["log", "show"],))
    worker.start()
    assert started.wait(3.0), "the worker did not start the helper"

    # The cleanup runs while the worker starts the helper.
    cleanup = threading.Thread(target=syslog.shutdown)
    cleanup.start()
    time.sleep(0.05)
    release.set()
    worker.join(5)
    cleanup.join(5)

    assert helpers, "the helper was not started"
    for process in helpers:
        assert process.poll() is not None, "the helper is still running"
    assert not syslog._HELPER_PROCESSES
    assert flag.is_set()


def test_the_helper_is_stopped_when_the_timer_cannot_start(monkeypatch):
    """D2: a helper without a timeout is stopped right away."""
    helper = subprocess.Popen(
        ["/bin/sleep", "30"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
    )

    class _BrokenTimer:
        def __init__(self, *args, **kwargs):
            pass

        def start(self):
            raise RuntimeError("can't start new thread")

        def cancel(self):
            pass

    def popen(args, **kwargs):
        return helper

    monkeypatch.setattr(syslog.subprocess, "Popen", popen)
    monkeypatch.setattr(syslog.threading, "Timer", _BrokenTimer)
    flag = threading.Event()
    monkeypatch.setattr(syslog, "_SHUTDOWN", flag)
    try:
        output = syslog._run_log_command(["log", "show"])

        assert output is None
        assert helper.poll() is not None, "the helper is still running"
        assert not syslog._HELPER_PROCESSES
    finally:
        try:
            helper.kill()
        except OSError:
            pass


# --- the cache ---------------------------------------------------------------


def test_the_cache_is_not_refreshed_before_the_ttl(monkeypatch):
    """AC-39/FR-4.5: the command runs once per TTL, not once per tick."""
    calls: list = []
    _fake_popen(
        monkeypatch,
        "".join(
            f"2026-11-27 12:01:{index:02d}.000 E  kernel[0:1] line {index}\n"
            for index in range(10)
        ),
        calls=calls,
    )
    monkeypatch.setattr(syslog.platform, "system", lambda: "Darwin")

    cache = syslog._LogCache()
    # The same clock as the cache uses, the TTL is measured with it.
    now = time.monotonic()
    cache.start_refresh(now)
    assert _wait_until(lambda: len(calls) == 1)
    cache.wait(2.0)

    cache.start_refresh(now + 1.0)
    cache.start_refresh(now + 4.0)
    assert len(calls) == 1

    cache.start_refresh(now + syslog.LOG_TTL_SECONDS + 1)
    assert _wait_until(lambda: len(calls) == 2)
    cache.wait(2.0)


def test_only_one_fetch_runs_at_a_time(monkeypatch):
    """FR-4.5: the same moment only one fetch is running."""
    release = threading.Event()
    calls: list = []

    def slow_popen(args, **kwargs):
        calls.append(args)
        release.wait(2.0)
        return _FakeProcess(args)

    monkeypatch.setattr(syslog.subprocess, "Popen", slow_popen)
    monkeypatch.setattr(syslog.platform, "system", lambda: "Darwin")

    cache = syslog._LogCache()
    cache.start_refresh(100.0)
    cache.start_refresh(100.0)
    cache.start_refresh(200.0)

    assert len(calls) == 1
    release.set()
    # The worker is done, it does not run into the next test.
    cache.wait(2.0)


def test_an_answer_of_an_older_generation_is_dropped(monkeypatch):
    """The answer of a fetch that is not the current one is dropped."""
    release = threading.Event()
    calls: list = []

    def slow_popen(args, **kwargs):
        calls.append(args)
        release.wait(2.0)
        return _FakeProcess(args, "2026-11-27 12:01:02.000 E  k[0:1] old\n")

    monkeypatch.setattr(syslog.subprocess, "Popen", slow_popen)
    monkeypatch.setattr(syslog.platform, "system", lambda: "Darwin")

    cache = syslog._LogCache()
    cache.start_refresh(100.0)
    assert _wait_until(lambda: len(calls) == 1)
    # A new generation starts while the first one is still running.
    cache._generation += 1
    cache.start_refresh(200.0)
    release.set()
    cache.wait(2.0)

    assert cache.snapshot().lines == ()


def test_the_collection_returns_at_once(monkeypatch):
    """NFR-9: the refresh loop never waits for the command."""

    def slow_popen(args, **kwargs):
        time.sleep(0.5)
        return _FakeProcess(args)

    monkeypatch.setattr(syslog.subprocess, "Popen", slow_popen)
    monkeypatch.setattr(syslog.platform, "system", lambda: "Darwin")
    cache = syslog._LogCache()
    monkeypatch.setattr(syslog, "_CACHE", cache)

    started = time.perf_counter()
    info = syslog.collect_log_lines()
    elapsed = (time.perf_counter() - started) * 1000

    assert elapsed < 50, f"the collection waited {elapsed:.1f} ms"
    assert info.lines == ()
    # The worker is done, it does not run into the next test.
    cache.wait(2.0)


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


def test_the_table_header_is_not_a_record():
    """D3: the table header of the compact style is not a message."""
    output = (
        "Timestamp               Ty Process[PID:TID]\n"
        "2026-11-27 12:01:02.000 E  kernel[0:1] the first message\n"
        "2026-11-27 12:01:03.000 E  kernel[0:2] the second message\n"
    )

    lines = syslog.parse_log_output(output)

    assert len(lines) == 2
    assert "Timestamp" not in lines[0].text


def test_a_continuation_line_belongs_to_the_record():
    """D3: a message that spans two lines is one record."""
    output = (
        "2026-11-27 12:01:02.000 E  kernel[0:1] the first part of the message\n"
        "    and the second part of the same message\n"
        "2026-11-27 12:01:03.000 E  kernel[0:2] another message\n"
    )

    lines = syslog.parse_log_output(output)

    assert len(lines) == 2
    assert "the second part" in lines[0].text


def test_a_continuation_that_looks_like_a_header_is_kept():
    """D3/AC-37: a continuation line is never a header.

    The word "Timestamp" at the start of a continuation line belongs to the
    record above it, the header is only a header in front of the first
    record.
    """
    output = (
        "2026-11-27 12:01:02.000 E  kernel[0:1] one\n"
        "Timestamp details of the same record\n"
        "2026-11-27 12:01:03.000 E  kernel[0:2] two\n"
    )

    lines = syslog.parse_log_output(output)

    assert len(lines) == 2
    assert "Timestamp details" in lines[0].text
    assert "Timestamp" not in lines[1].text


def test_a_continuation_that_looks_like_a_marker_is_kept():
    """D3/AC-37: a continuation line with the marker of a journal is kept."""
    output = (
        "2026-11-27 12:01:02.000 E  kernel[0:1] one\n"
        "-- extra detail --\n"
        "2026-11-27 12:01:03.000 E  kernel[0:2] two\n"
    )

    lines = syslog.parse_log_output(output)

    assert len(lines) == 2
    assert "extra detail" in lines[0].text


def test_the_system_log_file_counts_the_records(monkeypatch, tmp_path):
    """D3/AC-37: the file fallback counts the records, not the lines.

    A line without a timestamp continues the record above it.
    """
    path = tmp_path / "syslog"
    path.write_text(
        "Nov 27 12:01:00 host sshd[1]: the first message\n"
        "the continuation of the first message\n"
        "Nov 27 12:01:01 host sshd[1]: the second message\n",
        encoding="utf-8",
    )

    lines = syslog.read_syslog_tail(str(path))

    assert lines is not None
    assert len(lines) == 2
    assert "continuation" in lines[0].text
    assert lines[1].text.endswith("the second message")


def test_the_journal_counts_the_records(monkeypatch):
    """D3/AC-37: the journal counts the records, not the lines."""
    _fake_popen(
        monkeypatch,
        "2026-11-27T12:01:00+0800 host sshd[1]: the first message\n"
        "the continuation of the first message\n"
        "2026-11-27T12:01:01+0800 host sshd[1]: the second message\n",
    )
    monkeypatch.setattr(syslog.platform, "system", lambda: "Linux")

    lines, error = syslog.fetch_log_lines()

    assert error is None
    assert len(lines) == 2
    assert "continuation" in lines[0].text


def test_the_short_window_is_not_replaced_by_an_empty_long_window(monkeypatch):
    """D3/AC-37: an empty long window does not throw the short one away."""
    outputs = {
        "10s": "2026-11-27 12:01:02.000 E  kernel[0:1] one\n"
        "2026-11-27 12:01:03.000 E  kernel[0:2] two\n",
        "1m": "Timestamp               Ty Process[PID:TID]\n",
    }
    calls: list = []

    def popen(args, **kwargs):
        calls.append(args)
        window = args[args.index("--last") + 1]
        return _FakeProcess(args, outputs[window])

    monkeypatch.setattr(syslog.subprocess, "Popen", popen)
    monkeypatch.setattr(syslog.platform, "system", lambda: "Darwin")

    lines, error = syslog.fetch_log_lines()

    assert error is None
    assert len(lines) == 2
    assert [call[call.index("--last") + 1] for call in calls] == ["10s", "1m"]


def test_the_short_window_is_kept_when_the_long_window_fails(monkeypatch):
    """D3/AC-37: a failed long window does not throw the short one away."""
    outputs = {
        "10s": "2026-11-27 12:01:02.000 E  kernel[0:1] one\n"
        "2026-11-27 12:01:03.000 E  kernel[0:2] two\n",
        "1m": None,
    }

    def popen(args, **kwargs):
        window = args[args.index("--last") + 1]
        if outputs[window] is None:
            return _FakeProcess(args, "", returncode=1)
        return _FakeProcess(args, outputs[window])

    monkeypatch.setattr(syslog.subprocess, "Popen", popen)
    monkeypatch.setattr(syslog.platform, "system", lambda: "Darwin")

    lines, error = syslog.fetch_log_lines()

    assert error is None
    assert len(lines) == 2


def test_the_long_window_replaces_the_short_one_with_more_records(monkeypatch):
    """D3/AC-37: more records in the long window win."""
    outputs = {
        "10s": "2026-11-27 12:01:02.000 E  kernel[0:1] one\n",
        "1m": "".join(
            f"2026-11-27 12:01:{index:02d}.000 E  kernel[0:{index}] line {index}\n"
            for index in range(5)
        ),
    }

    def popen(args, **kwargs):
        window = args[args.index("--last") + 1]
        return _FakeProcess(args, outputs[window])

    monkeypatch.setattr(syslog.subprocess, "Popen", popen)
    monkeypatch.setattr(syslog.platform, "system", lambda: "Darwin")

    lines, error = syslog.fetch_log_lines()

    assert error is None
    assert len(lines) == 5


def test_a_long_message_is_cut_off_while_parsing():
    """D4/NFR-9: the cache never holds a long message."""
    output = "2026-11-27 12:01:02.000 E  kernel[0:1] " + ("x" * 300_000) + "\n"

    lines = syslog.parse_log_output(output)

    assert len(lines) == 1
    assert len(lines[0].text) <= syslog.MAX_LOG_MESSAGE_LENGTH
    assert lines[0].text.endswith("…")


def test_the_cache_size_has_a_limit():
    """D4/NFR-9: ten messages of the maximum length stay below two megabytes."""
    output = "".join(
        f"2026-11-27 12:01:{index:02d}.000 E  kernel[0:1] {'x' * 300_000}\n"
        for index in range(10)
    )

    lines = syslog.parse_log_output(output)

    size = sum(len(line.text) for line in lines)
    assert len(lines) == 10
    assert size <= 10 * syslog.MAX_LOG_MESSAGE_LENGTH
    assert size < 2 * 1024 * 1024


def test_only_the_tail_of_the_output_is_read():
    """D4/NFR-9: the command may write megabytes, only the tail is kept."""
    payload = "y" * 100_000

    assert len(syslog._read_tail(io.BytesIO(payload.encode()), 1000)) == 1000
    assert syslog._read_tail(io.BytesIO(payload.encode()), 1024 * 1024) == payload


def _filler(size: int) -> str:
    """Lines that are no records."""
    line = "f" * 99 + "\n"
    return line * (size // len(line))


def test_the_tail_keeps_the_last_bytes_exactly():
    """D4: the tail is exactly the last bytes, nothing less.

    A byte more than the limit must not throw a whole block of the tail
    away.
    """
    limit = syslog.MAX_OUTPUT_BYTES
    payload = b"x" * (limit + 1)

    tail = syslog._read_tail(io.BytesIO(payload), limit)

    assert len(tail) == limit
    assert tail == "x" * limit


def test_the_tail_finds_the_record_that_the_cut_cuts_in_half():
    """D4: the cut moves back to the head of the newest record.

    The head of the newest record is before the cut of the tail, the parser
    would drop the record without it. The cut moves back to the head, the
    slack of the limit makes that possible.
    """
    limit = 4096
    record = "2026-11-27 12:01:02.000 E  kernel[0:1] the newest message\n"
    payload = _filler(200) + record + _filler(8000)

    tail = syslog._read_tail(io.BytesIO(payload.encode()), limit)
    lines = syslog.parse_log_output(tail)

    assert len(lines) == 1
    assert "the newest message" in lines[0].text


def test_the_tail_never_grows_over_the_hard_cap():
    """D4: the tail stays under the limit and the slack."""
    limit = 4096
    payload = ("2026-11-27 12:01:02.000 E  kernel[0:1] " + "y" * 5000 + "\n").encode()

    tail = syslog._read_tail(io.BytesIO(payload), limit)

    assert len(tail) <= limit + syslog.MAX_OUTPUT_SLACK_BYTES


def test_the_newest_record_survives_the_cut():
    """D4: the newest record is found even when the output is over the cap."""
    limit = syslog.MAX_OUTPUT_BYTES
    record = "2026-11-27 12:01:02.000 E  kernel[0:1] the newest message\n"
    filler = _filler(limit + 1 - 65_000 - len(record))
    payload = filler + record + "z" * 65_000

    tail = syslog._read_tail(io.BytesIO(payload.encode()), limit)
    lines = syslog.parse_log_output(tail)

    assert len(lines) == 1
    assert "the newest message" in lines[0].text


def test_a_long_line_is_cut_off():
    """FR-4.4/AC-42: a long line ends with an ellipsis."""
    text = "x" * 200

    cut = syslog.truncate_log_line(text, 40)

    assert len(cut) == 40
    assert cut.endswith("…")
    assert syslog.truncate_log_line("short", 40) == "short"


def test_only_the_newest_lines_are_kept():
    """FR-4.7: the newest ten lines, nothing more."""
    output = "".join(
        f"2026-11-27 12:01:{index:02d}.000 E  host app[1]: line {index}\n"
        for index in range(30)
    )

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
