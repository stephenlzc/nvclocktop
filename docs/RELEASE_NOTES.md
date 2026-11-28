# Release Notes

## v1.2.2

- Draw connected upload and download lines on Linux virtual consoles. Upload is pink, download is green, and cells shared by both traces are light gray.

## v1.2.1

- Put `Now` on the left of the Network chart so older samples move right.
- Use `-` to plot download samples in the Linux virtual console.
- Refresh the six README screenshots with the corrected time axis.

## v1.2.0

- Arranged the dashboard in three rows with CPU / GPU, Disk / Log, and a full-width Network panel.
- Added a rolling 10-minute upload and download chart. Live mode samples network rates once per second, independently of the display refresh interval.
- Updated the README with new dashboard screenshots for macOS and NVIDIA Linux.

## v1.0.1

Documentation-only patch release.

### Fixed

- Updated README image links to use absolute GitHub raw URLs so screenshots render correctly on PyPI.
- Updated the development clone URL to point to the published GitHub repository.

## v1.0.0

Initial stable release of `nvclocktop`, a fullscreen terminal clock and GPU dashboard for NVIDIA Linux workstations and Apple Silicon Macs.

### Highlights

- Large fullscreen terminal clock with selectable FIGlet-style font presets.
- Color theme presets for terminal dashboards, including rainbow, cyber, ocean, amber, and mono.
- NVIDIA GPU monitoring through `nvidia-smi`, including utilization, memory, temperature, power, fan, driver, and process information.
- Apple Silicon GPU summary with Metal support and unified memory display.
- CPU panel with usage, memory, load average, frequency, temperature, and per-thread activity.
- Adaptive layout for compact and wide terminals.
- Keyboard controls for quitting and toggling help.
- One-shot render mode for screenshots, testing, and documentation assets.

### Installation

```bash
pip install nvclocktop
```

### Usage

```bash
nvclocktop
```

Useful options:

```bash
nvclocktop --theme cyber
nvclocktop --font big
nvclocktop --refresh 1
nvclocktop --once
```

### Supported Platforms

- Linux with NVIDIA GPUs and `nvidia-smi`
- macOS on Apple Silicon
- CPU-only display on other supported Python environments

### Notes

- The package name and command are both `nvclocktop`.
- This release is published as version `1.0.0`.
