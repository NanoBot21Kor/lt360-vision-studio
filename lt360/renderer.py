"""854x480 frame compositor with per-widget fonts, gradients, dynamic temp color, sparklines, bars, and gauges."""

from __future__ import annotations

from datetime import datetime
import math
from typing import Any

import numpy as np
from PIL import Image, ImageDraw

from .fonts_util import get_font
from .media_bg import MediaBackground, SCREEN_HEIGHT, SCREEN_WIDTH, hex_to_rgb, make_linear_gradient
from .sensors import SensorSnapshot


def _lerp_rgb(c1: tuple[int, int, int], c2: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    t = max(0.0, min(1.0, t))
    return (
        int(round(c1[0] + (c2[0] - c1[0]) * t)),
        int(round(c1[1] + (c2[1] - c1[1]) * t)),
        int(round(c1[2] + (c2[2] - c1[2]) * t)),
    )


def _rgb_to_hex(rgb: tuple[int, int, int]) -> str:
    return f"#{rgb[0]:02x}{rgb[1]:02x}{rgb[2]:02x}"


def _metric_value(metric: str, snap: SensorSnapshot) -> float | None:
    if metric == "cpu_temp":
        return snap.cpu_temp
    if metric == "cpu_load":
        return snap.cpu_load
    if metric == "gpu_temp":
        return snap.gpu_temp
    if metric == "gpu_load":
        return snap.gpu_load
    if metric == "ram":
        return snap.ram_pct
    if metric == "gpu_vram_pct":
        return snap.gpu_vram_pct
    if metric == "cpu_power":
        return snap.cpu_power_w
    if metric == "gpu_power":
        return snap.gpu_power_w
    return None


def _metric_unit(metric: str) -> str:
    if metric in ("cpu_temp", "gpu_temp"):
        return "°"
    if metric in ("cpu_power", "gpu_power"):
        return "W"
    return "%"


def _resolve_colors(w: dict[str, Any], snap: SensorSnapshot) -> tuple[str, str, bool]:
    """Return (c1_hex, c2_hex, use_gradient) applying dynamic temperature tint if enabled."""
    use_grad = w.get("fill_mode") == "gradient"
    c1 = str(w.get("gradient_color1", "#00f5ff") if use_grad else w.get("color", "#ffffff"))
    c2 = str(w.get("gradient_color2", "#a855f7"))

    if w.get("dynamic_temp", False):
        wtype = str(w.get("type", ""))
        metric = str(w.get("metric", "cpu_temp"))
        temp_val: float | None = None
        if wtype == "cpu_temp" or (wtype in ("sparkline", "bar", "gauge") and metric == "cpu_temp"):
            temp_val = snap.cpu_temp
        elif wtype == "gpu_temp" or (wtype in ("sparkline", "bar", "gauge") and metric == "gpu_temp"):
            temp_val = snap.gpu_temp
        elif snap.cpu_temp is not None or snap.gpu_temp is not None:
            # Fallback to hotter of CPU/GPU if attached to another metric
            vals = [v for v in (snap.cpu_temp, snap.gpu_temp) if v is not None]
            temp_val = max(vals) if vals else None

        if temp_val is not None:
            warn_t = float(w.get("temp_warn", 68))
            hot_t = max(warn_t + 1.0, float(w.get("temp_hot", 82)))
            cool_t = max(25.0, warn_t - 18.0)
            cc = hex_to_rgb(str(w.get("color_cool", "#4ade80")), (74, 222, 128))
            cw = hex_to_rgb(str(w.get("color_warn", "#fb923c")), (251, 146, 60))
            ch = hex_to_rgb(str(w.get("color_hot", "#ef4444")), (239, 68, 68))

            if temp_val <= warn_t:
                t = (temp_val - cool_t) / max(1.0, warn_t - cool_t)
                col1 = _lerp_rgb(cc, cw, t)
                col2 = _lerp_rgb(cc, cw, min(1.0, t + 0.18))
            else:
                t = (temp_val - warn_t) / max(1.0, hot_t - warn_t)
                col1 = _lerp_rgb(cw, ch, t)
                col2 = _lerp_rgb(cw, ch, min(1.0, t + 0.2))
            return _rgb_to_hex(col1), _rgb_to_hex(col2), use_grad

    return c1, c2, use_grad


def _format_widget_text(widget: dict[str, Any], snap: SensorSnapshot, now: datetime) -> str:
    wtype = widget.get("type", "text")
    fmt = str(widget.get("format") or "")

    if wtype in ("clock", "date"):
        pattern = fmt or ("%H:%M:%S" if wtype == "clock" else "%d.%m.%Y")
        try:
            return now.strftime(pattern)
        except Exception:
            return now.strftime("%H:%M:%S")

    if wtype == "text":
        return fmt if fmt else str(widget.get("label") or "")

    val_str = "--"
    if wtype == "cpu_temp" and snap.cpu_temp is not None:
        val_str = f"{round(snap.cpu_temp)}"
    elif wtype == "cpu_load":
        val_str = f"{round(snap.cpu_load)}"
    elif wtype == "cpu_clock" and snap.cpu_clock_ghz is not None:
        val_str = f"{snap.cpu_clock_ghz:.2f}"
    elif wtype == "cpu_power" and snap.cpu_power_w is not None and snap.cpu_power_w > 0:
        val_str = f"{round(snap.cpu_power_w)}"
    elif wtype == "gpu_temp" and snap.gpu_temp is not None:
        val_str = f"{round(snap.gpu_temp)}"
    elif wtype == "gpu_load" and snap.gpu_load is not None:
        val_str = f"{round(snap.gpu_load)}"
    elif wtype == "gpu_vram" and snap.gpu_mem_used_gb is not None and snap.gpu_mem_total_gb is not None:
        val_str = f"{snap.gpu_mem_used_gb:.1f}/{round(snap.gpu_mem_total_gb)}"
    elif wtype == "gpu_vram_pct" and snap.gpu_vram_pct is not None:
        val_str = f"{round(snap.gpu_vram_pct)}"
    elif wtype == "gpu_power" and snap.gpu_power_w is not None:
        val_str = f"{round(snap.gpu_power_w)}"
    elif wtype == "gpu_clock" and snap.gpu_clock_mhz is not None:
        val_str = f"{round(snap.gpu_clock_mhz)}"
    elif wtype == "ram":
        val_str = f"{round(snap.ram_pct)}"

    if "{val}" in fmt:
        try:
            return fmt.format(val=val_str)
        except Exception:
            return fmt.replace("{val}", val_str)
    return fmt or val_str


def _render_gradient_rgba(
    w: int,
    h: int,
    c1_hex: str,
    c2_hex: str,
    angle_deg: float,
    use_grad: bool,
) -> Image.Image:
    if use_grad:
        arr = make_linear_gradient(
            w,
            h,
            hex_to_rgb(c1_hex, (0, 245, 255)),
            hex_to_rgb(c2_hex, (168, 85, 247)),
            float(angle_deg),
        )
    else:
        rgb = hex_to_rgb(c1_hex, (255, 255, 255))
        arr = np.full((h, w, 3), rgb, dtype=np.uint8)
    return Image.fromarray(arr, mode="RGB").convert("RGBA")


def _draw_pill(
    odraw: ImageDraw.ImageDraw,
    w: dict[str, Any],
    x1: int,
    y1: int,
    x2: int,
    y2: int,
) -> list[int]:
    if not w.get("pill_enabled", False):
        return [int(x1 - 4), int(y1 - 4), int(x2 + 4), int(y2 + 4)]
    px = max(0, int(w.get("pill_pad_x", 16)))
    py = max(0, int(w.get("pill_pad_y", 8)))
    rad = max(0, int(w.get("pill_radius", 14)))
    pr, pg, pb = hex_to_rgb(str(w.get("pill_color", "#090d16")), (9, 13, 22))
    alpha = int(round(max(0, min(100, int(w.get("pill_opacity", 60)))) * 2.55))
    rx1, ry1, rx2, ry2 = x1 - px, y1 - py, x2 + px, y2 + py
    odraw.rounded_rectangle([rx1, ry1, rx2, ry2], radius=rad, fill=(pr, pg, pb, alpha))
    edge_alpha = min(90, alpha // 2 + 18)
    odraw.rounded_rectangle([rx1, ry1, rx2, ry2], radius=rad, outline=(255, 255, 255, edge_alpha), width=1)
    return [int(rx1), int(ry1), int(rx2), int(ry2)]


def _render_sparkline(
    overlay: Image.Image,
    odraw: ImageDraw.ImageDraw,
    w: dict[str, Any],
    snap: SensorSnapshot,
    history: dict[str, list[float]],
) -> list[int]:
    cx = int(w.get("x", SCREEN_WIDTH // 2))
    cy = int(w.get("y", SCREEN_HEIGHT // 2))
    gw = max(40, int(w.get("width", 180)))
    gh = max(20, int(w.get("height", 44)))
    thick = max(1, min(10, int(w.get("thickness", 3))))
    fill_alpha_pct = max(0, min(100, int(w.get("fill_alpha", 32))))
    metric = str(w.get("metric", "cpu_temp"))
    c1, c2, use_grad = _resolve_colors(w, snap)
    angle = float(w.get("gradient_angle", 0))

    x1 = cx - gw // 2
    y1 = cy - gh // 2
    x2 = x1 + gw
    y2 = y1 + gh
    box = _draw_pill(odraw, w, x1, y1, x2, y2)

    pts_raw = list(history.get(metric, []))
    cur_val = _metric_value(metric, snap)
    if cur_val is not None and not pts_raw:
        pts_raw = [cur_val, cur_val]
    elif cur_val is not None and len(pts_raw) == 1:
        pts_raw = [pts_raw[0], cur_val]
    if len(pts_raw) < 2:
        pts_raw = [50.0, 50.0]

    min_v = float(w.get("min_val", 0))
    max_v = float(w.get("max_val", 100))
    # Auto-fit tightly for temperature metrics so gentle curves stay expressive
    if metric in ("cpu_temp", "gpu_temp") and max_v <= 100 and min_v <= 0:
        lo = min(pts_raw) - 5.0
        hi = max(pts_raw) + 5.0
        if hi - lo < 18.0:
            mid = (hi + lo) / 2.0
            lo, hi = mid - 9.0, mid + 9.0
        min_v, max_v = max(0.0, lo), min(115.0, hi)
    span = max(1e-3, max_v - min_v)

    # 2x supersampled canvas for ultra-crisp curves
    ss = 2
    pad = (thick + 4) * ss
    sw = gw * ss + pad * 2
    sh = gh * ss + pad * 2
    inner_w = gw * ss
    inner_h = gh * ss

    n = len(pts_raw)
    coords: list[tuple[float, float]] = []
    for idx, val in enumerate(pts_raw):
        px = pad + (idx / (n - 1)) * inner_w
        norm = max(0.0, min(1.0, (val - min_v) / span))
        py = pad + (1.0 - norm) * inner_h
        coords.append((px, py))

    # Optional subtle baseline track
    track_op = max(0, min(100, int(w.get("track_opacity", 18))))
    if track_op > 0:
        tr, tg, tb = hex_to_rgb(str(w.get("track_color", "#ffffff")), (255, 255, 255))
        t_alpha = int(round(track_op * 2.55))
        odraw.line([(x1, y2), (x2, y2)], fill=(tr, tg, tb, t_alpha), width=1)

    grad_ss = _render_gradient_rgba(sw, sh, c1, c2, angle, use_grad)

    # Area fill under curve with vertical fade
    if fill_alpha_pct > 0:
        amask = Image.new("L", (sw, sh), 0)
        adraw = ImageDraw.Draw(amask)
        poly = coords + [(coords[-1][0], pad + inner_h), (coords[0][0], pad + inner_h)]
        adraw.polygon(poly, fill=255)
        m_arr = np.asarray(amask, dtype=np.float32) / 255.0
        vfade = np.linspace(fill_alpha_pct / 100.0, 0.0, sh, dtype=np.float32)[:, None]
        area_alpha = np.clip(m_arr * vfade * 255.0, 0, 255).astype(np.uint8)
        area_img = grad_ss.copy()
        area_img.putalpha(Image.fromarray(area_alpha, mode="L"))
        area_small = area_img.resize((gw + (thick + 4) * 2, gh + (thick + 4) * 2), Image.Resampling.LANCZOS)
        overlay.alpha_composite(area_small, (x1 - (thick + 4), y1 - (thick + 4)))

    # Main stroke line
    lmask = Image.new("L", (sw, sh), 0)
    ldraw = ImageDraw.Draw(lmask)
    if w.get("shadow", True):
        soff = max(1, int(w.get("shadow_offset", 2))) * ss
        smask = Image.new("L", (sw, sh), 0)
        sdraw = ImageDraw.Draw(smask)
        sdraw.line([(p[0], p[1] + soff) for p in coords], fill=150, width=thick * ss, joint="curve")
        sr, sg, sb = hex_to_rgb(str(w.get("shadow_color", "#000000")), (0, 0, 0))
        shadow_img = Image.new("RGBA", (sw, sh), (sr, sg, sb, 255))
        shadow_img.putalpha(smask)
        shadow_small = shadow_img.resize((gw + (thick + 4) * 2, gh + (thick + 4) * 2), Image.Resampling.LANCZOS)
        overlay.alpha_composite(shadow_small, (x1 - (thick + 4), y1 - (thick + 4)))

    ldraw.line(coords, fill=255, width=thick * ss, joint="curve")
    # Crisp glowing dot on latest point
    lx, ly = coords[-1]
    dot_r = (thick + 1.5) * ss
    ldraw.ellipse([lx - dot_r, ly - dot_r, lx + dot_r, ly + dot_r], fill=255)

    line_img = grad_ss.copy()
    line_img.putalpha(lmask)
    line_small = line_img.resize((gw + (thick + 4) * 2, gh + (thick + 4) * 2), Image.Resampling.LANCZOS)
    overlay.alpha_composite(line_small, (x1 - (thick + 4), y1 - (thick + 4)))
    return box


def _render_bar(
    overlay: Image.Image,
    odraw: ImageDraw.ImageDraw,
    w: dict[str, Any],
    snap: SensorSnapshot,
) -> list[int]:
    cx = int(w.get("x", SCREEN_WIDTH // 2))
    cy = int(w.get("y", SCREEN_HEIGHT // 2))
    bw = max(30, int(w.get("width", 180)))
    bh = max(4, min(60, int(w.get("height", 8))))
    metric = str(w.get("metric", "cpu_load"))
    c1, c2, use_grad = _resolve_colors(w, snap)
    angle = float(w.get("gradient_angle", 0))

    x1 = cx - bw // 2
    y1 = cy - bh // 2
    x2 = x1 + bw
    y2 = y1 + bh
    box = _draw_pill(odraw, w, x1, y1, x2, y2)

    val = _metric_value(metric, snap)
    min_v = float(w.get("min_val", 0))
    max_v = max(min_v + 1.0, float(w.get("max_val", 100)))
    frac = 0.0 if val is None else max(0.0, min(1.0, (val - min_v) / (max_v - min_v)))

    ss = 2
    sw, sh = bw * ss, bh * ss
    rad = sh // 2

    # Drop shadow
    if w.get("shadow", True):
        soff = max(1, int(w.get("shadow_offset", 2)))
        sr, sg, sb = hex_to_rgb(str(w.get("shadow_color", "#000000")), (0, 0, 0))
        odraw.rounded_rectangle([x1, y1 + soff, x2, y2 + soff], radius=bh // 2, fill=(sr, sg, sb, 130))

    # Track
    track_op = max(0, min(100, int(w.get("track_opacity", 20))))
    tr, tg, tb = hex_to_rgb(str(w.get("track_color", "#ffffff")), (255, 255, 255))
    t_alpha = int(round(track_op * 2.55))
    if t_alpha > 0:
        tmask = Image.new("L", (sw, sh), 0)
        ImageDraw.Draw(tmask).rounded_rectangle([0, 0, sw - 1, sh - 1], radius=rad, fill=t_alpha)
        timg = Image.new("RGBA", (sw, sh), (tr, tg, tb, 255))
        timg.putalpha(tmask)
        overlay.alpha_composite(timg.resize((bw, bh), Image.Resampling.LANCZOS), (x1, y1))

    # Active fill
    fill_w = int(round(sw * frac))
    if fill_w >= 2:
        fmask = Image.new("L", (sw, sh), 0)
        fx2 = max(rad, fill_w - 1) if fill_w >= sh else fill_w - 1
        ImageDraw.Draw(fmask).rounded_rectangle([0, 0, min(sw - 1, fx2), sh - 1], radius=min(rad, fx2 // 2), fill=255)
        fimg = _render_gradient_rgba(sw, sh, c1, c2, angle, use_grad)
        fimg.putalpha(fmask)
        overlay.alpha_composite(fimg.resize((bw, bh), Image.Resampling.LANCZOS), (x1, y1))
    return box


def _render_gauge(
    overlay: Image.Image,
    odraw: ImageDraw.ImageDraw,
    w: dict[str, Any],
    snap: SensorSnapshot,
) -> list[int]:
    cx = int(w.get("x", SCREEN_WIDTH // 2))
    cy = int(w.get("y", SCREEN_HEIGHT // 2))
    diam = max(44, min(320, int(w.get("width", 112))))
    thick = max(3, min(28, int(w.get("thickness", 8))))
    metric = str(w.get("metric", "cpu_load"))
    c1, c2, use_grad = _resolve_colors(w, snap)
    angle = float(w.get("gradient_angle", 45))

    x1 = cx - diam // 2
    y1 = cy - diam // 2
    x2 = x1 + diam
    y2 = y1 + diam
    box = _draw_pill(odraw, w, x1, y1, x2, y2)

    val = _metric_value(metric, snap)
    min_v = float(w.get("min_val", 0))
    max_v = max(min_v + 1.0, float(w.get("max_val", 100)))
    frac = 0.0 if val is None else max(0.0, min(1.0, (val - min_v) / (max_v - min_v)))

    # 2x supersampled 270-deg arc (135 deg -> 405 deg)
    ss = 2
    sd = diam * ss
    st = thick * ss
    margin = st // 2 + 2
    arc_box = [margin, margin, sd - margin, sd - margin]
    start_deg = 135.0
    total_sweep = 270.0
    radius = (sd - 2 * margin) / 2.0
    mid_c = sd / 2.0

    def _cap(deg: float, draw_obj: ImageDraw.ImageDraw, fill_v: int) -> None:
        rad = math.radians(deg)
        px = mid_c + radius * math.cos(rad)
        py = mid_c + radius * math.sin(rad)
        cr = st / 2.0 - 0.5
        draw_obj.ellipse([px - cr, py - cr, px + cr, py + cr], fill=fill_v)

    # Track arc
    track_op = max(0, min(100, int(w.get("track_opacity", 20))))
    if track_op > 0:
        tr, tg, tb = hex_to_rgb(str(w.get("track_color", "#ffffff")), (255, 255, 255))
        t_alpha = int(round(track_op * 2.55))
        tmask = Image.new("L", (sd, sd), 0)
        tdraw = ImageDraw.Draw(tmask)
        tdraw.arc(arc_box, start=start_deg, end=start_deg + total_sweep, fill=t_alpha, width=st)
        _cap(start_deg, tdraw, t_alpha)
        _cap(start_deg + total_sweep, tdraw, t_alpha)
        timg = Image.new("RGBA", (sd, sd), (tr, tg, tb, 255))
        timg.putalpha(tmask)
        overlay.alpha_composite(timg.resize((diam, diam), Image.Resampling.LANCZOS), (x1, y1))

    # Active sweep arc
    if frac > 0.005:
        end_deg = start_deg + total_sweep * frac
        amask = Image.new("L", (sd, sd), 0)
        adraw = ImageDraw.Draw(amask)
        adraw.arc(arc_box, start=start_deg, end=end_deg, fill=255, width=st)
        _cap(start_deg, adraw, 255)
        _cap(end_deg, adraw, 255)
        aimg = _render_gradient_rgba(sd, sd, c1, c2, angle, use_grad)
        aimg.putalpha(amask)
        overlay.alpha_composite(aimg.resize((diam, diam), Image.Resampling.LANCZOS), (x1, y1))

    # Optional centered value text
    if w.get("show_value", True):
        unit = _metric_unit(metric)
        txt = "--" if val is None else f"{round(val)}{unit}"
        fsize = max(10, int(w.get("font_size", max(14, diam // 4))))
        font = get_font(w.get("font"), fsize)
        tb = odraw.textbbox((0, 0), txt, font=font)
        tw, th = max(1, tb[2] - tb[0]), max(1, tb[3] - tb[1])
        tx = cx - tw // 2 - tb[0]
        ty = cy - th // 2 - tb[1]
        if w.get("shadow", True):
            soff = max(1, int(w.get("shadow_offset", 2)))
            sr, sg, sb = hex_to_rgb(str(w.get("shadow_color", "#000000")), (0, 0, 0))
            odraw.text((tx + soff, ty + soff), txt, font=font, fill=(sr, sg, sb, 160))
        fill_rgb = hex_to_rgb(c1, (255, 255, 255))
        odraw.text((tx, ty), txt, font=font, fill=(fill_rgb[0], fill_rgb[1], fill_rgb[2], 255))
    return box


class FrameRenderer:
    def __init__(self, bg: MediaBackground) -> None:
        self.bg = bg

    def render(
        self,
        cfg: dict[str, Any],
        snap: SensorSnapshot,
        history: dict[str, list[float]] | None = None,
        now_dt: datetime | None = None,
        now_perf: float | None = None,
    ) -> tuple[Image.Image, dict[str, list[int]]]:
        dt = now_dt or datetime.now()
        hist = history or {}
        self.bg.configure(cfg.get("background", {}))
        base = self.bg.get_frame(now_perf).convert("RGBA")
        overlay = Image.new("RGBA", (SCREEN_WIDTH, SCREEN_HEIGHT), (0, 0, 0, 0))
        odraw = ImageDraw.Draw(overlay)

        boxes: dict[str, list[int]] = {}
        widgets = cfg.get("widgets", [])

        for w in widgets:
            if not w.get("enabled", True):
                continue
            wid = str(w.get("id", ""))
            wtype = str(w.get("type", "text"))

            if wtype == "sparkline":
                boxes[wid] = _render_sparkline(overlay, odraw, w, snap, hist)
                continue
            if wtype == "bar":
                boxes[wid] = _render_bar(overlay, odraw, w, snap)
                continue
            if wtype == "gauge":
                boxes[wid] = _render_gauge(overlay, odraw, w, snap)
                continue

            text = _format_widget_text(w, snap, dt)
            if not text:
                continue

            font = get_font(w.get("font"), int(w.get("font_size", 40)))
            stroke_w = max(0, int(w.get("stroke_width", 0)))
            cx = int(w.get("x", SCREEN_WIDTH // 2))
            cy = int(w.get("y", SCREEN_HEIGHT // 2))

            bbox = odraw.textbbox((0, 0), text, font=font, stroke_width=stroke_w)
            tw = max(1, bbox[2] - bbox[0])
            th = max(1, bbox[3] - bbox[1])
            tx = cx - tw // 2 - bbox[0]
            ty = cy - th // 2 - bbox[1]

            vis_x1 = cx - tw // 2
            vis_y1 = cy - th // 2
            vis_x2 = vis_x1 + tw
            vis_y2 = vis_y1 + th

            boxes[wid] = _draw_pill(odraw, w, vis_x1, vis_y1, vis_x2, vis_y2)

            if w.get("shadow", True):
                soff = max(1, int(w.get("shadow_offset", 3)))
                sr, sg, sb = hex_to_rgb(str(w.get("shadow_color", "#000000")), (0, 0, 0))
                odraw.text(
                    (tx + soff, ty + soff),
                    text,
                    font=font,
                    fill=(sr, sg, sb, 170),
                    stroke_width=stroke_w,
                    stroke_fill=(sr, sg, sb, 120),
                )

            if stroke_w > 0:
                kr, kg, kb = hex_to_rgb(str(w.get("stroke_color", "#000000")), (0, 0, 0))
                odraw.text(
                    (tx, ty),
                    text,
                    font=font,
                    fill=(kr, kg, kb, 255),
                    stroke_width=stroke_w,
                    stroke_fill=(kr, kg, kb, 255),
                )

            c1, c2, use_grad = _resolve_colors(w, snap)
            if use_grad:
                pad = stroke_w + 4
                bw = tw + pad * 2
                bh = th + pad * 2
                ox = pad - bbox[0]
                oy = pad - bbox[1]
                mask = Image.new("L", (bw, bh), 0)
                ImageDraw.Draw(mask).text((ox, oy), text, font=font, fill=255)
                grad_rgba = _render_gradient_rgba(bw, bh, c1, c2, float(w.get("gradient_angle", 0)), True)
                grad_rgba.putalpha(mask)
                overlay.alpha_composite(grad_rgba, (vis_x1 - pad, vis_y1 - pad))
            else:
                fr, fg, fb = hex_to_rgb(c1, (255, 255, 255))
                odraw.text((tx, ty), text, font=font, fill=(fr, fg, fb, 255))

        out = Image.alpha_composite(base, overlay).convert("RGB")
        return out, boxes
