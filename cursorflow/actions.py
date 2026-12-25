"""Fast Win32 SendInput action engine for CursorFlow.

Supports precision clicking, dragging, scrolling, Unicode typing, key combos,
and timed key holds (useful for games, editors, and media controls) — always
paired with animated CursorFlow overlay feedback and Safety Guard checks.
"""

from __future__ import annotations

import ctypes
import re
import sys
import time
from ctypes import wintypes
from dataclasses import dataclass

from .cursor import CursorOverlay

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_ABSOLUTE = 0x8000
MOUSEEVENTF_VIRTUALDESK = 0x4000

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

WHEEL_DELTA = 120
SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79

ULONG_PTR = ctypes.c_size_t

VK_MAP: dict[str, int] = {
    **{c: ord(c.upper()) for c in "abcdefghijklmnopqrstuvwxyz"},
    **{c: ord(c) for c in "0123456789"},
    "enter": 0x0D,
    "return": 0x0D,
    "space": 0x20,
    "tab": 0x09,
    "esc": 0x1B,
    "escape": 0x1B,
    "backspace": 0x08,
    "delete": 0x2E,
    "del": 0x2E,
    "insert": 0x2D,
    "home": 0x24,
    "end": 0x23,
    "pageup": 0x21,
    "pagedown": 0x22,
    "left": 0x25,
    "up": 0x26,
    "right": 0x27,
    "down": 0x28,
    "shift": 0xA0,
    "ctrl": 0xA2,
    "control": 0xA2,
    "alt": 0xA4,
    "option": 0xA4,
    "win": 0x5B,
    "cmd": 0x5B,
    "super": 0x5B,
    "f1": 0x70,
    "f2": 0x71,
    "f3": 0x72,
    "f4": 0x73,
    "f5": 0x74,
    "f6": 0x75,
    "f7": 0x76,
    "f8": 0x77,
    "f9": 0x78,
    "f10": 0x79,
    "f11": 0x7A,
    "f12": 0x7B,
    "volumeup": 0xAF,
    "volumedown": 0xAE,
    "mute": 0xAD,
    "playpause": 0xB3,
}

EXTENDED_VKS = frozenset(
    {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x5B, 0xB3}
)


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT), ("hi", _HARDWAREINPUT)]


class _INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


@dataclass(frozen=True)
class ActionCommand:
    kind: str  # "click"|"double"|"right_click"|"move"|"drag"|"scroll"|"type"|"press"|"hold"|"wait"|"done"
    x: int = 0
    y: int = 0
    x2: int = 0
    y2: int = 0
    amount: int = 0
    text: str = ""
    keys: tuple[str, ...] = ()
    ms: int = 0


_NUM = r"(-?\d{1,5})"


def parse_action_line(line: str) -> ActionCommand | None:
    """Parse a single action line into an ``ActionCommand``."""
    s = (line or "").strip()
    if not s:
        return None
    low = s.lower()

    if m := re.fullmatch(rf"click\s+{_NUM}\s+{_NUM}", low):
        return ActionCommand("click", x=int(m[1]), y=int(m[2]))
    if m := re.fullmatch(rf"(?:double|double_click|dblclick)\s+{_NUM}\s+{_NUM}", low):
        return ActionCommand("double", x=int(m[1]), y=int(m[2]))
    if m := re.fullmatch(rf"(?:right_click|rightclick|rclick)\s+{_NUM}\s+{_NUM}", low):
        return ActionCommand("right_click", x=int(m[1]), y=int(m[2]))
    if m := re.fullmatch(rf"move\s+{_NUM}\s+{_NUM}", low):
        return ActionCommand("move", x=int(m[1]), y=int(m[2]))
    if m := re.fullmatch(rf"drag\s+{_NUM}\s+{_NUM}\s+{_NUM}\s+{_NUM}", low):
        return ActionCommand("drag", x=int(m[1]), y=int(m[2]), x2=int(m[3]), y2=int(m[4]))
    if m := re.fullmatch(r"scroll\s+(up|down)(?:\s+(\d{1,3}))?", low):
        notches = int(m[2] or 3)
        return ActionCommand("scroll", amount=notches if m[1] == "up" else -notches)
    if m := re.fullmatch(r"type\s+([\"'])(.*)\1", s, re.I):
        return ActionCommand("type", text=m[2])
    if m := re.fullmatch(r"type\s+(.+)", s, re.I):
        return ActionCommand("type", text=m[1])
    if m := re.fullmatch(r"press\s+([a-z0-9_+ ]+)", low):
        keys = tuple(k.strip() for k in re.split(r"[+\s]+", m[1]) if k.strip())
        if keys and all(k in VK_MAP for k in keys):
            return ActionCommand("press", keys=keys)
    if m := re.fullmatch(r"hold\s+([a-z0-9_]+)\s+(\d{2,5})", low):
        key, ms = m[1], min(5000, max(20, int(m[2])))
        if key in VK_MAP:
            return ActionCommand("hold", keys=(key,), ms=ms)
    if m := re.fullmatch(r"(?:wait|sleep)\s+(\d{1,5})", low):
        return ActionCommand("wait", ms=min(10000, int(m[1])))
    if m := re.fullmatch(r"done(?:\s+([\"']?)(.*)\1)?", s, re.I):
        return ActionCommand("done", text=(m[2] or "").strip())
    return None


class ActionExecutor:
    """Executes validated ``ActionCommand`` items via Windows SendInput."""

    def __init__(self, *, dry_run: bool = True, overlay: CursorOverlay | None = None) -> None:
        self.dry_run = dry_run
        self.overlay = overlay
        self._user32 = ctypes.WinDLL("user32", use_last_error=True) if sys.platform == "win32" else None

    def _send(self, *inputs: _INPUT) -> None:
        if self.dry_run or self._user32 is None or not inputs:
            return
        arr = (_INPUT * len(inputs))(*inputs)
        self._user32.SendInput(len(inputs), arr, ctypes.sizeof(_INPUT))

    def _norm(self, x: int, y: int) -> tuple[int, int]:
        if self._user32 is None:
            return 0, 0
        m = self._user32.GetSystemMetrics
        left, top = m(SM_XVIRTUALSCREEN), m(SM_YVIRTUALSCREEN)
        w, h = max(2, m(SM_CXVIRTUALSCREEN)), max(2, m(SM_CYVIRTUALSCREEN))
        nx = max(0, min(65535, round((x - left) * 65535 / (w - 1))))
        ny = max(0, min(65535, round((y - top) * 65535 / (h - 1))))
        return int(nx), int(ny)

    @staticmethod
    def _mouse(flags: int, dx: int = 0, dy: int = 0, data: int = 0) -> _INPUT:
        inp = _INPUT()
        inp.type = INPUT_MOUSE
        inp.mi = _MOUSEINPUT(dx, dy, data & 0xFFFFFFFF, flags, 0, 0)
        return inp

    @staticmethod
    def _key(vk: int = 0, scan: int = 0, flags: int = 0) -> _INPUT:
        inp = _INPUT()
        inp.type = INPUT_KEYBOARD
        inp.ki = _KEYBDINPUT(vk, scan, flags, 0, 0)
        return inp

    def execute(self, cmd: ActionCommand) -> str:
        prefix = "[dry-run] " if self.dry_run else ""
        if cmd.kind == "move":
            if self.overlay:
                self.overlay.move_to(cmd.x, cmd.y, label="FLOW", action="move")
            nx, ny = self._norm(cmd.x, cmd.y)
            self._send(self._mouse(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, nx, ny))
            return f"{prefix}move ({cmd.x}, {cmd.y})"

        if cmd.kind in ("click", "double", "right_click"):
            if self.overlay:
                self.overlay.move_to(cmd.x, cmd.y, label=cmd.kind.upper(), action=cmd.kind)
                self.overlay.pulse(cmd.kind, cmd.kind.upper())
            nx, ny = self._norm(cmd.x, cmd.y)
            move = self._mouse(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, nx, ny)
            if cmd.kind == "right_click":
                self._send(move, self._mouse(MOUSEEVENTF_RIGHTDOWN), self._mouse(MOUSEEVENTF_RIGHTUP))
            elif cmd.kind == "double":
                self._send(move, self._mouse(MOUSEEVENTF_LEFTDOWN), self._mouse(MOUSEEVENTF_LEFTUP))
                if not self.dry_run:
                    time.sleep(0.06)
                self._send(self._mouse(MOUSEEVENTF_LEFTDOWN), self._mouse(MOUSEEVENTF_LEFTUP))
            else:
                self._send(move, self._mouse(MOUSEEVENTF_LEFTDOWN), self._mouse(MOUSEEVENTF_LEFTUP))
            return f"{prefix}{cmd.kind} ({cmd.x}, {cmd.y})"

        if cmd.kind == "drag":
            if self.overlay:
                self.overlay.move_to(cmd.x, cmd.y, label="DRAG", action="drag")
            sx, sy = self._norm(cmd.x, cmd.y)
            ex, ey = self._norm(cmd.x2, cmd.y2)
            self._send(self._mouse(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, sx, sy))
            self._send(self._mouse(MOUSEEVENTF_LEFTDOWN))
            if self.overlay:
                self.overlay.move_to(cmd.x2, cmd.y2, label="DRAG", action="drag")
            if not self.dry_run:
                steps = 8
                for i in range(1, steps + 1):
                    ix = round(cmd.x + (cmd.x2 - cmd.x) * i / steps)
                    iy = round(cmd.y + (cmd.y2 - cmd.y) * i / steps)
                    nx, ny = self._norm(ix, iy)
                    self._send(self._mouse(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, nx, ny))
                    time.sleep(0.015)
            else:
                _ = (ex, ey)
            self._send(self._mouse(MOUSEEVENTF_LEFTUP))
            return f"{prefix}drag ({cmd.x},{cmd.y})->({cmd.x2},{cmd.y2})"

        if cmd.kind == "scroll":
            act = "scroll_up" if cmd.amount > 0 else "scroll_down"
            if self.overlay:
                self.overlay.pulse(act, "SCROLL UP" if cmd.amount > 0 else "SCROLL DOWN")
            self._send(self._mouse(MOUSEEVENTF_WHEEL, data=cmd.amount * WHEEL_DELTA))
            return f"{prefix}scroll {cmd.amount}"

        if cmd.kind == "type":
            if self.overlay:
                self.overlay.pulse("type", "TYPING")
            for ch in cmd.text:
                if ch in ("\n", "\r"):
                    self._send(self._key(vk=0x0D), self._key(vk=0x0D, flags=KEYEVENTF_KEYUP))
                elif ch == "\t":
                    self._send(self._key(vk=0x09), self._key(vk=0x09, flags=KEYEVENTF_KEYUP))
                else:
                    units = ch.encode("utf-16-le")
                    for i in range(0, len(units), 2):
                        cu = units[i] | (units[i + 1] << 8)
                        self._send(
                            self._key(scan=cu, flags=KEYEVENTF_UNICODE),
                            self._key(scan=cu, flags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP),
                        )
                if not self.dry_run:
                    time.sleep(0.012)
            return f"{prefix}type {len(cmd.text)} chars"

        if cmd.kind == "press":
            if self.overlay:
                self.overlay.pulse("hotkey", "+".join(cmd.keys).upper()[:14])
            vks = [VK_MAP[k] for k in cmd.keys]
            downs = [self._key(vk=v, flags=(KEYEVENTF_EXTENDEDKEY if v in EXTENDED_VKS else 0)) for v in vks]
            ups = [self._key(vk=v, flags=KEYEVENTF_KEYUP | (KEYEVENTF_EXTENDEDKEY if v in EXTENDED_VKS else 0)) for v in reversed(vks)]
            self._send(*downs)
            if not self.dry_run:
                time.sleep(0.03)
            self._send(*ups)
            return f"{prefix}press {'+'.join(cmd.keys)}"

        if cmd.kind == "hold":
            vk = VK_MAP[cmd.keys[0]]
            ext = KEYEVENTF_EXTENDEDKEY if vk in EXTENDED_VKS else 0
            if self.overlay:
                self.overlay.pulse("hotkey", f"HOLD {cmd.keys[0].upper()}")
            self._send(self._key(vk=vk, flags=ext))
            if not self.dry_run:
                time.sleep(cmd.ms / 1000.0)
            self._send(self._key(vk=vk, flags=KEYEVENTF_KEYUP | ext))
            return f"{prefix}hold {cmd.keys[0]} {cmd.ms}ms"

        if cmd.kind == "wait":
            if not self.dry_run:
                time.sleep(cmd.ms / 1000.0)
            return f"{prefix}wait {cmd.ms}ms"

        if cmd.kind == "done":
            if self.overlay:
                self.overlay.pulse("done", "DONE")
            return f"{prefix}done: {cmd.text}"

        raise ValueError(f"Unsupported action kind: {cmd.kind}")
