from argparse import Namespace

from gpu_clock import app
from gpu_clock.app import HELP_KEY, QUIT_KEY, _key_action, _refresh_interval


def test_refresh_interval_defaults_invalid_values():
    assert _refresh_interval(0) == 1.0
    assert _refresh_interval(-1) == 1.0


def test_refresh_interval_has_lower_bound():
    assert _refresh_interval(0.01) == 0.1
    assert _refresh_interval(2.5) == 2.5


def test_key_action_supports_quit_and_help_case_insensitively():
    assert _key_action("q") == QUIT_KEY
    assert _key_action("Q") == QUIT_KEY
    assert _key_action("h") == HELP_KEY
    assert _key_action("H") == HELP_KEY
    assert _key_action("x") is None


def test_disabled_network_creates_no_sampler(monkeypatch):
    def unexpected_sample():
        raise AssertionError("network sampling is disabled")

    monkeypatch.setattr(app, "collect_network_info", unexpected_sample)
    with app._sample_network(Namespace(no_network=True)) as sampler:
        assert sampler is None


def test_sampler_waits_for_its_own_one_second_deadline(monkeypatch):
    clock = iter([10.25, 11.1, 12.0])
    monkeypatch.setattr(app.time, "monotonic", lambda: next(clock))
    waits = []

    class StopAfterTwoTicks:
        def wait(self, timeout):
            waits.append(timeout)
            return len(waits) == 3

    samples = []

    def sample():
        samples.append(11.0 + len(samples))
        return samples[-1]

    sampler = app._NetworkSampler.__new__(app._NetworkSampler)
    sampler._stop = StopAfterTwoTicks()
    sampler._sample = sample
    sampler._run(last_at=10.0)

    assert samples == [11.0, 12.0]
    assert [round(wait, 2) for wait in waits] == [0.75, 0.9, 1.0]
