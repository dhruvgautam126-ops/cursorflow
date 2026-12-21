"""Floating oval watermark capsule with continuous Mic + Stop and moving amplitude bars."""

from __future__ import annotations

import math
import threading
import time
import tkinter as tk

from .config import CursorFlowConfig
from .runner import TaskRunner

BG = "#09090B"
SURFACE = "#141418"
BORDER = "#27272C"
WHITE = "#FAFAFA"
MUTED = "#9A9AA6"
RED = "#EF4444"
RED_DARK = "#B91C1C"
BLUE = "#3B82F6"


class FloatingCapsule:
    """Always-on-top oval/pill capsule that keeps listening until Stop is clicked."""

    def __init__(self, cfg: CursorFlowConfig | None = None) -> None:
        self.cfg = cfg or CursorFlowConfig.load()
        self.runner = TaskRunner(self.cfg)
        self.listening = False
        self._amp = 0.15
        self._phase = 0.0
        self._drag_origin = (0, 0)
        self._stream = None

    def run(self) -> int:
        root = tk.Tk()
        root.title("CursorFlow Capsule")
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        try:
            root.attributes("-alpha", 0.94)
        except tk.TclError:
            pass
        root.configure(bg=BG)

        w, h = 340, 56
        sw = root.winfo_screenwidth()
        sh = root.winfo_screenheight()
        root.geometry(f"{w}x{h}+{(sw - w) // 2}+{max(24, sh - h - 64)}")

        outer = tk.Frame(root, bg=BORDER, padx=1, pady=1)
        outer.pack(fill="both", expand=True)
        pill = tk.Frame(outer, bg=BG, padx=10, pady=6)
        pill.pack(fill="both", expand=True)

        def start_drag(e):
            self._drag_origin = (e.x_root - root.winfo_x(), e.y_root - root.winfo_y())

        def do_drag(e):
            dx, dy = self._drag_origin
            root.geometry(f"+{e.x_root - dx}+{e.y_root - dy}")

        pill.bind("<ButtonPress-1>", start_drag)
        pill.bind("<B1-Motion>", do_drag)

        # Mic button (starts continuous listening; never auto-stops)
        mic_btn = tk.Button(
            pill,
            text="● MIC",
            bg=SURFACE,
            fg=WHITE,
            activebackground=RED_DARK,
            activeforeground=WHITE,
            bd=0,
            font=("Segoe UI Semibold", 8),
            padx=10,
            pady=6,
            cursor="hand2",
        )
        mic_btn.pack(side="left", padx=(0, 8))

        # Moving amplitude bars canvas
        wave = tk.Canvas(pill, width=110, height=34, bg=BG, highlightthickness=0)
        wave.pack(side="left", padx=(0, 8))
        wave.bind("<ButtonPress-1>", start_drag)
        wave.bind("<B1-Motion>", do_drag)
        bars = [wave.create_rectangle(6 + i * 11, 14, 12 + i * 11, 20, fill=MUTED, width=0) for i in range(9)]

        status_var = tk.StringVar(value="Idle")
        status_lbl = tk.Label(pill, textvariable=status_var, bg=BG, fg=MUTED, font=("Segoe UI", 8), width=9, anchor="w")
        status_lbl.pack(side="left")

        # Stop / Pause button (only way to stop listening)
        stop_btn = tk.Button(
            pill,
            text="■ STOP",
            bg=SURFACE,
            fg=RED,
            activebackground=RED,
            activeforeground=WHITE,
            bd=0,
            font=("Segoe UI Semibold", 8),
            padx=10,
            pady=6,
            cursor="hand2",
        )
        stop_btn.pack(side="right", padx=(4, 0))

        close_btn = tk.Button(
            pill,
            text="✕",
            bg=BG,
            fg=MUTED,
            bd=0,
            font=("Segoe UI", 8),
            cursor="hand2",
            command=root.destroy,
        )
        close_btn.pack(side="right", padx=(4, 0))

        def start_mic() -> None:
            if self.listening:
                return
            self.listening = True
            mic_btn.configure(bg=RED, fg=WHITE, text="● LIVE")
            status_var.set("Listening")
            status_lbl.configure(fg=BLUE)
            self._start_audio_meter()

        def stop_mic() -> None:
            self.listening = False
            self.runner.emergency_stop()
            self._stop_audio_meter()
            mic_btn.configure(bg=SURFACE, fg=WHITE, text="● MIC")
            status_var.set("Paused")
            status_lbl.configure(fg=MUTED)

        mic_btn.configure(command=start_mic)
        stop_btn.configure(command=stop_mic)
        root.bind("<Escape>", lambda _e: stop_mic())

        def tick() -> None:
            self._phase += 0.22
            for i, bid in enumerate(bars):
                if self.listening:
                    amp = max(0.18, min(1.0, self._amp * (0.65 + 0.55 * abs(math.sin(self._phase + i * 0.65)))))
                    half_h = int(3 + amp * 13)
                    col = RED if i % 3 == 0 else BLUE
                else:
                    half_h = 2
                    col = MUTED
                x1 = 6 + i * 11
                wave.coords(bid, x1, 17 - half_h, x1 + 6, 17 + half_h)
                wave.itemconfig(bid, fill=col)
            root.after(45, tick)

        tick()
        root.mainloop()
        self._stop_audio_meter()
        return 0

    def _start_audio_meter(self) -> None:
        try:
            import sounddevice as sd
            import numpy as np

            def cb(indata, _frames, _time, _status):
                if self.listening:
                    rms = float(np.sqrt(np.mean(indata ** 2)))
                    self._amp = max(0.15, min(1.0, rms * 14.0))

            self._stream = sd.InputStream(channels=1, samplerate=16000, callback=cb)
            self._stream.start()
        except Exception:
            # Smooth simulated amplitude if sounddevice is not installed
            def _sim():
                while self.listening:
                    self._amp = 0.45 + 0.35 * abs(math.sin(time.monotonic() * 5.0))
                    time.sleep(0.06)

            threading.Thread(target=_sim, daemon=True).start()

    def _stop_audio_meter(self) -> None:
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None


def launch_capsule() -> int:
    return FloatingCapsule().run()
