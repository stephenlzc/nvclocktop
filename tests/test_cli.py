from gpu_clock.cli import build_parser
from gpu_clock.figlet import FONT_PRESETS
from gpu_clock.theme import THEME_PRESETS


def test_cli_accepts_official_font_and_theme_presets():
    parser = build_parser()

    for font in FONT_PRESETS:
        args = parser.parse_args(["--font", font, "--once"])
        assert args.font == font

    for theme in THEME_PRESETS:
        args = parser.parse_args(["--theme", theme, "--once"])
        assert args.theme == theme


def test_cli_rejects_unknown_font_or_theme():
    parser = build_parser()

    for option in ("--font", "--theme"):
        try:
            parser.parse_args([option, "unknown-preset"])
        except SystemExit as exc:
            assert exc.code == 2
        else:
            raise AssertionError(f"{option} accepted an unknown preset")


def test_cli_accepts_the_panel_switches():
    """NFR-13/Q-11/Q-14: the Disk and the Log panel are on by default."""
    parser = build_parser()

    args = parser.parse_args(["--once"])
    assert args.no_disk is False
    assert args.no_log is False
    assert args.no_network is False

    args = parser.parse_args(["--no-disk", "--no-log", "--no-network", "--once"])
    assert args.no_disk is True
    assert args.no_log is True
    assert args.no_network is True


def test_the_switches_stop_the_collection(monkeypatch):
    """AC-45/AC-46: --no-disk and --no-log collect nothing."""
    from gpu_clock import app

    calls: list[str] = []
    monkeypatch.setattr(app, "collect_disk_info", lambda: calls.append("disk"))
    monkeypatch.setattr(app, "collect_log_lines", lambda: calls.append("log"))

    args = build_parser().parse_args(["--no-disk", "--no-log"])
    assert app._collect_disk(args) is None
    assert app._collect_log(args) is None
    assert calls == []

    args = build_parser().parse_args(["--once"])
    app._collect_disk(args)
    app._collect_log(args)
    assert calls == ["disk", "log"]
