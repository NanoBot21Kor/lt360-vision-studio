"""Background media loader and generator (solid, gradient, image, GIF, video)."""

from __future__ import annotations

import math
import os
from pathlib import Path
import random
import threading
import time
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageSequence

SCREEN_WIDTH = 854
SCREEN_HEIGHT = 480

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp"}
ANIM_EXTS = {".gif", ".webp"}
VIDEO_EXTS = {".mp4", ".webm", ".mov", ".mkv", ".avi", ".m4v"}
MAX_GIF_FRAMES = 240


def _norm_path_key(p: str) -> str:
    return os.path.normcase(os.path.normpath(p))


def hex_to_rgb(color: str, fallback: tuple[int, int, int] = (0, 0, 0)) -> tuple[int, int, int]:
    try:
        s = color.strip().lstrip("#")
        if len(s) == 6:
            return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
    except Exception:
        pass
    return fallback


def make_linear_gradient(
    width: int,
    height: int,
    color1: tuple[int, int, int],
    color2: tuple[int, int, int],
    angle_deg: float = 0.0,
) -> np.ndarray:
    """Return (height, width, 3) uint8 RGB linear gradient array."""
    rad = math.radians(angle_deg)
    dx = math.cos(rad)
    dy = math.sin(rad)

    xs = np.linspace(-0.5, 0.5, width, dtype=np.float32)
    ys = np.linspace(-0.5, 0.5, height, dtype=np.float32)
    grid_x, grid_y = np.meshgrid(xs, ys)
    proj = grid_x * dx + grid_y * dy
    pmin = float(proj.min())
    pmax = float(proj.max())
    span = pmax - pmin
    t = np.zeros_like(proj) if span < 1e-6 else (proj - pmin) / span

    c1 = np.array(color1, dtype=np.float32)
    c2 = np.array(color2, dtype=np.float32)
    arr = c1[None, None, :] * (1.0 - t[:, :, None]) + c2[None, None, :] * t[:, :, None]
    return np.clip(arr, 0, 255).astype(np.uint8)


def fit_frame_rgb(arr: np.ndarray, width: int, height: int, fit: str = "cover") -> np.ndarray:
    """Resize/crop an RGB numpy array (H, W, 3) to (height, width, 3)."""
    sh, sw = arr.shape[:2]
    if sw == width and sh == height:
        return arr
    if sw == 0 or sh == 0:
        return np.zeros((height, width, 3), dtype=np.uint8)

    if fit == "contain":
        scale = min(width / sw, height / sh)
        nw = max(1, int(round(sw * scale)))
        nh = max(1, int(round(sh * scale)))
        resized = cv2.resize(arr, (nw, nh), interpolation=cv2.INTER_LINEAR)
        canvas = np.zeros((height, width, 3), dtype=np.uint8)
        ox = (width - nw) // 2
        oy = (height - nh) // 2
        canvas[oy : oy + nh, ox : ox + nw] = resized
        return canvas

    # cover
    scale = max(width / sw, height / sh)
    nw = max(width, int(round(sw * scale)))
    nh = max(height, int(round(sh * scale)))
    resized = cv2.resize(arr, (nw, nh), interpolation=cv2.INTER_LINEAR)
    ox = (nw - width) // 2
    oy = (nh - height) // 2
    return np.ascontiguousarray(resized[oy : oy + height, ox : ox + width])


def apply_dim(arr: np.ndarray, dim_pct: int) -> np.ndarray:
    pct = max(0, min(80, int(dim_pct)))
    if pct <= 0:
        return arr
    factor = (100 - pct) / 100.0
    return np.clip(arr.astype(np.float32) * factor, 0, 255).astype(np.uint8)


_vignette_mask_cache: dict[tuple[int, int, int], np.ndarray] = {}


def apply_vignette(arr: np.ndarray, top_pct: int, bottom_pct: int) -> np.ndarray:
    """Apply smooth vertical edge darkening at top (~36%) and bottom (~38%) while keeping center vivid."""
    tp = max(0, min(80, int(top_pct)))
    bp = max(0, min(80, int(bottom_pct)))
    if tp <= 0 and bp <= 0:
        return arr
    h = arr.shape[0]
    key = (h, tp, bp)
    mask = _vignette_mask_cache.get(key)
    if mask is None:
        mask = np.ones((h, 1, 1), dtype=np.float32)
        if tp > 0:
            top_h = max(1, int(round(h * 0.36)))
            t = np.linspace(0.0, 1.0, top_h, dtype=np.float32)
            # Cubic ease-out from dark edge (1 - tp/100) to 1.0
            ease = 1.0 - (1.0 - t) ** 2.2
            edge_min = 1.0 - (tp / 100.0)
            mask[:top_h, 0, 0] *= edge_min + (1.0 - edge_min) * ease
        if bp > 0:
            bot_h = max(1, int(round(h * 0.38)))
            t = np.linspace(0.0, 1.0, bot_h, dtype=np.float32)
            ease = 1.0 - (t ** 2.2)
            edge_min = 1.0 - (bp / 100.0)
            mask[h - bot_h :, 0, 0] *= edge_min + (1.0 - edge_min) * ease
        if len(_vignette_mask_cache) > 64:
            _vignette_mask_cache.clear()
        _vignette_mask_cache[key] = mask
    return np.clip(arr.astype(np.float32) * mask, 0, 255).astype(np.uint8)


class MediaBackground:
    """Thread-safe 854x480 background frame provider."""

    def __init__(self, width: int = SCREEN_WIDTH, height: int = SCREEN_HEIGHT) -> None:
        self.width = width
        self.height = height
        self._lock = threading.RLock()
        self._key: tuple[Any, ...] | None = None
        self._mode: str = "gradient"
        self._is_animated: bool = False
        self._static_frame: Image.Image = Image.new("RGB", (width, height), (11, 16, 32))

        # GIF/WebP animation cache
        self._gif_frames: list[Image.Image] = []
        self._gif_cum_ms: list[float] = []
        self._gif_total_ms: float = 0.0
        self._gif_start_t: float = time.perf_counter()

        # Video state
        self._cap: cv2.VideoCapture | None = None
        self._video_fps: float = 24.0
        self._video_last_t: float = 0.0
        self._video_frame: Image.Image | None = None
        self._video_fit: str = "cover"
        self._video_dim: int = 0
        self._video_vtop: int = 0
        self._video_vbot: int = 0
        self._active_path: str = ""
        self._playlist_sig: tuple[Any, ...] | None = None
        self._playlist_items: list[str] = []
        self._playlist_queue: list[str] = []
        self._playlist_current: str = ""
        self._playlist_switched_at: float = 0.0
        self._pending_next: bool = False
        self.last_error: str = ""

    @property
    def active_path(self) -> str:
        with self._lock:
            return self._active_path

    def next_media(self) -> str:
        with self._lock:
            self._pending_next = True
            return self._active_path

    def _pick_next_unlocked(self, shuffle: bool) -> str:
        if not self._playlist_items:
            return ""
        if not self._playlist_queue:
            self._playlist_queue = list(self._playlist_items)
            if shuffle:
                random.shuffle(self._playlist_queue)
            if (
                len(self._playlist_queue) > 1
                and self._playlist_current
                and _norm_path_key(self._playlist_queue[0]) == _norm_path_key(self._playlist_current)
            ):
                self._playlist_queue[0], self._playlist_queue[-1] = self._playlist_queue[-1], self._playlist_queue[0]
        picked = self._playlist_queue.pop(0)
        self._playlist_current = picked
        self._playlist_switched_at = time.perf_counter()
        return picked

    @property
    def is_animated(self) -> bool:
        with self._lock:
            return self._is_animated

    def configure(self, bg_cfg: dict[str, Any]) -> None:
        mode = str(bg_cfg.get("mode", "gradient"))
        path = str(bg_cfg.get("path", "") or "")
        fit = str(bg_cfg.get("fit", "cover"))
        dim = int(bg_cfg.get("dim", 0))
        vtop = int(bg_cfg.get("vignette_top", 0))
        vbot = int(bg_cfg.get("vignette_bottom", 0))
        c1 = str(bg_cfg.get("color1", "#0b1020"))
        c2 = str(bg_cfg.get("color2", "#1d2b53"))
        angle = int(bg_cfg.get("gradient_angle", 135))

        playlist_enabled = bool(bg_cfg.get("playlist_enabled", False))
        if mode == "media" and playlist_enabled:
            valid_items: list[str] = []
            seen_keys: set[str] = set()
            for raw_item in bg_cfg.get("playlist_items") or []:
                if not isinstance(raw_item, str):
                    continue
                s = raw_item.strip()
                if not s:
                    continue
                k = _norm_path_key(s)
                if k in seen_keys:
                    continue
                if Path(s).is_file():
                    seen_keys.add(k)
                    valid_items.append(s)

            if valid_items:
                shuffle = bool(bg_cfg.get("playlist_shuffle", True))
                try:
                    interval_s = max(5, min(3600, int(bg_cfg.get("playlist_interval_s", 30))))
                except (TypeError, ValueError):
                    interval_s = 30
                finish_loop = bool(bg_cfg.get("playlist_finish_loop", True))
                with self._lock:
                    sig = (tuple(_norm_path_key(x) for x in valid_items), shuffle)
                    if sig != self._playlist_sig:
                        self._playlist_sig = sig
                        self._playlist_items = list(valid_items)
                        cur_key = _norm_path_key(self._playlist_current) if self._playlist_current else ""
                        matched = next((x for x in valid_items if _norm_path_key(x) == cur_key), None)
                        if matched is not None:
                            self._playlist_current = matched
                            rem = [x for x in valid_items if _norm_path_key(x) != cur_key]
                            if shuffle:
                                random.shuffle(rem)
                            self._playlist_queue = rem
                        else:
                            self._playlist_queue = []
                            self._pick_next_unlocked(shuffle)

                    now = time.perf_counter()
                    force_next = self._pending_next
                    self._pending_next = False
                    if force_next and len(self._playlist_items) > 1:
                        self._pick_next_unlocked(shuffle)
                    elif len(self._playlist_items) > 1:
                        elapsed_s = now - self._playlist_switched_at
                        if finish_loop and self._gif_frames and self._gif_total_ms > 0.0:
                            loop_s = self._gif_total_ms / 1000.0
                            target_s = math.ceil(interval_s / loop_s) * loop_s
                            due = (now - self._gif_start_t) >= target_s
                        else:
                            due = elapsed_s >= interval_s
                        if due:
                            self._pick_next_unlocked(shuffle)
                    path = self._playlist_current
            else:
                with self._lock:
                    self._playlist_sig = None
                    self._playlist_current = ""
                    self._playlist_queue = []
                    self._pending_next = False
        else:
            with self._lock:
                self._playlist_sig = None
                self._pending_next = False

        mtime = 0
        if mode == "media" and path:
            p = Path(path)
            if p.is_file():
                try:
                    mtime = p.stat().st_mtime_ns
                except OSError:
                    mtime = 0

        key = (mode, path, mtime, fit, dim, vtop, vbot, c1, c2, angle)
        with self._lock:
            self._active_path = path if mode == "media" else ""
            if key == self._key:
                return
            self._release_video_unlocked()
            self._gif_frames.clear()
            self._gif_cum_ms.clear()
            self._gif_total_ms = 0.0
            self._is_animated = False
            self.last_error = ""
            self._key = key
            self._mode = mode

            if mode == "color":
                rgb = hex_to_rgb(c1, (11, 16, 32))
                arr = np.full((self.height, self.width, 3), rgb, dtype=np.uint8)
                arr = apply_vignette(apply_dim(arr, dim), vtop, vbot)
                self._static_frame = Image.fromarray(arr, mode="RGB")
                return

            if mode == "media" and path:
                p = Path(path)
                if p.is_file():
                    if self._load_media_unlocked(p, fit, dim, vtop, vbot):
                        return
                else:
                    self.last_error = f"Файл не найден: {path}"

            # Default / fallback: gradient
            grad = make_linear_gradient(
                self.width,
                self.height,
                hex_to_rgb(c1, (11, 16, 32)),
                hex_to_rgb(c2, (29, 43, 83)),
                float(angle),
            )
            grad = apply_vignette(apply_dim(grad, dim), vtop, vbot)
            self._static_frame = Image.fromarray(grad, mode="RGB")

    def _load_media_unlocked(self, path: Path, fit: str, dim: int, vtop: int, vbot: int) -> bool:
        ext = path.suffix.lower()
        try:
            if ext in VIDEO_EXTS:
                cap = cv2.VideoCapture(str(path))
                if not cap.isOpened():
                    self.last_error = f"Не удалось открыть видео: {path.name}"
                    return False
                fps = float(cap.get(cv2.CAP_PROP_FPS) or 24.0)
                if not (1.0 <= fps <= 120.0):
                    fps = 24.0
                ok, frame_bgr = cap.read()
                if not ok or frame_bgr is None:
                    cap.release()
                    self.last_error = f"Пустое или повреждённое видео: {path.name}"
                    return False
                rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
                rgb = apply_vignette(apply_dim(fit_frame_rgb(rgb, self.width, self.height, fit), dim), vtop, vbot)
                self._cap = cap
                self._video_fps = fps
                self._video_fit = fit
                self._video_dim = dim
                self._video_vtop = vtop
                self._video_vbot = vbot
                self._video_frame = Image.fromarray(rgb, mode="RGB")
                self._video_last_t = time.perf_counter()
                self._is_animated = True
                return True

            if ext in ANIM_EXTS:
                with Image.open(path) as im:
                    n_frames = getattr(im, "n_frames", 1)
                    if n_frames > 1:
                        step = max(1, (n_frames + MAX_GIF_FRAMES - 1) // MAX_GIF_FRAMES)
                        frames: list[Image.Image] = []
                        cum_ms: list[float] = []
                        total = 0.0
                        for idx, fr in enumerate(ImageSequence.Iterator(im)):
                            if idx % step != 0:
                                continue
                            dur = float(fr.info.get("duration", 50) or 50)
                            if dur < 16.0:
                                dur = 50.0
                            dur *= step
                            arr = np.asarray(fr.convert("RGB"), dtype=np.uint8)
                            arr = apply_vignette(apply_dim(fit_frame_rgb(arr, self.width, self.height, fit), dim), vtop, vbot)
                            frames.append(Image.fromarray(arr, mode="RGB"))
                            total += dur
                            cum_ms.append(total)
                        if frames:
                            self._gif_frames = frames
                            self._gif_cum_ms = cum_ms
                            self._gif_total_ms = total
                            self._gif_start_t = time.perf_counter()
                            self._is_animated = len(frames) > 1
                            self._static_frame = frames[0]
                            return True
                    # Single-frame GIF/WebP
                    arr = np.asarray(im.convert("RGB"), dtype=np.uint8)
                    arr = apply_vignette(apply_dim(fit_frame_rgb(arr, self.width, self.height, fit), dim), vtop, vbot)
                    self._static_frame = Image.fromarray(arr, mode="RGB")
                    return True

            if ext in IMAGE_EXTS:
                with Image.open(path) as im:
                    arr = np.asarray(im.convert("RGB"), dtype=np.uint8)
                    arr = apply_vignette(apply_dim(fit_frame_rgb(arr, self.width, self.height, fit), dim), vtop, vbot)
                    self._static_frame = Image.fromarray(arr, mode="RGB")
                    return True

            self.last_error = f"Неподдерживаемый формат: {ext}"
            return False
        except Exception as exc:
            self.last_error = f"Ошибка загрузки медиа: {exc}"
            return False

    def get_frame(self, now: float | None = None) -> Image.Image:
        t = time.perf_counter() if now is None else now
        with self._lock:
            if self._gif_frames and self._gif_total_ms > 0.0:
                elapsed_ms = ((t - self._gif_start_t) * 1000.0) % self._gif_total_ms
                for idx, end_ms in enumerate(self._gif_cum_ms):
                    if elapsed_ms <= end_ms:
                        return self._gif_frames[idx].copy()
                return self._gif_frames[0].copy()

            if self._cap is not None and self._video_frame is not None:
                frame_period = 1.0 / self._video_fps
                if t - self._video_last_t >= frame_period:
                    self._video_last_t = t
                    ok, frame_bgr = self._cap.read()
                    if not ok or frame_bgr is None:
                        self._cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                        ok, frame_bgr = self._cap.read()
                    if ok and frame_bgr is not None:
                        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
                        rgb = apply_vignette(
                            apply_dim(fit_frame_rgb(rgb, self.width, self.height, self._video_fit), self._video_dim),
                            self._video_vtop,
                            self._video_vbot,
                        )
                        self._video_frame = Image.fromarray(rgb, mode="RGB")
                return self._video_frame.copy()

            return self._static_frame.copy()

    def _release_video_unlocked(self) -> None:
        if self._cap is not None:
            try:
                self._cap.release()
            except Exception:
                pass
            self._cap = None
        self._video_frame = None

    def close(self) -> None:
        with self._lock:
            self._release_video_unlocked()
