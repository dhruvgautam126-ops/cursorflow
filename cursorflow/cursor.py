"""CursorFlow original cursor family.

Monochrome black, white, and signal-red precision pointers with a glossy
liquid-bubble blue loading animation:

- ``pointer`` / ``move``   Small Apple-style rounded black pointer (smooth corners + hairline rim)
- ``loading`` / ``think``  Organic morphing blue liquid bubble with animated blue pointer core
- ``click`` / ``double``   Snappy pointer + signal-red concentric ripple
- ``right_click``          Pointer + minimal monochrome menu badge
- ``drag``                 Grip pointer framed by crisp white/red corner lock brackets
- ``scroll_up`` / ``down`` Sleek obsidian wheel capsule with gliding direction chevrons
- ``type``                 Crisp I-beam with blinking signal-red caret
- ``hotkey``               Pointer + black/white keycap badge
- ``done``                 Pointer + monochrome white checkmark ring
- ``confirm`` / ``error``  Signal-red warning ring (payment/delete confirmation or error)

Runs on a topmost, click-through Windows layered window with asynchronous
60 FPS ease-in-out Bezier gliding so it never blocks input or steals focus.
"""

from __future__ import annotations

import ctypes
import math
import sys
import threading
import time
from ctypes import wintypes

from PIL import Image, ImageDraw, ImageFont

WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
WS_POPUP = 0x80000000
SW_HIDE = 0
SW_SHOWNOACTIVATE = 4
HWND_TOPMOST = wintypes.HWND(-1)
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
WM_DESTROY = 0x0002
WM_NCHITTEST = 0x0084
HTTRANSPARENT = -1
ULW_ALPHA = 0x00000002
AC_SRC_OVER = 0x00
AC_SRC_ALPHA = 0x01
BI_RGB = 0
DIB_RGB_COLORS = 0

# Monochrome Red / White / Black palette
BLACK = (9, 9, 11)          # #09090B Obsidian
SURFACE = (20, 20, 23)      # #141417
BORDER = (48, 48, 56)       # #303038
WHITE = (250, 250, 250)     # #FAFAFA
SILVER = (196, 196, 204)    # #C4C4CC
RED = (239, 68, 68)         # #EF4444 Signal Red
RED_DARK = (153, 27, 27)    # #991B1B
# Liquid-bubble loading accent (explicitly requested blue orb)
BUBBLE_BLUE = (37, 99, 235)     # #2563EB
BUBBLE_LIGHT = (96, 165, 250)   # #60A5FA
BUBBLE_PALE = (191, 219, 254)   # #BFDBFE

CANVAS_W = 248
CANVAS_H = 136
TIP_X = 56
TIP_Y = 52
PULSE_DURATION_S = 0.44
GLIDE_MIN_S = 0.08
GLIDE_MAX_S = 0.24
TRAIL_MAX = 6

_SPRITE_CACHE: dict[tuple, bytes] = {}
_SPRITE_CACHE_MAX = 128

STYLES = ("apple-black", "stealth-white", "crimson-edge")
ACTIONS = (
    "pointer",
    "move",
    "loading",
    "click",
    "double",
    "right_click",
    "drag",
    "scroll_up",
    "scroll_down",
    "type",
    "hotkey",
    "done",
    "confirm",
    "error",
)

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class _WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
        ("hIconSm", wintypes.HICON),
    ]


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", _BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


class _BLENDFUNCTION(ctypes.Structure):
    _fields_ = [
        ("BlendOp", wintypes.BYTE),
        ("BlendFlags", wintypes.BYTE),
        ("SourceConstantAlpha", wintypes.BYTE),
        ("AlphaFormat", wintypes.BYTE),
    ]


class _SIZE(ctypes.Structure):
    _fields_ = [("cx", wintypes.LONG), ("cy", wintypes.LONG)]


_FONT_CACHE: dict[int, ImageFont.FreeTypeFont | ImageFont.ImageFont] = {}


def _get_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    cached = _FONT_CACHE.get(size)
    if cached is not None:
        return cached
    for path in (
        r"C:\Windows\Fonts\seguisb.ttf",
        r"C:\Windows\Fonts\segoeui.ttf",
        r"C:\Windows\Fonts\arialbd.ttf",
    ):
        try:
            f = ImageFont.truetype(path, size=size)
            _FONT_CACHE[size] = f
            return f
        except OSError:
            continue
    f = ImageFont.load_default()
    _FONT_CACHE[size] = f
    return f


def _to_premul_bgra(img: Image.Image) -> bytes:
    pre = img.convert("RGBa")
    r, g, b, a = pre.split()
    return Image.merge("RGBA", (b, g, r, a)).tobytes()


def _ease_in_out_cubic(u: float) -> float:
    """Snappy ease-out quint pacing for ultra-responsive cursor gliding."""
    u = max(0.0, min(1.0, u))
    return 1.0 - (1.0 - u) ** 4


def bezier_control(sx: float, sy: float, tx: float, ty: float) -> tuple[float, float]:
    dx, dy = tx - sx, ty - sy
    d = max(0.001, math.hypot(dx, dy))
    mx, my = (sx + tx) / 2.0, (sy + ty) / 2.0
    nx, ny = -dy / d, dx / d
    if ny > 0 or (ny == 0 and nx > 0):
        nx, ny = -nx, -ny
    lift = min(84.0, max(12.0, d * 0.16))
    return mx + nx * lift, my + ny * lift


def bezier_point(sx: float, sy: float, cx: float, cy: float, tx: float, ty: float, u: float) -> tuple[float, float]:
    e = _ease_in_out_cubic(u)
    a, b, c = (1 - e) ** 2, 2 * (1 - e) * e, e ** 2
    return a * sx + b * cx + c * tx, a * sy + b * cy + c * ty


def _rounded_pointer_polygon(tx: float, ty: float, scale: float) -> list[tuple[float, float]]:
    """Small, smooth-cornered Apple-style precision pointer anchored at (tx, ty)."""
    # Key silhouette vertices with smooth rounded corners via corner-bevel interpolation
    raw = [
        (0.0, 0.0),
        (0.0, 22.0),
        (5.4, 17.2),
        (9.2, 24.4),
        (12.6, 22.8),
        (8.8, 15.6),
        (15.8, 15.2),
    ]
    pts: list[tuple[float, float]] = []
    n = len(raw)
    for i in range(n):
        p_prev = raw[(i - 1) % n]
        p_curr = raw[i]
        p_next = raw[(i + 1) % n]
        # Quadratic corner rounding (tighter at hotspot tip so clicks stay razor-sharp)
        t = 0.08 if i == 0 else 0.24
        ax = p_curr[0] + (p_prev[0] - p_curr[0]) * t
        ay = p_curr[1] + (p_prev[1] - p_curr[1]) * t
        bx = p_curr[0] + (p_next[0] - p_curr[0]) * t
        by = p_curr[1] + (p_next[1] - p_curr[1]) * t
        for s in range(5):
            u = s / 4.0
            q0, q1, q2 = (1 - u) ** 2, 2 * (1 - u) * u, u ** 2
            px = q0 * ax + q1 * p_curr[0] + q2 * bx
            py = q0 * ay + q1 * p_curr[1] + q2 * by
            pts.append((tx + px * scale, ty + py * scale))
    return pts


def _draw_apple_pointer(
    draw: ImageDraw.ImageDraw,
    tx: float,
    ty: float,
    ss: int,
    *,
    style: str = "apple-black",
    scale: float = 1.0,
    dot_color: tuple[int, int, int] | None = None,
) -> tuple[float, float, float]:
    s = 1.15 * ss * scale
    pts = _rounded_pointer_polygon(tx, ty, s)
    shadow = [(x + 1.5 * ss, y + 2.4 * ss) for x, y in pts]
    draw.polygon(shadow, fill=(0, 0, 0, 115))

    if style == "stealth-white":
        fill, rim = (*WHITE, 252), (*BLACK, 245)
    elif style == "crimson-edge":
        fill, rim = (*BLACK, 252), (*RED, 245)
    else:  # apple-black
        fill, rim = (*BLACK, 252), (*WHITE, 245)

    draw.polygon(pts, fill=fill, outline=rim, width=max(2, int(1.5 * ss)))

    if dot_color is not None:
        dx = tx + 6.4 * s
        dy = ty + 11.4 * s
        r = 2.0 * s
        draw.ellipse((dx - r, dy - r, dx + r, dy + r), fill=(*dot_color, 255))

    cx = tx + 8.5 * s
    cy = ty + 12.0 * s
    return cx, cy, 12.5 * s


def _draw_liquid_bubble(
    draw: ImageDraw.ImageDraw,
    tx: float,
    ty: float,
    ss: int,
    phase: float,
) -> tuple[float, float, float]:
    """Organic morphing glossy blue liquid bubble with inner animated blue pointer."""
    cx, cy = tx + 10 * ss, ty + 10 * ss
    base_r = 16.5 * ss

    # Outer translucent halo ripple
    halo_r = base_r + (6 + 5 * math.sin(phase * 2 * math.pi * 0.9)) * ss
    draw.ellipse((cx - halo_r, cy - halo_r, cx + halo_r, cy + halo_r), fill=(*BUBBLE_LIGHT, 38))

    # Organic liquid blob perimeter (harmonic wobble)
    blob: list[tuple[float, float]] = []
    steps = 48
    for i in range(steps):
        ang = (2 * math.pi * i) / steps
        wobble = (
            1.0
            + 0.10 * math.sin(3 * ang + phase * 2 * math.pi * 1.1)
            + 0.06 * math.cos(2 * ang - phase * 2 * math.pi * 1.6)
        )
        rr = base_r * wobble
        blob.append((cx + rr * math.cos(ang), cy + rr * math.sin(ang)))

    # Soft shadow
    draw.polygon([(x + 1.5 * ss, y + 2.5 * ss) for x, y in blob], fill=(0, 0, 0, 100))
    # Main glossy blue liquid bubble
    draw.polygon(blob, fill=(*BUBBLE_BLUE, 215), outline=(*BUBBLE_PALE, 235), width=max(2, int(1.6 * ss)))
    # Inner lighter liquid sheen
    inner_r = base_r * 0.72
    draw.ellipse(
        (cx - inner_r - 1.5 * ss, cy - inner_r - 2.0 * ss, cx + inner_r - 1.5 * ss, cy + inner_r - 2.0 * ss),
        fill=(*BUBBLE_LIGHT, 130),
    )
    # Specular bubble highlight droplet
    draw.ellipse(
        (cx - 8.5 * ss, cy - 10.5 * ss, cx - 2.5 * ss, cy - 5.5 * ss),
        fill=(255, 255, 255, 195),
    )
    # Animated mini blue/white pointer orbiting gently inside the liquid bubble
    ox = cx - 4.0 * ss + 2.0 * ss * math.cos(phase * 2 * math.pi * 1.4)
    oy = cy - 6.0 * ss + 2.0 * ss * math.sin(phase * 2 * math.pi * 1.4)
    mini = _rounded_pointer_polygon(ox, oy, 0.56 * ss)
    draw.polygon(mini, fill=(*WHITE, 250), outline=(*BUBBLE_BLUE, 255), width=max(1, ss))

    return cx, cy, base_r + 3 * ss


def _draw_scroll_capsule(
    draw: ImageDraw.ImageDraw,
    tx: float,
    ty: float,
    ss: int,
    direction: int,
    phase: float,
) -> tuple[float, float, float]:
    cx, cy = tx + 6 * ss, ty + 11 * ss
    w, h = 10.5 * ss, 16.5 * ss
    draw.rounded_rectangle((cx - w - 3 * ss, cy - h - 3 * ss, cx + w + 3 * ss, cy + h + 3 * ss), radius=13 * ss, fill=(*RED, 34))
    draw.rounded_rectangle((cx - w, cy - h, cx + w, cy + h), radius=10 * ss, fill=(*BLACK, 248), outline=(*WHITE, 235), width=max(2, int(1.6 * ss)))
    bob = ((phase * 2.0) % 1.0 - 0.5) * 9.5 * ss * (-direction)
    draw.rounded_rectangle((cx - 2.4 * ss, cy + bob - 4 * ss, cx + 2.4 * ss, cy + bob + 4 * ss), radius=2 * ss, fill=(*RED, 255))
    for k in range(2):
        p = (phase * 1.6 + k * 0.5) % 1.0
        alpha = int(240 * math.sin(p * math.pi))
        offset = (h + (4 + 8 * p) * ss) * (-1 if direction > 0 else 1)
        cy_c = cy + offset
        tip_dy = -4.2 * ss if direction > 0 else 4.2 * ss
        draw.line([(cx - 5 * ss, cy_c), (cx, cy_c + tip_dy), (cx + 5 * ss, cy_c)], fill=(*WHITE, alpha), width=max(2, int(2.0 * ss)))
    return cx, cy, w + 4 * ss


def _draw_ibeam(draw: ImageDraw.ImageDraw, tx: float, ty: float, ss: int, phase: float) -> tuple[float, float, float]:
    cx, cy = tx + 2 * ss, ty + 10 * ss
    h, cap = 15 * ss, 6 * ss
    draw.line((cx + ss, cy - h + ss, cx + ss, cy + h + ss), fill=(0, 0, 0, 140), width=4 * ss)
    draw.line((cx, cy - h, cx, cy + h), fill=(*WHITE, 250), width=3 * ss)
    draw.line((cx - cap, cy - h, cx + cap, cy - h), fill=(*WHITE, 250), width=2 * ss)
    draw.line((cx - cap, cy + h, cx + cap, cy + h), fill=(*WHITE, 250), width=2 * ss)
    blink = 0.25 + 0.75 * (0.5 + 0.5 * math.sin(phase * 2 * math.pi * 1.9))
    draw.line((cx, cy - h + 3 * ss, cx, cy + h - 3 * ss), fill=(*RED, int(255 * blink)), width=max(1, int(1.6 * ss)))
    return cx, cy, 11 * ss


def _draw_ripple(
    draw: ImageDraw.ImageDraw,
    tx: float,
    ty: float,
    ss: int,
    color: tuple[int, int, int],
    prog: float,
    *,
    double: bool = False,
) -> None:
    waves = (0.0, 0.28) if double else (0.0,)
    for delay in waves:
        p = (prog - delay) / (1.0 - delay)
        if not (0.0 <= p <= 1.0):
            continue
        alpha = max(0, int(235 * (1.0 - p) ** 1.2))
        rad = (5.0 + 25.0 * p) * ss
        w = max(1, int((3.0 - 1.5 * p) * ss))
        draw.ellipse((tx - rad, ty - rad, tx + rad, ty + rad), outline=(*color, alpha), width=w)


def _draw_badge(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    ss: int,
    action: str,
) -> None:
    bx, by = cx + 11 * ss, cy - 11 * ss
    r = 7.5 * ss
    if action == "right_click":
        draw.ellipse((bx - r, by - r, bx + r, by + r), fill=(*BLACK, 248), outline=(*WHITE, 235), width=max(1, int(1.3 * ss)))
        for i in range(3):
            yy = by - 2.8 * ss + i * 2.8 * ss
            draw.line((bx - 3.2 * ss, yy, bx + 3.2 * ss, yy), fill=(*WHITE, 245), width=max(1, int(1.2 * ss)))
    elif action == "hotkey":
        draw.rounded_rectangle((bx - r, by - r * 0.85, bx + r, by + r * 0.85), radius=3 * ss, fill=(*BLACK, 248), outline=(*WHITE, 235), width=max(1, int(1.3 * ss)))
        draw.ellipse((bx - 1.8 * ss, by - 1.8 * ss, bx + 1.8 * ss, by + 1.8 * ss), fill=(*RED, 255))
    elif action == "done":
        draw.ellipse((bx - r, by - r, bx + r, by + r), fill=(*WHITE, 252), outline=(*BLACK, 235), width=max(1, int(1.3 * ss)))
        draw.line([(bx - 3.4 * ss, by + 0.2 * ss), (bx - 0.8 * ss, by + 2.8 * ss), (bx + 3.8 * ss, by - 2.8 * ss)], fill=(*BLACK, 255), width=max(2, int(1.7 * ss)))
    elif action in ("error", "confirm"):
        draw.ellipse((bx - r, by - r, bx + r, by + r), fill=(*RED, 252), outline=(*WHITE, 240), width=max(1, int(1.3 * ss)))
        draw.line((bx, by - 3.8 * ss, bx, by + 1.0 * ss), fill=(*WHITE, 255), width=max(2, int(1.7 * ss)))
        draw.ellipse((bx - 1.1 * ss, by + 2.6 * ss, bx + 1.1 * ss, by + 4.8 * ss), fill=(*WHITE, 255))


def render_cursor_sprite(
    label: str = "CursorFlow",
    *,
    action: str = "pointer",
    style: str = "apple-black",
    pulse_progress: float | None = None,
    anim_phase: float = 0.0,
    trail_rel: tuple[tuple[float, float], ...] = (),
) -> bytes:
    """Render a CursorFlow sprite to premultiplied BGRA bytes (with LRU frame cache)."""
    q_pulse = round(pulse_progress * 16) / 16 if pulse_progress is not None else None
    q_phase = round((anim_phase % 1.0) * 16) / 16
    cache_key = (label, action, style, q_pulse, q_phase, len(trail_rel)) if not trail_rel else None
    if cache_key is not None:
        cached = _SPRITE_CACHE.get(cache_key)
        if cached is not None:
            return cached
    ss = 2
    img = Image.new("RGBA", (CANVAS_W * ss, CANVAS_H * ss), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    tx, ty = float(TIP_X * ss), float(TIP_Y * ss)

    pill_accent = BUBBLE_LIGHT if action == "loading" else (RED if action in ("click", "double", "error", "confirm", "type") else WHITE)

    # Monochrome velocity trail dots during glide
    if trail_rel:
        n = len(trail_rel)
        trail_col = BUBBLE_LIGHT if action == "loading" else (WHITE if style != "stealth-white" else BLACK)
        for i, (rx, ry) in enumerate(trail_rel):
            frac = (i + 1) / (n + 1)
            px, py = tx + rx * ss, ty + ry * ss
            if 4 <= px <= CANVAS_W * ss - 4 and 4 <= py <= CANVAS_H * ss - 4:
                rad = max(1.6, (1.4 + 2.8 * frac) * ss)
                draw.ellipse((px - rad, py - rad, px + rad, py + rad), fill=(*trail_col, int(30 + 135 * frac)))

    # Click / confirm ripple
    if pulse_progress is not None and 0.0 <= pulse_progress <= 1.0:
        r_col = RED if action in ("click", "double", "error", "confirm") else WHITE
        _draw_ripple(draw, tx, ty, ss, r_col, pulse_progress, double=(action == "double"))

    # Silhouette
    if action in ("loading", "think"):
        cx, cy, r = _draw_liquid_bubble(draw, tx, ty, ss, anim_phase)
    elif action == "scroll_up":
        cx, cy, r = _draw_scroll_capsule(draw, tx, ty, ss, +1, anim_phase)
    elif action == "scroll_down":
        cx, cy, r = _draw_scroll_capsule(draw, tx, ty, ss, -1, anim_phase)
    elif action == "type":
        cx, cy, r = _draw_ibeam(draw, tx, ty, ss, anim_phase)
    elif action == "drag":
        cx, cy, r = _draw_apple_pointer(draw, tx, ty, ss, style=style, scale=0.92, dot_color=RED)
        pulse = 1.0 + 0.07 * math.sin(anim_phase * 2 * math.pi * 1.5)
        b = (r + 4 * ss) * pulse
        arm = 4.8 * ss
        for pts in (
            ((cx - b, cy - b + arm), (cx - b, cy - b), (cx - b + arm, cy - b)),
            ((cx + b - arm, cy - b), (cx + b, cy - b), (cx + b, cy - b + arm)),
            ((cx - b, cy + b - arm), (cx - b, cy + b), (cx - b + arm, cy + b)),
            ((cx + b - arm, cy + b), (cx + b, cy + b), (cx + b, cy + b - arm)),
        ):
            draw.line(pts, fill=(*RED, 235), width=max(2, int(1.6 * ss)))
    else:
        scale = 1.0
        if action in ("click", "double") and pulse_progress is not None and pulse_progress < 0.22:
            scale = 0.88 + 0.12 * (pulse_progress / 0.22)
        dot = RED if action in ("click", "double", "error", "confirm") else None
        cx, cy, r = _draw_apple_pointer(draw, tx, ty, ss, style=style, scale=scale, dot_color=dot)
        if action in ("error", "confirm"):
            rp = (anim_phase * 1.4) % 1.0
            rad = r + (3 + 10 * rp) * ss
            draw.ellipse((cx - rad, cy - rad, cx + rad, cy + rad), outline=(*RED, int(215 * (1.0 - rp))), width=2 * ss)
        if action in ("right_click", "hotkey", "done", "error", "confirm"):
            _draw_badge(draw, cx, cy, ss, action)

    # Minimal obsidian/white/red label pill
    tag = (label or "CursorFlow").strip()[:16]
    font_1x = _get_font(11)
    font_ss = _get_font(11 * ss)
    bbox = draw.textbbox((0, 0), tag, font=font_ss)
    tw = bbox[2] - bbox[0]
    px1 = int(cx + r + 8 * ss)
    py1 = int(cy - 10 * ss)
    pw = max(56 * ss, tw + 26 * ss)
    px2 = min(CANVAS_W * ss - 4, px1 + pw)
    py2 = py1 + 21 * ss

    draw.rounded_rectangle((px1 + ss, py1 + 2 * ss, px2 + ss, py2 + 2 * ss), radius=10 * ss, fill=(0, 0, 0, 120))
    draw.rounded_rectangle(
        (px1, py1, px2, py2),
        radius=10 * ss,
        fill=(*BLACK, 240),
        outline=(*pill_accent, 210),
        width=max(1, int(1.2 * ss)),
    )
    dot_x, dot_y, dr = px1 + 9 * ss, (py1 + py2) / 2.0, 2.7 * ss
    draw.ellipse((dot_x - dr, dot_y - dr, dot_x + dr, dot_y + dr), fill=(*pill_accent, 255))

    down = img.resize((CANVAS_W, CANVAS_H), Image.Resampling.LANCZOS)
    td = ImageDraw.Draw(down)
    td.text((px1 // ss + 16, py1 // ss + 3), tag, font=font_1x, fill=(*WHITE, 255))
    raw = _to_premul_bgra(down)
    if cache_key is not None:
        if len(_SPRITE_CACHE) >= _SPRITE_CACHE_MAX:
            _SPRITE_CACHE.clear()
        _SPRITE_CACHE[cache_key] = raw
    return raw


class CursorOverlay:
    """Thread-safe 60 FPS animated Windows overlay cursor."""

    def __init__(self, style: str = "apple-black") -> None:
        self._enabled = sys.platform == "win32"
        self._style = style if style in STYLES else "apple-black"
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._x: float | None = None
        self._y: float | None = None
        self._src_x = self._src_y = self._ctrl_x = self._ctrl_y = 0.0
        self._dst_x: float | None = None
        self._dst_y: float | None = None
        self._glide_t0: float | None = None
        self._glide_dur = GLIDE_MIN_S
        self._trail: list[tuple[float, float]] = []
        self._label = "CursorFlow"
        self._action = "pointer"
        self._pulse_t: float | None = None
        self._dirty = False
        self._visible = False
        self._thread: threading.Thread | None = None
        if self._enabled:
            self._thread = threading.Thread(target=self._run, name="cursorflow-overlay", daemon=True)
            self._thread.start()
            self._ready.wait(timeout=1.5)

    def set_style(self, style: str) -> None:
        if style in STYLES:
            with self._lock:
                self._style = style
                self._dirty = True

    def move_to(self, x: float, y: float, *, label: str | None = None, action: str = "pointer", animate: bool = True) -> None:
        if not self._enabled or self._stop.is_set():
            return
        now = time.monotonic()
        with self._lock:
            tx, ty = float(x), float(y)
            if self._x is None or self._y is None or not animate:
                self._x, self._y = tx, ty
                self._dst_x, self._dst_y = tx, ty
                self._glide_t0 = None
                self._trail.clear()
            else:
                dist = math.hypot(tx - self._x, ty - self._y)
                if dist > 4.0:
                    self._src_x, self._src_y = self._x, self._y
                    self._ctrl_x, self._ctrl_y = bezier_control(self._x, self._y, tx, ty)
                    self._dst_x, self._dst_y = tx, ty
                    self._glide_t0 = now
                    self._glide_dur = min(GLIDE_MAX_S, max(GLIDE_MIN_S, dist / 2400.0))
                else:
                    self._x, self._y = tx, ty
                    self._dst_x, self._dst_y = tx, ty
                    self._glide_t0 = None
            if label:
                self._label = label
            self._action = action
            self._visible = True
            self._dirty = True

    def pulse(self, action: str = "click", label: str | None = None) -> None:
        if not self._enabled or self._stop.is_set():
            return
        with self._lock:
            self._pulse_t = time.monotonic()
            self._action = action
            if label:
                self._label = label
            self._dirty = True

    def close(self) -> None:
        self._stop.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.0)
            self._thread = None

    def _run(self) -> None:
        try:
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

            user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
            user32.DefWindowProcW.restype = LRESULT
            user32.RegisterClassExW.argtypes = [ctypes.POINTER(_WNDCLASSEXW)]
            user32.RegisterClassExW.restype = wintypes.ATOM
            user32.CreateWindowExW.argtypes = [
                wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
            ]
            user32.CreateWindowExW.restype = wintypes.HWND
            user32.UpdateLayeredWindow.argtypes = [
                wintypes.HWND, wintypes.HDC, ctypes.POINTER(wintypes.POINT), ctypes.POINTER(_SIZE),
                wintypes.HDC, ctypes.POINTER(wintypes.POINT), wintypes.COLORREF,
                ctypes.POINTER(_BLENDFUNCTION), wintypes.DWORD,
            ]
            user32.UpdateLayeredWindow.restype = wintypes.BOOL
            user32.SetWindowPos.argtypes = [
                wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT,
            ]
            user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
            user32.DestroyWindow.argtypes = [wintypes.HWND]
            user32.PeekMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT]
            user32.PeekMessageW.restype = wintypes.BOOL
            user32.GetDC.argtypes = [wintypes.HWND]
            user32.GetDC.restype = wintypes.HDC
            user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
            gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
            gdi32.CreateCompatibleDC.restype = wintypes.HDC
            gdi32.DeleteDC.argtypes = [wintypes.HDC]
            gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
            gdi32.SelectObject.restype = wintypes.HGDIOBJ
            gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
            gdi32.CreateDIBSection.argtypes = [
                wintypes.HDC, ctypes.POINTER(_BITMAPINFO), wintypes.UINT,
                ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD,
            ]
            gdi32.CreateDIBSection.restype = wintypes.HBITMAP
            kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
            kernel32.GetModuleHandleW.restype = wintypes.HINSTANCE

            def wnd_proc(hwnd, msg, wparam, lparam):
                if msg == WM_NCHITTEST:
                    return HTTRANSPARENT
                if msg == WM_DESTROY:
                    return 0
                return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

            proc_ref = WNDPROC(wnd_proc)
            hinst = kernel32.GetModuleHandleW(None)
            cls_name = f"CursorFlowOverlay_{id(self)}"
            wc = _WNDCLASSEXW()
            wc.cbSize = ctypes.sizeof(_WNDCLASSEXW)
            wc.lpfnWndProc = proc_ref
            wc.hInstance = hinst
            wc.lpszClassName = cls_name
            user32.RegisterClassExW(ctypes.byref(wc))

            ex_style = WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
            hwnd = user32.CreateWindowExW(
                ex_style, cls_name, "CursorFlow", WS_POPUP,
                0, 0, CANVAS_W, CANVAS_H, None, None, hinst, None,
            )
            if not hwnd:
                self._ready.set()
                return

            screen_dc = user32.GetDC(None)
            mem_dc = gdi32.CreateCompatibleDC(screen_dc)
            bmi = _BITMAPINFO()
            bmi.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
            bmi.bmiHeader.biWidth = CANVAS_W
            bmi.bmiHeader.biHeight = -CANVAS_H
            bmi.bmiHeader.biPlanes = 1
            bmi.bmiHeader.biBitCount = 32
            bmi.bmiHeader.biCompression = BI_RGB
            bits = ctypes.c_void_p()
            hbmp = gdi32.CreateDIBSection(screen_dc, ctypes.byref(bmi), DIB_RGB_COLORS, ctypes.byref(bits), None, 0)
            old_bmp = gdi32.SelectObject(mem_dc, hbmp)

            blend = _BLENDFUNCTION(AC_SRC_OVER, 0, 255, AC_SRC_ALPHA)
            pt_src = wintypes.POINT(0, 0)
            size_obj = _SIZE(CANVAS_W, CANVAS_H)

            self._ready.set()
            shown = False
            msg = wintypes.MSG()
            t0 = time.monotonic()
            topmost_frame = 0
            while not self._stop.is_set():
                while user32.PeekMessageW(ctypes.byref(msg), hwnd, 0, 0, 1):
                    user32.TranslateMessage(ctypes.byref(msg))
                    user32.DispatchMessageW(ctypes.byref(msg))

                now = time.monotonic()
                phase = now - t0
                gliding = False
                with self._lock:
                    if self._glide_t0 is not None and self._dst_x is not None and self._dst_y is not None:
                        u = (now - self._glide_t0) / max(0.01, self._glide_dur)
                        if u >= 1.0:
                            self._x, self._y = self._dst_x, self._dst_y
                            self._glide_t0 = None
                            if self._trail:
                                self._trail.pop(0)
                        else:
                            nx, ny = bezier_point(self._src_x, self._src_y, self._ctrl_x, self._ctrl_y, self._dst_x, self._dst_y, u)
                            self._x, self._y = nx, ny
                            self._trail.append((nx, ny))
                            if len(self._trail) > TRAIL_MAX:
                                del self._trail[:-TRAIL_MAX]
                            gliding = True
                    elif self._trail:
                        self._trail.pop(0)

                    x_f, y_f = self._x, self._y
                    visible = self._visible
                    label = self._label
                    action = self._action
                    style = self._style
                    pulse_t = self._pulse_t
                    trail_rel = tuple((px - x_f, py - y_f) for px, py in self._trail[:-1]) if (x_f is not None and y_f is not None and len(self._trail) > 1) else ()
                    dirty = self._dirty
                    self._dirty = False

                pulse_prog: float | None = None
                if pulse_t is not None:
                    el = now - pulse_t
                    if el < PULSE_DURATION_S:
                        pulse_prog = el / PULSE_DURATION_S
                    else:
                        with self._lock:
                            if self._pulse_t == pulse_t:
                                self._pulse_t = None

                animated = action in ("loading", "think", "type", "scroll_up", "scroll_down", "drag", "error", "confirm")
                if visible and x_f is not None and y_f is not None and (dirty or not shown or gliding or pulse_prog is not None or animated):
                    ix, iy = round(x_f), round(y_f)
                    if not shown:
                        user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
                        shown = True
                    raw = render_cursor_sprite(
                        label=label,
                        action=action,
                        style=style,
                        pulse_progress=pulse_prog,
                        anim_phase=phase,
                        trail_rel=trail_rel,
                    )
                    ctypes.memmove(bits, raw, len(raw))
                    pt_dst = wintypes.POINT(ix - TIP_X, iy - TIP_Y)
                    user32.UpdateLayeredWindow(
                        hwnd, screen_dc, ctypes.byref(pt_dst), ctypes.byref(size_obj),
                        mem_dc, ctypes.byref(pt_src), 0, ctypes.byref(blend), ULW_ALPHA,
                    )
                    topmost_frame += 1
                    if topmost_frame >= 15:
                        topmost_frame = 0
                        user32.SetWindowPos(
                            hwnd, HWND_TOPMOST, ix - TIP_X, iy - TIP_Y, CANVAS_W, CANVAS_H,
                            SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE | SWP_SHOWWINDOW,
                        )

                time.sleep(0.016 if (gliding or pulse_prog is not None or animated) else 0.035)

            user32.ShowWindow(hwnd, SW_HIDE)
            gdi32.SelectObject(mem_dc, old_bmp)
            gdi32.DeleteObject(hbmp)
            gdi32.DeleteDC(mem_dc)
            user32.ReleaseDC(None, screen_dc)
            user32.DestroyWindow(hwnd)
        except Exception:
            self._ready.set()


def run_demo(style: str = "apple-black") -> int:
    if sys.platform != "win32":
        print("CursorFlow demo requires Windows.")
        return 1
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    sw = max(640, int(user32.GetSystemMetrics(0)))
    sh = max(480, int(user32.GetSystemMetrics(1)))
    cx, cy = sw / 2.0, sh / 2.0
    ov = CursorOverlay(style=style)
    try:
        seq = [
            (cx, cy - 80, "LOADING", "loading", False, 1.4),
            (cx - 220, cy - 100, "READY", "pointer", False, 0.8),
            (cx + 160, cy - 110, "FLOW", "move", False, 0.8),
            (cx + 190, cy + 50, "CLICK", "click", True, 0.75),
            (cx - 30, cy + 120, "DOUBLE", "double", True, 0.8),
            (cx - 210, cy + 60, "MENU", "right_click", True, 0.8),
            (cx + 40, cy - 10, "DRAG", "drag", False, 0.9),
            (cx + 40, cy - 130, "SCROLL UP", "scroll_up", False, 0.9),
            (cx + 40, cy + 30, "SCROLL DOWN", "scroll_down", False, 0.9),
            (cx - 100, cy - 20, "TYPING", "type", False, 1.0),
            (cx + 150, cy + 90, "SHORTCUT", "hotkey", False, 0.8),
            (cx, cy, "CONFIRM PAY?", "confirm", True, 1.0),
            (cx, cy, "DONE", "done", True, 0.9),
        ]
        for x, y, lbl, act, do_pulse, hold in seq:
            ov.move_to(x, y, label=lbl, action=act)
            if do_pulse:
                time.sleep(0.24)
                ov.pulse(act, lbl)
            time.sleep(hold)
        return 0
    finally:
        ov.close()
