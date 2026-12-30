# Changelog

All notable changes to **LT360 Vision Studio** will be documented in this file.

## [1.0.0] - 2026-12-29

### Added
- Direct pure-Python WinUSB driver (`ctypes`) for **DeepCool LT360 Vision** (`VID 0x3633`, `PID 0x002E`) — no DeepCreative required.
- Proper portrait-panel rotation (`854×480` → `480×854` 90° CCW) and `0x05 0x01` image-mode handshake.
- Single-process hardware telemetry: NVIDIA NVML, WinAPI CPU load & RAM, PDH CPU clock (matching Windows Task Manager), and optional `LibreHardwareMonitorLib.dll` / `PawnIO` CPU temp & power.
- Background engine supporting static images, animated `GIF`/`WebP`, video (`MP4`/`WebM`/`MOV`/`MKV`/`AVI`), solid color, linear gradient, dim, and soft top/bottom edge vignette.
- Random background playlist rotation: shuffle-bag order (no back-to-back repeats), per-file checkboxes, configurable interval (`5–3600s` with quick presets), finish-current-GIF-loop option, multi-file upload, manual skip, and safe deletion strictly inside `media/`.
- DeepCool-inspired teal UI styling with Dark (default) and Light theme switcher (`☀ / ☾`, persisted in `localStorage`).
- Widget suite: clock, date, custom text, CPU/GPU/VRAM/RAM metrics, **60-second sparklines**, **thin progress bars**, and **270° arc gauges** (2× supersampled anti-aliasing).
- Per-widget styling: individual system/custom fonts, 2-color linear gradients (`0–360°`), dynamic temperature color interpolation, stroke, drop shadow, and rounded backdrop pills.
- Offline visual drag-and-drop web editor (`127.0.0.1:18540`) with live MJPEG preview, magnetic smart alignment guides (`Alt` to disable), bottom-up `Y` input, layer ordering, duplication, and JSON theme export/import.
- **5-language web editor UI:** English (`EN`), Russian (`RU`), Chinese (`中文`), German (`DE`), and Spanish (`ES`).
- Silent elevated Windows Task Scheduler autostart + Start Menu shortcut launcher.
- Clean portable setup scripts (`setup.bat`, `install_autostart.bat`, `uninstall_autostart.bat`).
