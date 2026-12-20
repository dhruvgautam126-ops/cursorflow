"""Global Double-Escape emergency stop monitor for Windows.

Checks only VK_ESCAPE via GetAsyncKeyState (never logs or inspects any other
keys, requires no admin rights). Pressing Escape twice within ``window_s``
seconds fires the emergency stop callback and sets the shared stop event.
"""

from __future__ import annotations

import ctypes
import sys
import threading
import time
from typing import Callable

VK_ESCAPE = 0x1B


class DoubleEscMonitor:
    def __init__(
        self,
        on_stop: Callable[[], None],
        *,
        window_s: float = 1.0,
        poll_s: float = 0.025,
    ) -> None:
        self._on_stop = on_stop
        self._window_s = window_s
        self._poll_s = poll_s
        self._stop_thread = threading.Event()
        self._last_press: float = 0.0
        self._was_down = False
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if sys.platform != "win32" or self._thread is not None:
            return
        self._stop_thread.clear()
        self._thread = threading.Thread(target=self._loop, name="cursorflow-esc-stop", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_thread.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=0.5)
        self._thread = None

    def feed_press(self, now: float | None = None) -> bool:
        """Pure helper used by both the polling loop and unit tests."""
        t = time.monotonic() if now is None else now
        if self._last_press > 0 and (t - self._last_press) <= self._window_s:
            self._last_press = 0.0
            self._on_stop()
            return True
        self._last_press = t
        return False

    def _loop(self) -> None:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
        user32.GetAsyncKeyState.restype = ctypes.c_short
        while not self._stop_thread.is_set():
            down = bool(user32.GetAsyncKeyState(VK_ESCAPE) & 0x8000)
            if down and not self._was_down:
                self.feed_press()
            self._was_down = down
            time.sleep(self._poll_s)
