<div align="center">

# LT360 Vision Studio

**English** | [Русский](README.ru.md)

[![Platform](https://img.shields.io/badge/platform-Windows%2010%20%7C%2011-0078D6?logo=windows&logoColor=white)](https://github.com/NanoBot21Kor)
[![Python](https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![License](https://img.shields.io/badge/license-MIT-34d399)](LICENSE)
[![USB](https://img.shields.io/badge/USB-VID%200x3633%20%7C%20PID%200x002E-a855f7)](#usb-protocol-reference)

Standalone, lightweight, open-source Windows driver and offline visual drag-and-drop web editor for the **DeepCool LT360 Vision** AIO cooler LCD — **no DeepCreative**, no virtual monitor driver, and zero tray clutter.

![DeepCool LT360 Vision running LT360 Vision Studio](docs/real_hardware.jpg)

<sub>Running live on DeepCool LT360 Vision — animated background, custom fonts, gradients & real-time telemetry.</sub>

</div>

---

## Screenshots

| Offline Visual Web Editor (5 Languages) | Graphic Widgets Demo (Sparkline, Arc Gauge, Bar) |
| :---: | :---: |
| ![Web Editor](docs/editor_ui.png) | ![Widgets Demo](docs/preview_display.png) |

## Features

- **Direct WinUSB streaming** (`ctypes` → `setupapi.dll`, `kernel32.dll`, `winusb.dll`): ~5 ms/frame transfer, up to 30 FPS, no Zadig required (uses Windows built-in `winusb.inf`).
- **Flexible backgrounds:** animated `GIF`/`WebP`, video (`MP4`/`WebM`/`MOV`/`MKV`/`AVI` via OpenCV), static images (`PNG`/`JPG`/`BMP`), solid color, linear gradient, global dim, and soft top/bottom edge vignette — plus **random playlist rotation** (per-file checkboxes, configurable interval, finish-current-GIF-loop option, multi-file upload, manual skip, and safe delete inside `media/`).
- **Built-in hardware sensors (single process, no HWiNFO/AIDA required):**
  - **CPU:** load (WinAPI), effective clock matching Windows Task Manager (`pdh.dll`), temperature & package power (`LibreHardwareMonitorLib.dll` + `PawnIO`).
  - **GPU (NVIDIA):** temperature, load, VRAM (GB & %), power, clock (`nvml.dll`).
  - **Memory:** RAM usage % (WinAPI).
- **Text & graphic widgets:** clock, date, custom text, sensors, **60-second sparkline graphs**, **thin progress bars**, and **270° circular arc gauges** (2× supersampled anti-aliasing).
- **Per-widget styling:** individual system or custom `.ttf`/`.otf` font (`fonts/`), size, solid color or 2-color linear gradient (`0–360°`), **dynamic temperature-based color interpolation**, stroke, drop shadow, and translucent rounded backdrop pill.
- **Offline visual web editor (`http://127.0.0.1:18540`):**
  - **5 built-in UI languages:** English (`EN`), Russian (`RU`), Chinese (`中文`), German (`DE`), Spanish (`ES`) — auto-detected from browser language with manual switcher.
  - **Dark & Light themes (`☀ / ☾`):** DeepCool-inspired teal aesthetic with Dark as default (persisted in `localStorage`).
  - Live MJPEG stream (automatically pauses when the browser tab is hidden — near-zero idle overhead).
  - 60 FPS drag-and-drop with **magnetic smart alignment guides** (screen center + neighbor centers/edges; hold `Alt` to disable snap).
  - Intuitive bottom-up `Y` coordinate input (`0` = bottom, `480` = top), layer z-order, duplication, and JSON theme export/import.
- **Silent autostart:** hidden Windows Task Scheduler task (`RunLevel=Highest`, no console, no tray icon, no UAC prompt at logon) + Start Menu shortcut (`LT360 Vision Редактор`).

## Compatibility & Requirements

| Component | Requirement / Notes |
| --- | --- |
| Cooler | DeepCool LT360 Vision (`VID 0x3633`, `PID 0x002E`) |
| OS | Windows 10 / 11 (x64) |
| Runtime | Python 3.10+ (x64) |
| DeepCreative | Must be closed & removed from autostart (WinUSB allows exclusive access to one process) |
| GPU Sensors | NVIDIA GPUs work out of the box via `C:\Windows\System32\nvml.dll` |
| CPU Load & Clock | Works **without** admin rights (`GetSystemTimes` + `pdh.dll`) |
| CPU Temp & Power | Uses `LibreHardwareMonitorLib.dll` (.NET Framework) + `PawnIO`; requires admin rights |

## Quick Start

1. Download **`LT360-Vision-Studio-v1.0.0-Windows.zip`** from [Releases](https://github.com/NanoBot21Kor/lt360-vision-studio/releases/latest) and extract it to any folder (e.g., `C:\LT360-Vision-Studio`).
2. Close **DeepCreative (`DeepCool.exe`)** and disable its autostart.
3. Install **Python 3.10+** (x64) for Windows (enable *Add Python to PATH* during setup).
4. Run **`setup.bat`** — installs Python dependencies from `requirements.txt`, downloads official `LibreHardwareMonitorLib.dll` (.NET Framework) into `libs/`, and creates the Start Menu shortcut.
5. Run **`install_autostart.bat`** (approve UAC once) — registers the hidden elevated Task Scheduler task and starts the LCD service immediately.
6. Open the editor anytime via **`Win` → `LT360` → `Enter`** (or visit `http://127.0.0.1:18540`).

To remove autostart and the Start Menu shortcut completely (keeping your `config.json` and `media/`), run **`uninstall_autostart.bat`**.

## Troubleshooting & FAQ

- **Screen resets to the DeepCool logo / turns black:** Another app (usually `DeepCool.exe`) is still holding the WinUSB handle. Close DeepCreative completely and click **USB** in the editor header.
- **CPU temperature shows `--`:** Reading CPU package/die temperature (especially on AMD Ryzen) requires elevated privileges and `PawnIO` via `LibreHardwareMonitorLib.dll`. Launch with `install_autostart.bat` or `run_admin.bat`.
- **Will my antivirus flag `LibreHardwareMonitor` / `PawnIO`?** Some scanners warn about low-level hardware-monitoring drivers. This repository does **not** bundle any pre-built binaries or DLLs — `scripts/setup.ps1` downloads the official release directly from [LibreHardwareMonitor](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor/releases). See [SECURITY.md](SECURITY.md) for full details.
- **Can I run it without Python?** Not as a single `.exe` yet — open Python scripts keep the repository tiny (~210 KB), transparent, and easy to inspect before granting admin rights.

## USB Protocol Reference

- **VID / PID:** `0x3633` / `0x002E` (standard Windows `winusb.inf`, interface 0)
- **Native panel orientation:** portrait **`480×854`** (logical `854×480` frames are rotated **90° counter-clockwise** before baseline JPEG encoding)
- **Command pipe (Bulk OUT `0x04`, 46-byte packet):**
  - Format: `0xAA 0x2E` + payload (`1..42` B) + zero-pad to 44 B + `uint16_le(sum(first_44_bytes) & 0xFFFF)`
  - Enter image mode (required before streaming frames): `[0x05, 0x01]`
  - Brightness / settings: `[0x04, angle, round(25 + pct * 65 / 100), flag]`
- **Image pipe (Bulk OUT `0x02`, 512-byte packets):**
  1. `Start`: `b"Start\x01"` + `uint32_le(len)` + `uint16_le(sum(jpeg) & 0xFFFF)` + `uint16_le(ceil(len / 505))` + 498 zero bytes
  2. `Chunks`: `b"trans"` + `uint16_le(index_from_1)` + 505 bytes payload (zero-padded to 512 B)
  3. `Finish`: `b"DCLdfinish"` + 502 zero bytes
- **Watchdog:** if no USB frame arrives for a few seconds, the cooler plays its built-in logo animation and blanks the LCD automatically.

## Project Structure

```text
app.py                          — main controller, render/USB loop, mutex, silent mode
setup.bat                       — one-click dependency & LibreHardwareMonitor installer
install_autostart.bat           — registers hidden elevated Task Scheduler task
uninstall_autostart.bat         — removes autostart task & Start Menu shortcut
run.bat / run_admin.bat         — manual launchers
requirements.txt                — Python dependencies
lt360/
  lt360_usb.py                  — pure-Python WinUSB driver (ctypes) & rotation
  sensors.py                    — NVML + WinAPI + PDH + LibreHardwareMonitor + 60s history
  media_bg.py                   — background loader (photo/GIF/video/gradient) + vignette
  fonts_util.py                 — system & custom font discovery with LRU cache
  renderer.py                   — 854×480 compositor (text, gradients, sparkline, bar, gauge)
  config_store.py               — config validation & atomic JSON persistence
  web_editor.py                 — local aiohttp server (REST API + live MJPEG stream)
  editor.html                   — offline 5-language visual drag-and-drop editor
scripts/
  setup.ps1                     — setup implementation
  install_autostart.ps1         — Task Scheduler installer
  uninstall_autostart.ps1       — cleanup script
  open_editor.pyw               — silent Start Menu shortcut launcher
  lt360.ico                     — shortcut icon
docs/
  real_hardware.jpg             — real hardware showcase photo
  editor_ui.png                 — offline visual web editor screenshot
  preview_display.png           — graphic widgets demo render
```

## Transparency & AI-Assisted Development

This project was created by **NanoBot21Kor** with AI assistance (reverse engineering the LT360 Vision USB wire protocol, implementing the Python/WinUSB driver, sensor integration, and building the visual web editor). Every feature — USB frame streaming, sensor accuracy, orientation, live preview, and silent Windows autostart — has been tested on real DeepCool LT360 Vision hardware.

## Feedback & Community

- **Bug reports & feature requests:** open an issue in **GitHub Issues** (templates are included).
- **Questions, ideas & sharing themes:** use **GitHub Discussions**.
- Contributions, translations, and reports for other DeepCool LCD models are welcome — see [CONTRIBUTING.md](CONTRIBUTING.md).

## Disclaimer

This is an independent open-source project and is **not** affiliated with, endorsed by, or supported by DeepCool. Use at your own risk.

## License

[MIT](LICENSE) © 2026 NanoBot21Kor
