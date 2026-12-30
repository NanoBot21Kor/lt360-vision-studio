"""LT360 Vision Custom — main tray application and direct WinUSB render engine."""

from __future__ import annotations

import argparse
import ctypes
from datetime import datetime
import io
from pathlib import Path
import sys
import threading
import time
from typing import Any
import webbrowser

from PIL import Image, ImageDraw, ImageFont

from lt360.config_store import ConfigStore
from lt360.lt360_usb import LT360Device
from lt360.media_bg import MediaBackground
from lt360.renderer import FrameRenderer
from lt360.sensors import SensorReader
from lt360.web_editor import WebEditorServer


PROJECT_DIR = Path(__file__).resolve().parent
LOG_PATH = PROJECT_DIR / "lt360.log"
MAX_LOG_BYTES = 256 * 1024

ERROR_ALREADY_EXISTS = 183
ERROR_ACCESS_DENIED = 5
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
_kernel32.CreateMutexW.restype = ctypes.c_void_p
_kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
_kernel32.CloseHandle.restype = ctypes.c_bool


def _init_log() -> None:
    try:
        if LOG_PATH.exists() and LOG_PATH.stat().st_size > MAX_LOG_BYTES:
            LOG_PATH.write_text("", encoding="utf-8")
    except Exception:
        pass


def _log(msg: str) -> None:
    line = f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    try:
        with LOG_PATH.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass
    try:
        if sys.stdout is not None:
            print(line, flush=True)
    except Exception:
        pass


def _acquire_single_instance_mutex(port: int) -> int | None:
    """Return mutex handle if this is the only instance for `port`, else None."""
    name = f"Global\\LT360VisionCustom_Port_{port}"
    handle = _kernel32.CreateMutexW(None, False, name)
    err = ctypes.get_last_error()
    if handle:
        if err == ERROR_ALREADY_EXISTS:
            _kernel32.CloseHandle(handle)
            return None
        return int(handle)
    if err == ERROR_ACCESS_DENIED:
        # Elevated instance already owns the Global mutex
        return None
    # Fallback to Local namespace if Global is unavailable for another reason
    local_name = f"Local\\LT360VisionCustom_Port_{port}"
    handle = _kernel32.CreateMutexW(None, False, local_name)
    err = ctypes.get_last_error()
    if handle:
        if err == ERROR_ALREADY_EXISTS:
            _kernel32.CloseHandle(handle)
            return None
        return int(handle)
    return None


def _make_tray_icon() -> Image.Image:
    size = 64
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle([4, 4, size - 4, size - 4], radius=14, fill=(12, 18, 32, 255), outline=(0, 217, 255, 255), width=3)
    try:
        font = ImageFont.truetype(r"C:\Windows\Fonts\segoeuib.ttf", 28)
    except Exception:
        font = ImageFont.load_default()
    draw.text((size // 2, size // 2), "LT", fill=(0, 235, 255, 255), font=font, anchor="mm")
    return img


class LT360App:
    def __init__(self, port: int = 18540, test_media: str | None = None, mutex_handle: int | None = None) -> None:
        self.store = ConfigStore()
        self.test_media = test_media
        self._mutex_handle = mutex_handle
        self.sensors = SensorReader(interval_s=1.0)
        self.bg = MediaBackground()
        self.renderer = FrameRenderer(self.bg)
        self.device = LT360Device(timeout_ms=3000)
        self.web = WebEditorServer(self, port=port)

        self._stop_event = threading.Event()
        self._wakeup = threading.Event()
        self._preview_cond = threading.Condition()
        self._preview_seq = 0
        self._render_thread: threading.Thread | None = None
        self._lock = threading.RLock()
        self._preview_jpeg: bytes = b""
        self._boxes: dict[str, list[int]] = {}
        self._connected = False
        self._paused = False
        self._actual_fps = 0.0
        self._last_error = ""
        self._last_brightness: int | None = None
        self._last_reconnect_try = 0.0
        self._tray_icon: Any = None

    def get_config(self) -> dict[str, Any]:
        return self.store.get()

    def apply_config(self, raw_cfg: dict[str, Any], persist: bool = True) -> dict[str, Any]:
        cfg = self.store.update(raw_cfg, persist=persist)
        # Apply brightness change if device is connected
        bright = int(cfg["device"].get("brightness", 100))
        if bright != self._last_brightness and self._connected and self.device.cmd_pipe is not None:
            try:
                self.device.set_brightness(bright)
                self._last_brightness = bright
            except Exception as exc:
                self._last_error = f"brightness: {exc}"
        # Wake render loop immediately so edits feel instant
        self._wakeup.set()
        return cfg

    def wait_preview_frame(self, last_seq: int, timeout: float = 0.5) -> tuple[int, bytes]:
        with self._preview_cond:
            if self._preview_seq == last_seq and not self._stop_event.is_set():
                self._preview_cond.wait(timeout=timeout)
            return self._preview_seq, self._preview_jpeg

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "connected": self._connected,
                "paused": self._paused,
                "actual_fps": round(self._actual_fps, 1),
                "last_error": self._last_error,
                "media_error": self.bg.last_error,
                "active_media": self.bg.active_path,
                "boxes": dict(self._boxes),
                "sensors": self.sensors.get_snapshot().to_dict(),
                "url": self.web.url,
            }

    def next_media(self) -> str:
        prev = self.bg.next_media()
        self._wakeup.set()
        deadline = time.perf_counter() + 0.25
        while time.perf_counter() < deadline:
            cur = self.bg.active_path
            if cur and cur != prev:
                return cur
            time.sleep(0.02)
        return self.bg.active_path

    def get_preview_jpeg(self) -> bytes:
        with self._lock:
            return self._preview_jpeg

    def reconnect_device(self) -> bool:
        try:
            self.device.open(enter_mode=True)
            cfg = self.store.get()
            bright = int(cfg["device"].get("brightness", 100))
            if self.device.cmd_pipe is not None:
                try:
                    self.device.set_brightness(bright)
                    self._last_brightness = bright
                except Exception:
                    pass
            with self._lock:
                self._connected = True
                self._last_error = ""
            _log(f"[LT360] Connected: {self.device.device_path}")
            return True
        except Exception as exc:
            with self._lock:
                self._connected = False
                self._last_error = str(exc)
            return False

    def set_paused(self, paused: bool) -> bool:
        with self._lock:
            self._paused = bool(paused)
            return self._paused

    def request_shutdown(self) -> None:
        _log("[LT360] Shutdown requested via web editor")

        def _do_stop() -> None:
            icon = self._tray_icon
            self.stop()
            if icon is not None:
                try:
                    icon.stop()
                except Exception:
                    pass

        threading.Timer(0.2, _do_stop).start()

    def _effective_config(self) -> dict[str, Any]:
        cfg = self.store.get()
        if self.test_media:
            cfg["background"]["mode"] = "media"
            cfg["background"]["path"] = self.test_media
        return cfg

    def _render_loop(self) -> None:
        self.reconnect_device()
        frame_times: list[float] = []

        while not self._stop_event.is_set():
            self._wakeup.clear()
            t0 = time.perf_counter()
            cfg = self._effective_config()
            dev_cfg = cfg["device"]
            quality = int(dev_cfg.get("jpeg_quality", 82))
            rotation = int(dev_cfg.get("rotation", 90))
            snap = self.sensors.get_snapshot()

            # Always render logical 854x480 frame; encode preview JPEG only when needed
            try:
                frame_img, boxes = self.renderer.render(
                    cfg,
                    snap,
                    history=self.sensors.get_history(),
                    now_perf=t0,
                )
                with self._lock:
                    self._boxes = boxes
                if self.web.preview_clients > 0 or self._preview_seq == 0:
                    pbuf = io.BytesIO()
                    frame_img.save(pbuf, format="JPEG", quality=min(quality, 82), progressive=False, optimize=False)
                    p_bytes = pbuf.getvalue()
                    with self._lock:
                        self._preview_jpeg = p_bytes
                    with self._preview_cond:
                        self._preview_seq += 1
                        self._preview_cond.notify_all()
            except Exception as exc:
                with self._lock:
                    self._last_error = f"render: {exc}"
                time.sleep(0.25)
                continue

            # Push rotated frame to physical LT360 Vision screen if not paused
            if not self._paused:
                if not self._connected:
                    now = time.perf_counter()
                    if now - self._last_reconnect_try >= 2.0:
                        self._last_reconnect_try = now
                        self.reconnect_device()

                if self._connected:
                    try:
                        self.device.send_pil_image(frame_img, quality=quality, rotation=rotation)
                    except Exception as exc:
                        self.device.close()
                        with self._lock:
                            self._connected = False
                            self._last_error = f"usb: {exc}"
                        _log(f"[LT360] USB error, will retry: {exc}")

            t_end = time.perf_counter()
            frame_times.append(t_end)
            # Keep last 2 seconds for smooth FPS readout
            cutoff = t_end - 2.0
            while frame_times and frame_times[0] < cutoff:
                frame_times.pop(0)
            if len(frame_times) >= 2:
                span = frame_times[-1] - frame_times[0]
                if span > 0.05:
                    with self._lock:
                        self._actual_fps = (len(frame_times) - 1) / span

            target_fps = int(dev_cfg.get("fps", 20)) if self.bg.is_animated else 2
            period = 1.0 / max(1, target_fps)
            sleep_s = period - (time.perf_counter() - t0)
            if sleep_s > 0.002:
                self._wakeup.wait(sleep_s)

    def start(self, open_editor: bool = False, use_tray: bool = True, duration_s: float | None = None) -> None:
        _init_log()
        self.sensors.start()
        if not self.web.start():
            _log(f"[LT360] Warning: web editor failed to start: {self.web.error}")
        else:
            _log(f"[LT360] Web editor running at {self.web.url}")

        self._render_thread = threading.Thread(target=self._render_loop, name="lt360-render", daemon=True)
        self._render_thread.start()

        if open_editor:
            threading.Timer(0.6, lambda: webbrowser.open(self.web.url)).start()

        if not use_tray:
            try:
                if duration_s is not None:
                    self._stop_event.wait(duration_s)
                else:
                    while not self._stop_event.is_set():
                        self._stop_event.wait(0.5)
            except KeyboardInterrupt:
                pass
            finally:
                self.stop()
            return

        import pystray

        def on_open(_icon: Any, _item: Any) -> None:
            webbrowser.open(self.web.url)

        def on_toggle_pause(_icon: Any, _item: Any) -> None:
            self.set_paused(not self._paused)

        def on_reconnect(_icon: Any, _item: Any) -> None:
            self.reconnect_device()

        def on_exit(icon: Any, _item: Any) -> None:
            self.stop()
            icon.stop()

        menu = pystray.Menu(
            pystray.MenuItem("Открыть редактор", on_open, default=True),
            pystray.MenuItem(
                lambda _item: "Возобновить экран" if self._paused else "Пауза",
                on_toggle_pause,
            ),
            pystray.MenuItem("Переподключить USB", on_reconnect),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Выход", on_exit),
        )
        self._tray_icon = pystray.Icon("LT360VisionCustom", _make_tray_icon(), "LT360 Vision Custom", menu)
        try:
            self._tray_icon.run()
        finally:
            self.stop()

    def stop(self) -> None:
        if self._stop_event.is_set():
            return
        self._stop_event.set()
        self._wakeup.set()
        with self._preview_cond:
            self._preview_cond.notify_all()
        if self._render_thread is not None:
            self._render_thread.join(timeout=2.0)
        self.web.stop()
        self.sensors.stop()
        self.bg.close()
        self.device.close()
        if self._mutex_handle is not None:
            try:
                _kernel32.CloseHandle(self._mutex_handle)
            except Exception:
                pass
            self._mutex_handle = None
        _log("[LT360] Stopped cleanly")


def main() -> None:
    parser = argparse.ArgumentParser(description="LT360 Vision Custom direct USB controller & visual editor")
    parser.add_argument("--open-editor", action="store_true", help="Open web editor in default browser on startup")
    parser.add_argument("--no-tray", action="store_true", help="Run without system tray icon (console mode)")
    parser.add_argument("--duration", type=float, default=None, help="Auto-exit after N seconds (--no-tray only)")
    parser.add_argument("--port", type=int, default=18540, help="Local web editor port (default 18540)")
    parser.add_argument("--test-media", type=str, default=None, help="Temporary background media override (not saved)")
    args = parser.parse_args()

    _init_log()
    mutex_handle = _acquire_single_instance_mutex(args.port)
    if mutex_handle is None:
        _log(f"[LT360] Another instance is already running on port {args.port}; exiting.")
        return

    app = LT360App(port=args.port, test_media=args.test_media, mutex_handle=mutex_handle)
    app.start(open_editor=args.open_editor, use_tray=not args.no_tray, duration_s=args.duration)


if __name__ == "__main__":
    main()
