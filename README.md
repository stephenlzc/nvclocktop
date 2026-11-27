<div align="center">

<h1>nvclocktop</h1>

<p>
  <strong>A fullscreen terminal clock and GPU dashboard for NVIDIA Linux workstations and Apple Silicon Macs.</strong>
</p>

<p>
  Turn any terminal into a live status screen for AI workstations, local model machines, homelab servers, and SSH sessions.
</p>

<img src="https://raw.githubusercontent.com/stephenlzc/nvclocktop/main/docs/assets/hero-macos-apple-silicon.png" alt="nvclocktop running on an Apple Silicon Mac">

</div>

---

`nvclocktop` combines a large readable clock, CPU activity, memory usage, GPU metrics, network traffic, disk usage, and recent system logs in one colorful terminal dashboard.

The screenshots use sample metrics, network addresses, and log entries.

## Preset Gallery

<table>
  <tr>
    <th><code>--font terrace --theme rainbow</code></th>
    <th><code>--font terrace --theme cyber</code></th>
  </tr>
  <tr>
    <td><img src="https://raw.githubusercontent.com/stephenlzc/nvclocktop/main/docs/assets/presets/preset-terrace-rainbow-nvidia.png" alt="terrace font with rainbow theme on NVIDIA Linux" width="420"></td>
    <td><img src="https://raw.githubusercontent.com/stephenlzc/nvclocktop/main/docs/assets/presets/preset-terrace-cyber-nvidia.png" alt="terrace font with cyber theme on NVIDIA Linux" width="420"></td>
  </tr>
  <tr>
    <th><code>--font big --theme ocean</code></th>
    <th><code>--font standard --theme amber</code></th>
  </tr>
  <tr>
    <td><img src="https://raw.githubusercontent.com/stephenlzc/nvclocktop/main/docs/assets/presets/preset-big-ocean-nvidia.png" alt="big font with ocean theme on NVIDIA Linux" width="420"></td>
    <td><img src="https://raw.githubusercontent.com/stephenlzc/nvclocktop/main/docs/assets/presets/preset-standard-amber-nvidia.png" alt="standard font with amber theme on NVIDIA Linux" width="420"></td>
  </tr>
  <tr>
    <th><code>--font slant --theme mono</code></th>
    <th></th>
  </tr>
  <tr>
    <td><img src="https://raw.githubusercontent.com/stephenlzc/nvclocktop/main/docs/assets/presets/preset-slant-mono-nvidia.png" alt="slant font with mono theme on NVIDIA Linux" width="420"></td>
    <td></td>
  </tr>
</table>

## Installation

```bash
pip install nvclocktop
```

Or with `pipx`:

```bash
pipx install nvclocktop
```

## Usage

```bash
nvclocktop
```

Useful options:

```bash
nvclocktop --refresh 1
nvclocktop --once
nvclocktop --font big
nvclocktop --theme cyber
```

The Network, Disk, and Log panels are on by default. Turn them off one by one:

```bash
nvclocktop --no-network
nvclocktop --no-disk
nvclocktop --no-log
```

`--no-disk` hides the Disk panel and the disk read and write speed as well, `--no-network` hides the Network panel and stops the public IP lookup completely.

## Features

- Large fixed-position terminal clock with seconds
- CPU usage, memory, load average, and per-thread activity
- NVIDIA GPU usage, memory, temperature, power, fan, and driver info on Linux
- Apple Silicon GPU and unified memory display on macOS
- Network panel: the main interface, its IPv4 and IPv6 address, the public IPv4 address, the live upload and download rate, and the traffic since the last start
- Disk panel: total, used, and available space of the volume that holds the home directory, with the usage rate and the disk read and write speed
- Log panel: the last 10 system log lines, errors in red and warnings in yellow
- Adaptive layout for wide and compact terminals
- Keyboard controls: `Q` to quit, `H` for help
- Works well over SSH

## Layout

The panels adapt to the size of the terminal:

- A terminal of 100 columns or wider shows three columns: CPU, Network, and GPU. The Disk and Log panels sit in a second row below them, the Log panel takes twice the width of the Disk panel.
- A narrower terminal moves the Network panel to its own full width row under the CPU and GPU panels.
- A short terminal folds the panels: a row that does not fit is left out as a whole and a `...` marker takes its place, the secondary interfaces are counted in a `+N more` row, and the Disk and Log panels are left out when the terminal is too short for them.

## Network and privacy

The Network panel shows the interface and the traffic of the machine. The rows it can show, with example values:

```bash
If     en0
IPv4   192.168.1.23
IPv6   2001:db8::1
Public 203.0.113.7
Pub6   2001:db8::2
Up     1.2 MB/s
Down   5.6 MB/s
Sent   12.0 GB
Recv   104.0 GB
```

The public IPv6 row is only there when the interface has one. The `+N more` row counts the interfaces that did not fit.

What the panel does and does not do:

- The public IPv4 address is looked up over HTTPS, the endpoints are tried in order: `api.ipify.org`, `ifconfig.me`, `cloudflare.com/cdn-cgi/trace`. The lookup runs at most once every 10 minutes.
- The request is a plain HTTPS GET with a fixed User-Agent (`nvclocktop/<version>`) and nothing of this machine in it: no host name, no MAC address, no local address.
- `--no-network` hides the panel and stops the public IP lookup completely, no request leaves the machine.
- The Log panel is read only. macOS reads it with `log show`, Linux with `journalctl` or `/var/log/syslog`. The lines are shown in the local terminal, they are never written to disk and never uploaded.

## Style Presets

`nvclocktop` ships with official clock font and color presets. Invalid preset names are rejected by the CLI, so saved scripts and dashboard setups fail fast instead of silently falling back to an unexpected style.

Available font presets:

```bash
nvclocktop --font terrace
nvclocktop --font big
nvclocktop --font standard
nvclocktop --font slant
nvclocktop --font chunky
```

Available color themes:

```bash
nvclocktop --theme rainbow
nvclocktop --theme cyber
nvclocktop --theme ocean
nvclocktop --theme amber
nvclocktop --theme mono
```

## Platform Support

Currently supported:

| Platform | GPU support | Notes |
| --- | --- | --- |
| Linux | NVIDIA GPUs via `nvidia-smi` | Best supported path |
| macOS | Apple Silicon GPU display | Includes unified memory display |
| CPU | Intel and AMD CPUs | Uses standard system metrics |

Panel support:

| Panel | macOS | Linux |
| --- | --- | --- |
| Network | Verified on a real machine | Implemented, not yet verified on a real machine |
| Disk | Verified on a real machine | Implemented, not yet verified on a real machine |
| Log | `log show`, verified on a real machine | `journalctl` or `/var/log/syslog`, implemented but not yet verified on a real machine |

Not currently supported:

- AMD GPUs
- Intel GPUs
- Windows native terminal

## Known limitations

- With a VPN the Network panel can show an outdated public IP: a virtual interface that carries the default route may be taken as the main interface.
- A terminal that is too narrow or too short hides the Disk and Log panels.
- An interface that only carries a link-local IPv6 address and no IPv4 address does not show up in the Network panel.

The details are in `docs/ACCEPTANCE_network_v1.0.md` and `docs/ACCEPTANCE_v1.1.md`.

## Keyboard Shortcuts

| Key | Action |
| --- | --- |
| `Q` | Quit |
| `H` | Show or hide help |
| `Ctrl+C` | Quit immediately |

## Development

```bash
git clone https://github.com/stephenlzc/nvclocktop.git
cd nvclocktop
python3 -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"
pytest
```

## License

MIT
