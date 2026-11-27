from __future__ import annotations

import argparse
from io import StringIO
from math import ceil, exp, sin
from pathlib import Path
import re
from shutil import which
import subprocess
from tempfile import TemporaryDirectory
from xml.etree import ElementTree

from rich.console import Console, RenderableType

from gpu_clock.app import _build_current_snapshot
from gpu_clock.cpu import CpuInfo
from gpu_clock.disk import DiskInfo
from gpu_clock.gpu import GpuInfo, GpuSummary
from gpu_clock.layout import build_snapshot
from gpu_clock.net import InterfaceInfo, NetworkInfo
from gpu_clock.network_chart import HISTORY_SECONDS, NetworkHistory, RateSample
from gpu_clock.syslog import LogInfo, LogLine


ROOT = Path(__file__).resolve().parents[1]
ASSET_DIR = ROOT / "docs" / "assets"
PRESETS = (
    ("terrace", "rainbow"),
    ("terrace", "cyber"),
    ("big", "ocean"),
    ("standard", "amber"),
    ("slant", "mono"),
)
MAC_CHROME = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")


def main() -> None:
    parser = argparse.ArgumentParser(description="Render README PNG assets.")
    parser.add_argument(
        "--live-output",
        type=Path,
        help="Render one PNG from live system metrics instead of regenerating README assets.",
    )
    parser.add_argument("--chrome", help="Path to the Chrome or Chromium executable.")
    args = parser.parse_args()
    chrome = args.chrome or which("google-chrome") or which("chromium")
    if chrome is None and MAC_CHROME.is_file():
        chrome = str(MAC_CHROME)
    if chrome is None:
        parser.error("Chrome or Chromium is required to capture the rendered terminal.")

    if args.live_output:
        _render_live(args.live_output, chrome)
        return

    _render("hero-macos-apple-silicon", chrome, font="terrace", theme="cyber", apple=True)
    for font, theme in PRESETS:
        _render(f"presets/preset-{font}-{theme}-nvidia", chrome, font=font, theme=theme)


def _render_live(path: Path, chrome: str) -> None:
    console = _console()
    snapshot = _build_current_snapshot(_args("terrace", "rainbow", once=True), console)
    _save(path, chrome, console, snapshot, title="nvclocktop live")


def _render(
    name: str,
    chrome: str,
    *,
    font: str,
    theme: str,
    apple: bool = False,
) -> None:
    console = _console()
    snapshot = _example_snapshot(console, font, theme, apple)
    _save(ASSET_DIR / f"{name}.png", chrome, console, snapshot, title="nvclocktop")


def _args(font: str, theme: str, *, once: bool) -> argparse.Namespace:
    return argparse.Namespace(
        clock="12h",
        font=font,
        no_cpu=False,
        no_processes=True,
        once=once,
        refresh=1.0,
        show_seconds=True,
        theme=theme,
    )


def _console() -> Console:
    return Console(
        record=True,
        file=StringIO(),
        width=120,
        height=44,
        force_terminal=True,
        color_system="truecolor",
    )


def _example_snapshot(console: Console, font: str, theme: str, apple: bool) -> RenderableType:
    history = NetworkHistory()
    for second in range(HISTORY_SECONDS):
        upload, download = _example_rates(second)
        history.append(RateSample(second, upload, download))
    interface = "en0" if apple else "eth0"
    return build_snapshot(
        args=_args(font, theme, once=False),
        cpu_info=_cpu_info(apple),
        gpu_info=_gpu_info(apple),
        terminal_width=console.width,
        terminal_height=console.height,
        network_chart=history.snapshot(HISTORY_SECONDS - 1),
        network_info=NetworkInfo(
            interfaces=(InterfaceInfo(interface, "192.0.2.23", "2001:db8::23", True),),
            default_interface=interface,
            public_ipv4="203.0.113.7",
            upload_bps=upload,
            download_bps=download,
            bytes_sent=12 * 1024**3,
            bytes_recv=104 * 1024**3,
        ),
        disk_info=DiskInfo(
            available=True,
            error=None,
            total=512 * 1024**3,
            used=226 * 1024**3,
            free=286 * 1024**3,
            use_percent=44,
            read_bps=8.2 * 1024**2,
            write_bps=1.4 * 1024**2,
        ),
        log_info=LogInfo(
            available=True,
            error=None,
            lines=(
                LogLine("19:43:12  System health check passed", "info"),
                LogLine("19:47:05  Backup destination slow to respond", "warning"),
                LogLine("19:51:26  Package index refreshed", "info"),
                LogLine("19:54:08  Network link is up", "info"),
                LogLine("19:58:13  Backup completed successfully", "info"),
            ),
        ),
    )


def _example_rates(second: int) -> tuple[float, float]:
    upload = 0.9 + 0.55 * sin(second / 18) + 4.2 * exp(-((second - 404) / 34) ** 2)
    download = 4.1 + 0.7 * sin(second / 20) + 7.5 * exp(-((second - 150) / 44) ** 2)
    download += 8.3 * exp(-((second - 522) / 43) ** 2)
    return upload * 1024**2, download * 1024**2


def _save(
    path: Path, chrome: str, console: Console, snapshot: RenderableType, *, title: str
) -> None:
    console.print(snapshot)
    path.parent.mkdir(parents=True, exist_ok=True)
    svg = console.export_svg(title=title)
    svg = re.sub(r"@font-face\s*\{[^}]+\}", "", svg)
    svg = svg.replace("Fira Code, monospace", 'Menlo, "DejaVu Sans Mono", monospace')
    _, _, width, height = map(float, ElementTree.fromstring(svg).attrib["viewBox"].split())
    with TemporaryDirectory(prefix="nvclocktop-shot-") as directory:
        scratch = Path(directory)
        source = scratch / "terminal.svg"
        source.write_text(svg)
        subprocess.run(
            [
                chrome,
                "--headless",
                "--disable-gpu",
                "--no-first-run",
                "--hide-scrollbars",
                f"--user-data-dir={scratch / 'chrome'}",
                f"--window-size={ceil(width)},{ceil(height)}",
                f"--screenshot={path.resolve()}",
                source.as_uri(),
            ],
            check=True,
            capture_output=True,
            timeout=20,
        )


def _cpu_info(apple: bool) -> CpuInfo:
    return CpuInfo(
        model="Apple M1 Pro" if apple else "Intel i7-12700K",
        usage_percent=33 if apple else 18,
        per_cpu_percent=[12, 31, 48, 7, 65, 22, 9, 41, 18, 3],
        memory_used_gib=12.9 if apple else 9.7,
        memory_total_gib=16.0 if apple else 62.6,
        load_average=(5.53, 5.08, 5.53) if apple else (0.42, 0.24, 0.18),
        thread_count=10 if apple else 20,
        frequency_ghz=3.23 if apple else 4.9,
        temperature_c=None if apple else 43,
    )


def _gpu_info(apple: bool) -> GpuInfo:
    if apple:
        gpu = GpuSummary(
            name="Apple M1 Pro",
            utilization_percent=None,
            memory_used_mib=13247,
            memory_total_mib=16384,
            temperature_c=None,
            power_draw_w=None,
            power_limit_w=None,
            fan_percent=None,
            driver_version="Metal 3",
            backend="Apple",
            core_count=16,
            memory_label="Unified Memory",
        )
    else:
        gpu = GpuSummary(
            name="NVIDIA GeForce RTX 4060 Ti",
            utilization_percent=42,
            memory_used_mib=3920,
            memory_total_mib=16380,
            temperature_c=47,
            power_draw_w=74.6,
            power_limit_w=165,
            fan_percent=31,
            driver_version="550.107.02",
        )
    return GpuInfo(available=True, error=None, gpus=[gpu], processes=[])


if __name__ == "__main__":
    main()
