# Security & Privacy Policy

## Why Administrator Privileges Are Requested

`install_autostart.bat` registers a Windows Scheduled Task with `RunLevel=Highest` solely because reading **CPU package/die temperature and power** via `LibreHardwareMonitorLib.dll` / `PawnIO` requires elevated access on Windows.

If you do not need CPU temperature or power readings, you can run `run.bat` **without** administrator rights — USB streaming, GPU sensors (NVIDIA NVML), CPU load, CPU clock (PDH), and RAM usage all work as a standard user.

## Local-Only Operation & Zero Telemetry

- The web editor binds strictly to **`127.0.0.1:18540`** (loopback only; not exposed to your LAN or the internet).
- **Zero telemetry**, analytics, update beacons, or external asset fetches in `app.py` or `lt360/editor.html`.
- The **only** outbound network request in this repository is inside `scripts/setup.ps1`, which fetches the official `LibreHardwareMonitor.zip` release from `https://api.github.com/repos/LibreHardwareMonitor/LibreHardwareMonitor/releases/latest` into `libs/`. No pre-compiled DLLs or executables are committed to this repository.

## Reporting a Vulnerability

Please report security concerns via **GitHub Security Advisories** (private reporting if enabled) or by opening an issue in **GitHub Issues** without posting sensitive system details.
