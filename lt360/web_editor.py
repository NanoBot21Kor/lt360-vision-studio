"""Local aiohttp web server powering the visual drag-and-drop LT360 editor."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
import re
import threading
from typing import Any, Protocol

from aiohttp import web

from .fonts_util import list_fonts
from .media_bg import ANIM_EXTS, IMAGE_EXTS, VIDEO_EXTS

PACKAGE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = PACKAGE_DIR.parent
MEDIA_DIR = PROJECT_DIR / "media"
EDITOR_HTML_PATH = PACKAGE_DIR / "editor.html"
MEDIA_DIR.mkdir(parents=True, exist_ok=True)

ALLOWED_MEDIA_EXTS = IMAGE_EXTS | ANIM_EXTS | VIDEO_EXTS


class EditorHost(Protocol):
    def get_config(self) -> dict[str, Any]: ...
    def apply_config(self, raw_cfg: dict[str, Any], persist: bool = True) -> dict[str, Any]: ...
    def get_status(self) -> dict[str, Any]: ...
    def get_preview_jpeg(self) -> bytes: ...
    def wait_preview_frame(self, last_seq: int, timeout: float = 0.5) -> tuple[int, bytes]: ...
    def reconnect_device(self) -> bool: ...
    def set_paused(self, paused: bool) -> bool: ...
    def request_shutdown(self) -> None: ...
    def next_media(self) -> str: ...


def _sanitize_filename(name: str) -> str:
    base = Path(name).name
    stem = re.sub(r"[^\w\-\. ]+", "_", Path(base).stem).strip(" ._") or "media"
    ext = Path(base).suffix.lower()
    if ext not in ALLOWED_MEDIA_EXTS:
        ext = ".gif"
    return f"{stem}{ext}"


def _open_native_file_dialog() -> str:
    import tkinter as tk
    from tkinter import filedialog

    root = tk.Tk()
    root.withdraw()
    try:
        root.attributes("-topmost", True)
    except Exception:
        pass
    try:
        selected = filedialog.askopenfilename(
            title="Выберите фон (GIF, видео или картинка)",
            filetypes=[
                ("Медиафайлы", "*.gif *.mp4 *.webm *.mov *.mkv *.avi *.m4v *.png *.jpg *.jpeg *.webp *.bmp"),
                ("GIF и анимация", "*.gif *.webp"),
                ("Видео", "*.mp4 *.webm *.mov *.mkv *.avi *.m4v"),
                ("Изображения", "*.png *.jpg *.jpeg *.bmp *.webp"),
                ("Все файлы", "*.*"),
            ],
        )
        return selected or ""
    finally:
        root.destroy()


def _list_saved_media() -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    if not MEDIA_DIR.exists():
        return items
    for p in sorted(MEDIA_DIR.iterdir(), key=lambda x: x.stat().st_mtime if x.exists() else 0, reverse=True):
        if p.is_file() and p.suffix.lower() in ALLOWED_MEDIA_EXTS:
            items.append(
                {
                    "name": p.name,
                    "path": str(p),
                    "size_mb": round(p.stat().st_size / (1024 * 1024), 2),
                    "ext": p.suffix.lower(),
                }
            )
    return items


class WebEditorServer:
    def __init__(self, host_app: EditorHost, bind_host: str = "127.0.0.1", port: int = 18540) -> None:
        self.host_app = host_app
        self.bind_host = bind_host
        self.port = port
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stop_event: asyncio.Event | None = None
        self._ready = threading.Event()
        self._clients_lock = threading.Lock()
        self.preview_clients: int = 0
        self.error: str = ""

    @property
    def url(self) -> str:
        return f"http://{self.bind_host}:{self.port}"

    def _build_app(self) -> web.Application:
        app = web.Application(client_max_size=256 * 1024 * 1024)

        async def handle_index(_request: web.Request) -> web.Response:
            html = EDITOR_HTML_PATH.read_text(encoding="utf-8")
            return web.Response(text=html, content_type="text/html", charset="utf-8")

        async def handle_get_config(_request: web.Request) -> web.Response:
            return web.json_response(self.host_app.get_config())

        async def handle_post_config(request: web.Request) -> web.Response:
            data = await request.json()
            if not isinstance(data, dict):
                return web.json_response({"error": "Invalid config JSON"}, status=400)
            persist = request.query.get("persist", "1") != "0"
            cfg = self.host_app.apply_config(data, persist=persist)
            status = self.host_app.get_status()
            return web.json_response({"config": cfg, "boxes": status.get("boxes", {})})

        async def handle_fonts(_request: web.Request) -> web.Response:
            return web.json_response({"fonts": list_fonts()})

        async def handle_sensors(_request: web.Request) -> web.Response:
            return web.json_response(self.host_app.get_status())

        async def handle_preview(_request: web.Request) -> web.Response:
            jpg = self.host_app.get_preview_jpeg()
            if not jpg:
                return web.Response(status=204)
            return web.Response(
                body=jpg,
                content_type="image/jpeg",
                headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
            )

        async def handle_preview_mjpeg(request: web.Request) -> web.StreamResponse:
            resp = web.StreamResponse(
                status=200,
                headers={
                    "Content-Type": "multipart/x-mixed-replace; boundary=frame",
                    "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
                    "Pragma": "no-cache",
                    "Connection": "close",
                },
            )
            await resp.prepare(request)
            with self._clients_lock:
                self.preview_clients += 1
            last_seq = -1
            try:
                while True:
                    seq, jpg = await asyncio.to_thread(self.host_app.wait_preview_frame, last_seq, 0.5)
                    if self._stop_event is not None and self._stop_event.is_set():
                        break
                    if jpg and seq != last_seq:
                        last_seq = seq
                        header = (
                            b"--frame\r\n"
                            b"Content-Type: image/jpeg\r\n"
                            + f"Content-Length: {len(jpg)}\r\n\r\n".encode("ascii")
                        )
                        await resp.write(header + jpg + b"\r\n")
            except (ConnectionResetError, asyncio.CancelledError, OSError, web.HTTPException):
                pass
            finally:
                with self._clients_lock:
                    self.preview_clients = max(0, self.preview_clients - 1)
            return resp

        async def handle_media_list(_request: web.Request) -> web.Response:
            return web.json_response({"items": _list_saved_media()})

        async def handle_upload_media(request: web.Request) -> web.Response:
            ctype = request.content_type or ""
            filename = request.query.get("filename", "")
            saved_paths: list[Path] = []

            if ctype.startswith("multipart/"):
                reader = await request.multipart()
                while True:
                    part = await reader.next()
                    if part is None:
                        break
                    if part.name == "file" or part.filename:
                        fname = _sanitize_filename(part.filename or filename or "upload.gif")
                        dest_path = MEDIA_DIR / fname
                        with dest_path.open("wb") as f:
                            while True:
                                chunk = await part.read_chunk(1024 * 1024)
                                if not chunk:
                                    break
                                f.write(chunk)
                        if dest_path.exists():
                            saved_paths.append(dest_path)
            else:
                fname = _sanitize_filename(filename or "upload.gif")
                dest_path = MEDIA_DIR / fname
                with dest_path.open("wb") as f:
                    async for chunk in request.content.iter_chunked(1024 * 1024):
                        f.write(chunk)
                if dest_path.exists():
                    saved_paths.append(dest_path)

            if not saved_paths:
                return web.json_response({"error": "No file received"}, status=400)

            cfg = self.host_app.get_config()
            bg = cfg["background"]
            bg["mode"] = "media"
            if bg.get("playlist_enabled"):
                items = list(bg.get("playlist_items") or [])
                existing_keys = {os.path.normcase(os.path.normpath(x)) for x in items if isinstance(x, str)}
                for sp in saved_paths:
                    sp_str = str(sp)
                    k = os.path.normcase(os.path.normpath(sp_str))
                    if k not in existing_keys:
                        items.append(sp_str)
                        existing_keys.add(k)
                bg["playlist_items"] = items
                if not bg.get("path"):
                    bg["path"] = str(saved_paths[0])
            else:
                bg["path"] = str(saved_paths[-1])

            updated = self.host_app.apply_config(cfg)
            return web.json_response(
                {
                    "paths": [str(p) for p in saved_paths],
                    "path": str(saved_paths[-1]),
                    "name": saved_paths[-1].name,
                    "config": updated,
                    "items": _list_saved_media(),
                }
            )

        async def handle_media_next(_request: web.Request) -> web.Response:
            active = await asyncio.to_thread(self.host_app.next_media)
            return web.json_response({"ok": True, "active_media": active})

        async def handle_media_delete(request: web.Request) -> web.Response:
            try:
                body = await request.json()
            except Exception:
                return web.json_response({"error": "Invalid JSON"}, status=400)
            raw_path = str((body or {}).get("path") or "").strip()
            if not raw_path:
                return web.json_response({"error": "Missing path"}, status=400)
            try:
                target = Path(raw_path).resolve()
                media_root = MEDIA_DIR.resolve()
            except Exception:
                return web.json_response({"error": "Invalid path"}, status=400)
            if target.parent != media_root or not target.is_file():
                return web.json_response({"error": "Only files inside media/ can be deleted"}, status=400)

            try:
                target.unlink()
            except OSError as exc:
                return web.json_response({"error": f"Failed to delete file: {exc}"}, status=500)

            del_key = os.path.normcase(os.path.normpath(str(target)))
            cfg = self.host_app.get_config()
            bg = cfg["background"]
            new_items = [
                x for x in (bg.get("playlist_items") or [])
                if isinstance(x, str) and os.path.normcase(os.path.normpath(x)) != del_key
            ]
            bg["playlist_items"] = new_items
            cur_path = str(bg.get("path") or "")
            if cur_path and os.path.normcase(os.path.normpath(cur_path)) == del_key:
                remaining = _list_saved_media()
                bg["path"] = new_items[0] if new_items else (remaining[0]["path"] if remaining else "")
            updated = self.host_app.apply_config(cfg)
            return web.json_response({"ok": True, "config": updated, "items": _list_saved_media()})

        async def handle_browse_media(_request: web.Request) -> web.Response:
            selected = await asyncio.to_thread(_open_native_file_dialog)
            if not selected:
                return web.json_response({"cancelled": True, "path": ""})
            cfg = self.host_app.get_config()
            cfg["background"]["mode"] = "media"
            cfg["background"]["path"] = selected
            updated = self.host_app.apply_config(cfg)
            return web.json_response({"cancelled": False, "path": selected, "config": updated})

        async def handle_reconnect(_request: web.Request) -> web.Response:
            ok = self.host_app.reconnect_device()
            return web.json_response({"connected": ok})

        async def handle_pause(request: web.Request) -> web.Response:
            body = await request.json() if request.can_read_body else {}
            paused = bool(body.get("paused", False))
            cur = self.host_app.set_paused(paused)
            return web.json_response({"paused": cur})

        async def handle_shutdown(_request: web.Request) -> web.Response:
            self.host_app.request_shutdown()
            return web.json_response({"shutting_down": True})

        app.router.add_get("/", handle_index)
        app.router.add_get("/api/config", handle_get_config)
        app.router.add_post("/api/config", handle_post_config)
        app.router.add_get("/api/fonts", handle_fonts)
        app.router.add_get("/api/sensors", handle_sensors)
        app.router.add_get("/api/preview.jpg", handle_preview)
        app.router.add_get("/api/preview.mjpeg", handle_preview_mjpeg)
        app.router.add_get("/api/media-list", handle_media_list)
        app.router.add_post("/api/upload-media", handle_upload_media)
        app.router.add_post("/api/browse-media", handle_browse_media)
        app.router.add_post("/api/media/next", handle_media_next)
        app.router.add_post("/api/media/delete", handle_media_delete)
        app.router.add_post("/api/device/reconnect", handle_reconnect)
        app.router.add_post("/api/device/pause", handle_pause)
        app.router.add_post("/api/device/shutdown", handle_shutdown)
        return app

    async def _serve(self) -> None:
        self._stop_event = asyncio.Event()
        app = self._build_app()
        runner = web.AppRunner(app, access_log=None)
        await runner.setup()
        site = web.TCPSite(runner, self.bind_host, self.port)
        try:
            await site.start()
        except Exception as exc:
            self.error = str(exc)
            self._ready.set()
            await runner.cleanup()
            return
        self._ready.set()
        try:
            await self._stop_event.wait()
        finally:
            await runner.cleanup()

    def _run_thread(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        try:
            loop.run_until_complete(self._serve())
        finally:
            loop.close()

    def start(self, wait_timeout: float = 5.0) -> bool:
        if self._thread is not None and self._thread.is_alive():
            return not self.error
        self._ready.clear()
        self.error = ""
        self._thread = threading.Thread(target=self._run_thread, name="lt360-web", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=wait_timeout)
        return not self.error

    def stop(self) -> None:
        if self._loop is not None and self._stop_event is not None:
            try:
                self._loop.call_soon_threadsafe(self._stop_event.set)
            except Exception:
                pass
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
