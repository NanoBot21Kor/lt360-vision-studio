"""Persistent configuration store for LT360 Vision Custom."""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import threading
from typing import Any

PROJECT_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = PROJECT_DIR / "config.json"


ALLOWED_WIDGET_TYPES = (
    "clock",
    "date",
    "cpu_temp",
    "cpu_load",
    "cpu_clock",
    "cpu_power",
    "gpu_temp",
    "gpu_load",
    "gpu_vram",
    "gpu_vram_pct",
    "gpu_power",
    "gpu_clock",
    "ram",
    "text",
    "sparkline",
    "bar",
    "gauge",
)

ALLOWED_METRICS = (
    "cpu_temp",
    "cpu_load",
    "gpu_temp",
    "gpu_load",
    "ram",
    "gpu_vram_pct",
    "cpu_power",
    "gpu_power",
)


def make_widget_defaults(overrides: dict[str, Any]) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": "widget",
        "type": "text",
        "label": "Текст",
        "enabled": True,
        "format": "{val}",
        "x": 427,
        "y": 240,
        "font": "segoeuib.ttf",
        "font_size": 42,
        "fill_mode": "solid",
        "color": "#ffffff",
        "gradient_color1": "#00f5ff",
        "gradient_color2": "#a855f7",
        "gradient_angle": 90,
        "stroke_width": 0,
        "stroke_color": "#000000",
        "shadow": True,
        "shadow_color": "#000000",
        "shadow_offset": 3,
        "pill_enabled": False,
        "pill_color": "#0b1020",
        "pill_opacity": 55,
        "pill_radius": 16,
        "pill_pad_x": 18,
        "pill_pad_y": 10,
        # Visual / graphic widget properties (sparkline, bar, gauge)
        "metric": "cpu_temp",
        "width": 180,
        "height": 44,
        "thickness": 3,
        "fill_alpha": 32,
        "track_color": "#ffffff",
        "track_opacity": 18,
        "min_val": 0,
        "max_val": 100,
        "show_value": True,
        # Dynamic temperature color interpolation
        "dynamic_temp": False,
        "temp_warn": 68,
        "temp_hot": 82,
        "color_cool": "#4ade80",
        "color_warn": "#fb923c",
        "color_hot": "#ef4444",
    }
    base.update(overrides)
    return base


def default_config() -> dict[str, Any]:
    return {
        "device": {
            "rotation": 90,
            "brightness": 100,
            "fps": 20,
            "jpeg_quality": 82,
        },
        "background": {
            "mode": "gradient",
            "path": "",
            "fit": "cover",
            "dim": 20,
            "vignette_top": 0,
            "vignette_bottom": 0,
            "color1": "#0b1020",
            "color2": "#1d2b53",
            "gradient_angle": 135,
            "playlist_enabled": False,
            "playlist_items": [],
            "playlist_shuffle": True,
            "playlist_interval_s": 30,
            "playlist_finish_loop": True,
        },
        "widgets": [
            make_widget_defaults(
                {
                    "id": "clock",
                    "type": "clock",
                    "label": "Часы",
                    "format": "%H:%M:%S",
                    "x": 427,
                    "y": 160,
                    "font": "segoeuib.ttf",
                    "font_size": 116,
                    "fill_mode": "gradient",
                    "color": "#ffffff",
                    "gradient_color1": "#00f5ff",
                    "gradient_color2": "#a855f7",
                    "gradient_angle": 0,
                    "stroke_width": 2,
                    "stroke_color": "#050814",
                    "shadow": True,
                    "shadow_offset": 5,
                    "pill_enabled": False,
                }
            ),
            make_widget_defaults(
                {
                    "id": "date",
                    "type": "date",
                    "label": "Дата",
                    "format": "%d.%m.%Y",
                    "x": 427,
                    "y": 255,
                    "font": "segoeui.ttf",
                    "font_size": 32,
                    "fill_mode": "solid",
                    "color": "#cbd5e1",
                    "shadow": True,
                    "shadow_offset": 2,
                    "pill_enabled": False,
                }
            ),
            make_widget_defaults(
                {
                    "id": "cpu_temp",
                    "type": "cpu_temp",
                    "label": "CPU Темп",
                    "format": "CPU {val}°C",
                    "x": 135,
                    "y": 405,
                    "font": "segoeuib.ttf",
                    "font_size": 34,
                    "fill_mode": "gradient",
                    "gradient_color1": "#fb923c",
                    "gradient_color2": "#ef4444",
                    "gradient_angle": 0,
                    "shadow": True,
                    "shadow_offset": 2,
                    "pill_enabled": True,
                    "pill_color": "#090d16",
                    "pill_opacity": 62,
                    "pill_radius": 14,
                    "pill_pad_x": 16,
                    "pill_pad_y": 8,
                }
            ),
            make_widget_defaults(
                {
                    "id": "cpu_load",
                    "type": "cpu_load",
                    "label": "CPU Загрузка",
                    "format": "LOAD {val}%",
                    "x": 325,
                    "y": 405,
                    "font": "consolab.ttf",
                    "font_size": 28,
                    "fill_mode": "gradient",
                    "gradient_color1": "#38bdf8",
                    "gradient_color2": "#818cf8",
                    "gradient_angle": 0,
                    "shadow": True,
                    "shadow_offset": 2,
                    "pill_enabled": True,
                    "pill_color": "#090d16",
                    "pill_opacity": 62,
                    "pill_radius": 14,
                    "pill_pad_x": 14,
                    "pill_pad_y": 10,
                }
            ),
            make_widget_defaults(
                {
                    "id": "gpu_temp",
                    "type": "gpu_temp",
                    "label": "GPU Темп",
                    "format": "GPU {val}°C",
                    "x": 525,
                    "y": 405,
                    "font": "segoeuib.ttf",
                    "font_size": 34,
                    "fill_mode": "gradient",
                    "gradient_color1": "#4ade80",
                    "gradient_color2": "#facc15",
                    "gradient_angle": 0,
                    "shadow": True,
                    "shadow_offset": 2,
                    "pill_enabled": True,
                    "pill_color": "#090d16",
                    "pill_opacity": 62,
                    "pill_radius": 14,
                    "pill_pad_x": 16,
                    "pill_pad_y": 8,
                }
            ),
            make_widget_defaults(
                {
                    "id": "gpu_load",
                    "type": "gpu_load",
                    "label": "GPU Загрузка",
                    "format": "LOAD {val}%",
                    "x": 715,
                    "y": 405,
                    "font": "consolab.ttf",
                    "font_size": 28,
                    "fill_mode": "gradient",
                    "gradient_color1": "#f472b6",
                    "gradient_color2": "#38bdf8",
                    "gradient_angle": 0,
                    "shadow": True,
                    "shadow_offset": 2,
                    "pill_enabled": True,
                    "pill_color": "#090d16",
                    "pill_opacity": 62,
                    "pill_radius": 14,
                    "pill_pad_x": 14,
                    "pill_pad_y": 10,
                }
            ),
            make_widget_defaults(
                {
                    "id": "cpu_clock",
                    "type": "cpu_clock",
                    "label": "CPU Частота",
                    "enabled": False,
                    "format": "{val} GHz",
                    "x": 240,
                    "y": 330,
                    "font": "consolab.ttf",
                    "font_size": 30,
                    "fill_mode": "solid",
                    "color": "#fde047",
                    "pill_enabled": True,
                    "pill_color": "#090d16",
                    "pill_opacity": 55,
                }
            ),
            make_widget_defaults(
                {
                    "id": "ram",
                    "type": "ram",
                    "label": "RAM",
                    "enabled": False,
                    "format": "RAM {val}%",
                    "x": 620,
                    "y": 330,
                    "font": "consolab.ttf",
                    "font_size": 30,
                    "fill_mode": "solid",
                    "color": "#67e8f9",
                    "pill_enabled": True,
                    "pill_color": "#090d16",
                    "pill_opacity": 55,
                }
            ),
        ],
    }


def _clamp_int(val: Any, lo: int, hi: int, fallback: int) -> int:
    try:
        return max(lo, min(hi, int(round(float(val)))))
    except Exception:
        return fallback


def _valid_hex(val: Any, fallback: str) -> str:
    if isinstance(val, str):
        s = val.strip()
        if len(s) == 7 and s.startswith("#"):
            try:
                int(s[1:], 16)
                return s.lower()
            except ValueError:
                pass
    return fallback


def normalize_config(raw: dict[str, Any]) -> dict[str, Any]:
    dflt = default_config()
    cfg = copy.deepcopy(dflt)

    if isinstance(raw.get("device"), dict):
        dev = raw["device"]
        rot = _clamp_int(dev.get("rotation", 90), 0, 270, 90)
        if rot not in (0, 90, 180, 270):
            rot = 90
        cfg["device"] = {
            "rotation": rot,
            "brightness": _clamp_int(dev.get("brightness", 100), 0, 100, 100),
            "fps": _clamp_int(dev.get("fps", 20), 1, 30, 20),
            "jpeg_quality": _clamp_int(dev.get("jpeg_quality", 82), 50, 95, 82),
        }

    if isinstance(raw.get("background"), dict):
        bg = raw["background"]
        mode = bg.get("mode", "gradient")
        if mode not in ("media", "color", "gradient"):
            mode = "gradient"
        fit = bg.get("fit", "cover")
        if fit not in ("cover", "contain"):
            fit = "cover"
        raw_items = bg.get("playlist_items")
        playlist_items: list[str] = []
        seen_paths: set[str] = set()
        if isinstance(raw_items, list):
            for entry in raw_items:
                if not isinstance(entry, str):
                    continue
                s = entry.strip()
                if not s:
                    continue
                key = os.path.normcase(os.path.normpath(s))
                if key in seen_paths:
                    continue
                seen_paths.add(key)
                playlist_items.append(s)
                if len(playlist_items) >= 200:
                    break
        cfg["background"] = {
            "mode": mode,
            "path": str(bg.get("path", "") or ""),
            "fit": fit,
            "dim": _clamp_int(bg.get("dim", 20), 0, 80, 20),
            "vignette_top": _clamp_int(bg.get("vignette_top", 0), 0, 80, 0),
            "vignette_bottom": _clamp_int(bg.get("vignette_bottom", 0), 0, 80, 0),
            "color1": _valid_hex(bg.get("color1"), "#0b1020"),
            "color2": _valid_hex(bg.get("color2"), "#1d2b53"),
            "gradient_angle": _clamp_int(bg.get("gradient_angle", 135), 0, 360, 135),
            "playlist_enabled": bool(bg.get("playlist_enabled", False)),
            "playlist_items": playlist_items,
            "playlist_shuffle": bool(bg.get("playlist_shuffle", True)),
            "playlist_interval_s": _clamp_int(bg.get("playlist_interval_s", 30), 5, 3600, 30),
            "playlist_finish_loop": bool(bg.get("playlist_finish_loop", True)),
        }

    if isinstance(raw.get("widgets"), list) and len(raw["widgets"]) > 0:
        widgets: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        for idx, item in enumerate(raw["widgets"]):
            if not isinstance(item, dict):
                continue
            wid = str(item.get("id") or f"w_{idx}").strip()
            if wid in seen_ids:
                wid = f"{wid}_{idx}"
            seen_ids.add(wid)

            fill_mode = item.get("fill_mode", "solid")
            if fill_mode not in ("solid", "gradient"):
                fill_mode = "solid"

            wtype = str(item.get("type") or "text")
            if wtype not in ALLOWED_WIDGET_TYPES:
                wtype = "text"

            metric = str(item.get("metric") or "cpu_temp")
            if metric not in ALLOWED_METRICS:
                metric = "cpu_temp"

            min_val = _clamp_int(item.get("min_val", 0), 0, 500, 0)
            max_val = _clamp_int(item.get("max_val", 100), min_val + 1, 1000, max(100, min_val + 1))

            temp_warn = _clamp_int(item.get("temp_warn", 68), 40, 95, 68)
            temp_hot = _clamp_int(item.get("temp_hot", 82), max(50, temp_warn + 1), 105, max(82, temp_warn + 1))

            w = make_widget_defaults(
                {
                    "id": wid,
                    "type": wtype,
                    "label": str(item.get("label") or wid)[:40],
                    "enabled": bool(item.get("enabled", True)),
                    "format": str(item.get("format") if item.get("format") is not None else "{val}")[:80],
                    "x": _clamp_int(item.get("x", 427), 0, 854, 427),
                    "y": _clamp_int(item.get("y", 240), 0, 480, 240),
                    "font": str(item.get("font") or "segoeuib.ttf"),
                    "font_size": _clamp_int(item.get("font_size", 40), 10, 220, 40),
                    "fill_mode": fill_mode,
                    "color": _valid_hex(item.get("color"), "#ffffff"),
                    "gradient_color1": _valid_hex(item.get("gradient_color1"), "#00f5ff"),
                    "gradient_color2": _valid_hex(item.get("gradient_color2"), "#a855f7"),
                    "gradient_angle": _clamp_int(item.get("gradient_angle", 0), 0, 360, 0),
                    "stroke_width": _clamp_int(item.get("stroke_width", 0), 0, 12, 0),
                    "stroke_color": _valid_hex(item.get("stroke_color"), "#000000"),
                    "shadow": bool(item.get("shadow", True)),
                    "shadow_color": _valid_hex(item.get("shadow_color"), "#000000"),
                    "shadow_offset": _clamp_int(item.get("shadow_offset", 3), 0, 16, 3),
                    "pill_enabled": bool(item.get("pill_enabled", False)),
                    "pill_color": _valid_hex(item.get("pill_color"), "#090d16"),
                    "pill_opacity": _clamp_int(item.get("pill_opacity", 60), 0, 100, 60),
                    "pill_radius": _clamp_int(item.get("pill_radius", 14), 0, 60, 14),
                    "pill_pad_x": _clamp_int(item.get("pill_pad_x", 16), 0, 60, 16),
                    "pill_pad_y": _clamp_int(item.get("pill_pad_y", 8), 0, 40, 8),
                    "metric": metric,
                    "width": _clamp_int(item.get("width", 180), 20, 820, 180),
                    "height": _clamp_int(item.get("height", 44), 4, 320, 44),
                    "thickness": _clamp_int(item.get("thickness", 3), 1, 24, 3),
                    "fill_alpha": _clamp_int(item.get("fill_alpha", 32), 0, 100, 32),
                    "track_color": _valid_hex(item.get("track_color"), "#ffffff"),
                    "track_opacity": _clamp_int(item.get("track_opacity", 18), 0, 100, 18),
                    "min_val": min_val,
                    "max_val": max_val,
                    "show_value": bool(item.get("show_value", True)),
                    "dynamic_temp": bool(item.get("dynamic_temp", False)),
                    "temp_warn": temp_warn,
                    "temp_hot": temp_hot,
                    "color_cool": _valid_hex(item.get("color_cool"), "#4ade80"),
                    "color_warn": _valid_hex(item.get("color_warn"), "#fb923c"),
                    "color_hot": _valid_hex(item.get("color_hot"), "#ef4444"),
                }
            )
            widgets.append(w)
        if widgets:
            cfg["widgets"] = widgets

    return cfg


class ConfigStore:
    def __init__(self, path: Path = CONFIG_PATH) -> None:
        self.path = path
        self._lock = threading.RLock()
        self._config = self._load()

    def _load(self) -> dict[str, Any]:
        if self.path.exists():
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                return normalize_config(raw)
            except Exception:
                pass
        cfg = default_config()
        self._save_atomic(cfg)
        return cfg

    def _save_atomic(self, cfg: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)

    def get(self) -> dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self._config)

    def update(self, new_raw: dict[str, Any], persist: bool = True) -> dict[str, Any]:
        with self._lock:
            cfg = normalize_config(new_raw)
            self._config = cfg
            if persist:
                self._save_atomic(cfg)
            return copy.deepcopy(cfg)
