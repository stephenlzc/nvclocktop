from gpu_clock.cpu import _load_average, _mac_cpu_model, collect_cpu_info


def test_load_average_is_optional():
    value = _load_average()
    assert value is None or len(value) == 3


def test_mac_cpu_model_has_fallback(monkeypatch):
    def raise_timeout(*args, **kwargs):
        raise TimeoutError

    monkeypatch.setattr("subprocess.run", raise_timeout)
    assert _mac_cpu_model()


def test_cpu_info_survives_a_broken_frequency_probe(monkeypatch):
    def raise_system_error(*args, **kwargs):
        raise SystemError("cpu_freq returned a result with an exception set")

    monkeypatch.setattr("psutil.cpu_freq", raise_system_error)

    info = collect_cpu_info()

    assert info.frequency_ghz is None
    assert info.thread_count > 0
