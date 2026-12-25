"""Wispr Flow–style minimal floating oval voice capsule for CursorFlow.

- True rounded oval pill shape (Win32 ``CreateRoundRectRgn``)
- Always stays on top of every window (re-asserts ``HWND_TOPMOST`` with ``SWP_NOACTIVATE``)
- Remembers its desktop position across launches
- Compact live **amplitude box** that reacts smoothly to your voice
- Continuous Windows ``System.Speech`` listening: never auto-stops until you click **■** (or ``Esc``)
- One-click collapse button shrinks it to a tiny floating nub
"""

from __future__ import annotations

import ctypes
import math
import sys
import threading
import tkinter as tk
from ctypes import wintypes

from .config import CursorFlowConfig
from .runner import TaskRunner
from .speech import ContinuousSpeechListener

BG = "#09090B"
SURFACE = "#16161B"
BORDER = "#2A2A32"
WHITE = "#FAFAFA"
MUTED = "#9A9AA6"
RED = "#EF4444"
RED_DARK = "#B91C1C"
BLUE = "#3B82F6"
BLUE_HI = "#60A5FA"

HWND_TOPMOST = wintypes.HWND(-1)
SWP_NOMOVE = 0x0002
SWP_NOSIZE = 0x0001
SWP_NOACTIVATE = 0x0010


def _apply_pill_region(hwnd: int, width: int, height: int, radius: int) -> None:
    if sys.platform != "win32" or not hwnd:
        return
    try:
        gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        rgn = gdi32.CreateRoundRectRgn(0, 0, width + 1, height + 1, radius, radius)
        if rgn:
            user32.SetWindowRgn(wintypes.HWND(hwnd), rgn, True)
    except Exception:
        pass


def _keep_topmost(hwnd: int) -> None:
    if sys.platform != "win32" or not hwnd:
        return
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.SetWindowPos(
            wintypes.HWND(hwnd),
            HWND_TOPMOST,
            0,
            0,
            0,
            0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE,
        )
    except Exception:
        pass


class FloatingCapsule:
    """Minimal always-on-top oval pill capsule with continuous Mic/Stop & live amplitude."""

    def __init__(self, cfg: CursorFlowConfig | None = None) -> None:
        self.cfg = cfg or CursorFlowConfig.load()
        self.runner = TaskRunner(self.cfg)
        self.listening = False
        self.collapsed = False
        self._amp = 0.08
        self._smooth_amp = 0.08
        self._phase = 0.0
        self._drag_origin = (0, 0)
        self._listener: ContinuousSpeechListener | None = None
        self._topmost_tick = 0

    def run(self) -> int:
        root = tk.Tk()
        root.title("CursorFlow Capsule")
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        try:
            root.attributes("-alpha", 0.95)
        except tk.TclError:
            pass
        root.configure(bg=BG)

        full_w, full_h = 312, 44
        mini_w, mini_h = 112, 34
        sw = root.winfo_screenwidth()
        sh = root.winfo_screenheight()
        init_x = self.cfg.capsule_x if self.cfg.capsule_x is not None else (sw - full_w) // 2
        init_y = self.cfg.capsule_y if self.cfg.capsule_y is not None else max(18, 22)
        init_x = max(0, min(sw - full_w, init_x))
        init_y = max(0, min(sh - full_h, init_y))
        root.geometry(f"{full_w}x{full_h}+{init_x}+{init_y}")

        outer = tk.Frame(root, bg=BORDER, padx=1, pady=1)
        outer.pack(fill="both", expand=True)
        pill = tk.Frame(outer, bg=BG, padx=8, pady=4)
        pill.pack(fill="both", expand=True)

        root.update_idletasks()
        hwnd = int(root.winfo_id())
        try:
            parent_hwnd = int(ctypes.WinDLL("user32").GetParent(wintypes.HWND(hwnd)))
            if parent_hwnd:
                hwnd = parent_hwnd
        except Exception:
            pass
        _apply_pill_region(hwnd, full_w, full_h, full_h)
        _keep_topmost(hwnd)

        def start_drag(e):
            self._drag_origin = (e.x_root - root.winfo_x(), e.y_root - root.winfo_y())

        def do_drag(e):
            dx, dy = self._drag_origin
            nx, ny = e.x_root - dx, e.y_root - dy
            root.geometry(f"+{nx}+{ny}")

        def end_drag(_e):
            nx, ny = int(root.winfo_x()), int(root.winfo_y())
            if nx != self.cfg.capsule_x or ny != self.cfg.capsule_y:
                self.cfg.capsule_x = nx
                self.cfg.capsule_y = ny
                self.cfg.save()

        for widget in (pill,):
            widget.bind("<ButtonPress-1>", start_drag)
            widget.bind("<B1-Motion>", do_drag)
            widget.bind("<ButtonRelease-1>", end_drag)

        # Compact Mic button
        mic_btn = tk.Button(
            pill,
            text="●",
            bg=SURFACE,
            fg=RED,
            activebackground=RED_DARK,
            activeforeground=WHITE,
            bd=0,
            font=("Segoe UI Semibold", 10),
            width=3,
            pady=2,
            cursor="hand2",
        )
        mic_btn.pack(side="left", padx=(2, 6))

        # Live voice amplitude box (11 bars inside subtle dark trough)
        wave_w, wave_h = 84, 24
        wave = tk.Canvas(pill, width=wave_w, height=wave_h, bg=SURFACE, highlightthickness=1, highlightbackground=BORDER)
        wave.pack(side="left", padx=(0, 6))
        wave.bind("<ButtonPress-1>", start_drag)
        wave.bind("<B1-Motion>", do_drag)
        wave.bind("<ButtonRelease-1>", end_drag)
        bar_count = 11
        bars = [
            wave.create_rectangle(6 + i * 7, 10, 10 + i * 7, 14, fill=MUTED, width=0)
            for i in range(bar_count)
        ]

        # Short status readout
        status_var = tk.StringVar(value="Ready")
        status_lbl = tk.Label(pill, textvariable=status_var, bg=BG, fg=MUTED, font=("Segoe UI Semibold", 8), width=11, anchor="w")
        status_lbl.pack(side="left", padx=(0, 2))
        status_lbl.bind("<ButtonPress-1>", start_drag)
        status_lbl.bind("<B1-Motion>", do_drag)
        status_lbl.bind("<ButtonRelease-1>", end_drag)

        # Stop button
        stop_btn = tk.Button(
            pill,
            text="■",
            bg=SURFACE,
            fg=WHITE,
            activebackground=RED,
            activeforeground=WHITE,
            bd=0,
            font=("Segoe UI Semibold", 8),
            width=3,
            pady=3,
            cursor="hand2",
        )
        stop_btn.pack(side="right", padx=(2, 1))

        # Collapse / minimize-to-nub button (preserves exact button order on expand!)
        def toggle_collapse() -> None:
            self.collapsed = not self.collapsed
            if self.collapsed:
                status_lbl.pack_forget()
                stop_btn.pack_forget()
                close_btn.pack_forget()
                mini_btn.configure(text="+")
                root.geometry(f"{mini_w}x{mini_h}")
                _apply_pill_region(hwnd, mini_w, mini_h, mini_h)
            else:
                mini_btn.pack_forget()
                mini_btn.configure(text="–")
                status_lbl.pack(side="left", padx=(0, 2))
                stop_btn.pack(side="right", padx=(2, 1))
                close_btn.pack(side="right", padx=(2, 0))
                mini_btn.pack(side="right", padx=(1, 1))
                root.geometry(f"{full_w}x{full_h}")
                _apply_pill_region(hwnd, full_w, full_h, full_h)
            _keep_topmost(hwnd)

        close_btn = tk.Button(
            pill,
            text="✕",
            bg=BG,
            fg=MUTED,
            activeforeground=WHITE,
            bd=0,
            font=("Segoe UI", 8),
            cursor="hand2",
            command=lambda: (stop_mic(), root.destroy()),
        )
        close_btn.pack(side="right", padx=(2, 0))

        mini_btn = tk.Button(
            pill,
            text="–",
            bg=BG,
            fg=MUTED,
            activeforeground=WHITE,
            bd=0,
            font=("Segoe UI Semibold", 9),
            cursor="hand2",
            command=toggle_collapse,
        )
        mini_btn.pack(side="right", padx=(1, 1))

        def on_heard(text: str) -> None:
            if not self.listening:
                return
            clean = text.strip()
            if not clean:
                return
            root.after(0, lambda: status_var.set(clean[:11]))
            root.after(0, lambda: status_lbl.configure(fg=WHITE))

            def _exec() -> None:
                latest_cfg = CursorFlowConfig.load()
                self.runner.cfg = latest_cfg
                report = self.runner.execute(clean, animate=True)
                if self.listening:
                    if report.status == "completed":
                        tag = "Dry OK" if latest_cfg.mode == "dry-run" else "Done"
                    else:
                        tag = report.status.title()[:11]
                    root.after(0, lambda t=tag: status_var.set(t))
                    root.after(950, lambda: status_var.set("Listening") if self.listening else None)
                    root.after(950, lambda: status_lbl.configure(fg=BLUE_HI) if self.listening else None)

            threading.Thread(target=_exec, daemon=True).start()

        def on_level(lvl: float) -> None:
            self._amp = max(0.08, min(1.0, lvl * 1.65))

        def on_status(msg: str) -> None:
            root.after(0, lambda: status_var.set(msg[:11]))

        def start_mic() -> None:
            if self.listening:
                return
            self.listening = True
            self._amp = 0.25
            mic_btn.configure(bg=RED, fg=WHITE, text="●")
            status_var.set("Starting…")
            status_lbl.configure(fg=BLUE_HI)
            self._listener = ContinuousSpeechListener(on_text=on_heard, on_level=on_level, on_status=on_status)
            if not self._listener.start():
                self.listening = False
                mic_btn.configure(bg=SURFACE, fg=RED, text="●")
                status_var.set("No Mic")
                status_lbl.configure(fg=RED)

        def stop_mic() -> None:
            self.listening = False
            self._amp = 0.08
            self.runner.emergency_stop()
            if self._listener is not None:
                self._listener.stop()
                self._listener = None
            mic_btn.configure(bg=SURFACE, fg=RED, text="●")
            status_var.set("Paused")
            status_lbl.configure(fg=MUTED)

        mic_btn.configure(command=start_mic)
        stop_btn.configure(command=stop_mic)
        root.bind("<Escape>", lambda _e: stop_mic())

        def tick() -> None:
            self._phase += 0.28
            # Exponential smoothing for liquid amplitude bars
            target = self._amp if self.listening else 0.08
            self._smooth_amp += (target - self._smooth_amp) * 0.42

            for i, bid in enumerate(bars):
                if self.listening:
                    center_bias = 1.0 - 0.45 * abs(i - (bar_count - 1) / 2.0) / (bar_count / 2.0)
                    wave_mod = 0.55 + 0.45 * abs(math.sin(self._phase + i * 0.72))
                    amp = max(0.16, min(1.0, self._smooth_amp * center_bias * wave_mod * 1.45))
                    half_h = max(2, int(amp * 10))
                    col = RED if i % 4 == 1 else (BLUE_HI if amp > 0.5 else BLUE)
                else:
                    half_h = 2
                    col = BORDER
                x1 = 6 + i * 7
                wave.coords(bid, x1, 12 - half_h, x1 + 4, 12 + half_h)
                wave.itemconfig(bid, fill=col)

            self._topmost_tick += 1
            if self._topmost_tick >= 12:  # ~500 ms topmost re-assert (never sinks behind apps)
                self._topmost_tick = 0
                _keep_topmost(hwnd)

            root.after(38, tick)

        tick()
        root.mainloop()
        stop_mic()
        return 0


def launch_capsule() -> int:
    return FloatingCapsule().run()
