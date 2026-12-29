"""System and custom font discovery with LRU caching for PIL rendering."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
import threading
from typing import Any

from PIL import ImageFont

PROJECT_DIR = Path(__file__).resolve().parent.parent
CUSTOM_FONTS_DIR = PROJECT_DIR / "fonts"
WINDOWS_FONTS_DIR = Path(r"C:\Windows\Fonts")

CUSTOM_FONTS_DIR.mkdir(parents=True, exist_ok=True)

_PRIORITY_FAMILIES = [
    "segoe ui",
    "consolas",
    "bahnschrift",
    "impact",
    "arial",
    "verdana",
    "trebuchet ms",
    "calibri",
    "tahoma",
    "franklin gothic",
]

_cache_lock = threading.Lock()
_font_index: list[dict[str, str]] | None = None
_font_map: dict[str, str] | None = None


def _read_font_name(path: Path) -> str:
    try:
        font = ImageFont.truetype(str(path), 16)
        family, style = font.getname()
        if family:
            if style and style.lower() not in ("regular", "normal"):
                return f"{family} {style}"
            return family
    except Exception:
        pass
    return path.stem


def _priority_key(item: dict[str, str]) -> tuple[int, int, str]:
    is_custom = 0 if item.get("source") == "custom" else 1
    low = item["name"].lower()
    fam_rank = len(_PRIORITY_FAMILIES)
    for idx, fam in enumerate(_PRIORITY_FAMILIES):
        if low.startswith(fam):
            fam_rank = idx
            break
    return (is_custom, fam_rank, low)


def scan_fonts(force: bool = False) -> list[dict[str, str]]:
    global _font_index, _font_map
    with _cache_lock:
        if _font_index is not None and not force:
            return list(_font_index)

        items: list[dict[str, str]] = []
        seen_names: set[str] = set()
        seen_paths: set[str] = set()

        roots: list[tuple[str, Path]] = [("custom", CUSTOM_FONTS_DIR)]
        if WINDOWS_FONTS_DIR.exists():
            roots.append(("system", WINDOWS_FONTS_DIR))

        for source, root in roots:
            if not root.exists():
                continue
            for p in sorted(root.iterdir()):
                if not p.is_file() or p.suffix.lower() not in (".ttf", ".otf"):
                    continue
                low_path = str(p).lower()
                if low_path in seen_paths:
                    continue
                # Quick skip for symbol/wingdings fonts that cannot render digits/text
                stem_low = p.stem.lower()
                if any(bad in stem_low for bad in ("wingd", "webd", "symbol", "marlett", "holomdl", "segmdl")):
                    continue

                display_name = _read_font_name(p)
                if source == "custom":
                    display_name = f"★ {display_name}"
                # Deduplicate identical display names keeping first found
                key = display_name.lower()
                if key in seen_names:
                    continue
                seen_names.add(key)
                seen_paths.add(low_path)
                items.append(
                    {
                        "id": p.name,
                        "name": display_name,
                        "path": str(p),
                        "source": source,
                    }
                )

        items.sort(key=_priority_key)
        _font_index = items
        _font_map = {item["id"].lower(): item["path"] for item in items}
        # Also allow lookup by full stem
        for item in items:
            stem = Path(item["path"]).stem.lower()
            _font_map.setdefault(stem, item["path"])
        return list(_font_index)


def list_fonts() -> list[dict[str, str]]:
    """Return UI-friendly font metadata list without absolute paths."""
    return [{"id": f["id"], "name": f["name"], "source": f["source"]} for f in scan_fonts()]


def resolve_font_path(font_id: str | None) -> str | None:
    if not _font_map:
        scan_fonts()
    assert _font_map is not None

    if font_id:
        # Check direct path (e.g. if user put full path in config)
        cand = Path(font_id)
        if cand.is_file():
            return str(cand)
        low = font_id.lower()
        if low in _font_map:
            return _font_map[low]
        stem = Path(font_id).stem.lower()
        if stem in _font_map:
            return _font_map[stem]

    # Preferred fallbacks
    for fb in ("segoeuib.ttf", "segoeui.ttf", "consolab.ttf", "arialbd.ttf", "arial.ttf"):
        if fb in _font_map:
            return _font_map[fb]

    if _font_index:
        return _font_index[0]["path"]
    return None


@lru_cache(maxsize=128)
def _load_truetype(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size)


def get_font(font_id: str | None, size: int) -> ImageFont.ImageFont:
    px = max(8, min(300, int(size)))
    path = resolve_font_path(font_id)
    if path:
        try:
            return _load_truetype(path, px)
        except Exception:
            pass
    return ImageFont.load_default()
