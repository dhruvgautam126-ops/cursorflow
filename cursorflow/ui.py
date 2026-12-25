"""Clean, minimalist monochrome (black / white / signal-red) CursorFlow desktop app."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from PIL import Image, ImageTk

from .config import CursorFlowConfig, set_user_env_key
from .connectors import CONNECTORS, ROOT_DIR, claude_code_command, mcp_snippet
from .cursor import CANVAS_H, CANVAS_W, STYLES, render_cursor_sprite, run_demo
from .discovery import connect_all_detected, connect_app_mcp, scan_ai_apps
from .emergency import DoubleEscMonitor
from .runner import TaskRunner, test_gateway
from .safety import Verdict

# Monochrome Obsidian / White / Signal-Red Palette
BG = "#09090B"
SIDEBAR = "#0E0E11"
SURFACE = "#141418"
SURFACE_2 = "#1B1B20"
BORDER = "#27272C"
WHITE = "#FAFAFA"
MUTED = "#9A9AA6"
RED = "#EF4444"
RED_DARK = "#B91C1C"
RED_SOFT = "#2A1215"
GREEN_SOFT = "#141418"
BLUE_ACCENT = "#3B82F6"

ICON_ICO = Path(__file__).resolve().parents[1] / "assets" / "cursorflow.ico"


def _bgra_to_photo(raw: bytes, scale: float = 0.78) -> ImageTk.PhotoImage:
    img = Image.frombytes("RGBA", (CANVAS_W, CANVAS_H), raw)
    b, g, r, a = img.split()
    rgba = Image.merge("RGBA", (r, g, b, a))
    nw, nh = max(1, int(CANVAS_W * scale)), max(1, int(CANVAS_H * scale))
    return ImageTk.PhotoImage(rgba.resize((nw, nh), Image.Resampling.LANCZOS))


class CursorFlowApp:
    def __init__(self, cfg: CursorFlowConfig | None = None) -> None:
        self.cfg = cfg or CursorFlowConfig.load()
        self.runner = TaskRunner(self.cfg)
        self.root = tk.Tk()
        self.root.title("CursorFlow")
        self.root.configure(bg=BG)
        self.root.geometry("1040x680")
        self.root.minsize(860, 560)
        if ICON_ICO.is_file():
            try:
                self.root.iconbitmap(str(ICON_ICO))
            except tk.TclError:
                pass

        self._photos: list[ImageTk.PhotoImage] = []
        self._active_tab = "studio"
        self._nav_buttons: dict[str, tk.Button] = {}
        self._pages: dict[str, tk.Frame] = {}
        self._last_report_md = ""
        self._auto_copy_var = tk.BooleanVar(value=True)

        self._build_layout()
        self._show_tab("studio")

        # Global Double-Escape emergency stop
        self._esc_monitor = DoubleEscMonitor(self._on_emergency_stop, window_s=1.0)
        self._esc_monitor.start()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        # First-run consent prompt
        if not self.cfg.onboarding_done:
            self.root.after(220, self._show_onboarding_modal)

    def _on_close(self) -> None:
        self.runner.emergency_stop()
        self._esc_monitor.stop()
        self.root.destroy()

    def _on_emergency_stop(self) -> None:
        self.runner.emergency_stop()

        def _notify() -> None:
            self.stop_badge_var.set("STOPPED (Esc ×2)")
            self._log("EMERGENCY STOP triggered (Esc ×2 within 1 s). All pending tasks cancelled.")

        self.root.after(0, _notify)

    def _show_onboarding_modal(self) -> None:
        win = tk.Toplevel(self.root)
        win.title("Welcome to CursorFlow")
        win.configure(bg=BG)
        win.geometry("500x340")
        win.resizable(False, False)
        win.transient(self.root)
        win.grab_set()

        wrap = tk.Frame(win, bg=BG, padx=26, pady=22, highlightbackground=BORDER, highlightthickness=1)
        wrap.pack(fill="both", expand=True)

        tk.Label(wrap, text="First-Time Setup", bg=BG, fg=RED, font=("Segoe UI Semibold", 8)).pack(anchor="w")
        tk.Label(wrap, text="Allow Local AI App Discovery?", bg=BG, fg=WHITE, font=("Segoe UI Semibold", 15)).pack(anchor="w", pady=(4, 8))
        tk.Label(
            wrap,
            text=(
                "CursorFlow can scan standard local config folders to detect Google Antigravity, "
                "Claude Desktop, Claude Code, ChatGPT, Cursor IDE, Gemini CLI, Windsurf, Zed, Ollama, "
                "and LM Studio so you can connect MCP with one click.\n\n"
                "• Read-only scan — API keys and secrets are never read or uploaded.\n"
                "• Backups (.bak) are always created before updating any config.\n"
                "• Default mode stays DRY-RUN. Press Esc ×2 anytime to stop."
            ),
            bg=BG,
            fg=MUTED,
            font=("Segoe UI", 9),
            justify="left",
            wraplength=440,
        ).pack(anchor="w", pady=(0, 20))

        btns = tk.Frame(wrap, bg=BG)
        btns.pack(fill="x", side="bottom")

        def allow() -> None:
            self.cfg.onboarding_done = True
            self.cfg.file_access_granted = True
            self.cfg.save()
            win.destroy()
            self._show_tab("autoconnect")
            self._refresh_discovery()

        def skip() -> None:
            self.cfg.onboarding_done = True
            self.cfg.file_access_granted = False
            self.cfg.save()
            win.destroy()
            self._log("Skipped local file scan. You can grant access anytime in Auto-Connect.")

        tk.Button(btns, text="Allow & Scan Apps", bg=RED, fg=WHITE, activebackground=RED_DARK, bd=0, font=("Segoe UI Semibold", 9), padx=16, pady=8, cursor="hand2", command=allow).pack(side="right", padx=(8, 0))
        tk.Button(btns, text="Not Now", bg=SURFACE, fg=MUTED, activebackground=SURFACE_2, bd=0, font=("Segoe UI", 9), padx=16, pady=8, cursor="hand2", command=skip).pack(side="right")

    def _build_layout(self) -> None:
        side = tk.Frame(self.root, bg=SIDEBAR, width=224, highlightbackground=BORDER, highlightthickness=1)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)

        brand = tk.Frame(side, bg=SIDEBAR, padx=18, pady=18)
        brand.pack(fill="x")
        dot = tk.Canvas(brand, width=14, height=14, bg=SIDEBAR, highlightthickness=0)
        dot.pack(side="left", padx=(0, 8))
        dot.create_oval(2, 2, 12, 12, fill=RED, outline="")
        tk.Label(brand, text="CursorFlow", bg=SIDEBAR, fg=WHITE, font=("Segoe UI Semibold", 13)).pack(side="left")

        tk.Frame(side, bg=BORDER, height=1).pack(fill="x", padx=14, pady=(0, 10))

        for key, label in (
            ("studio", "Studio"),
            ("autoconnect", "Auto-Connect"),
            ("cursors", "Cursors"),
            ("connect", "All 20 Apps"),
            ("safety", "Safety Guard"),
            ("settings", "Settings"),
        ):
            btn = tk.Button(
                side,
                text=f"  {label}",
                anchor="w",
                bg=SIDEBAR,
                fg=MUTED,
                activebackground=SURFACE_2,
                activeforeground=WHITE,
                bd=0,
                font=("Segoe UI", 10),
                padx=16,
                pady=10,
                cursor="hand2",
                command=lambda k=key: self._show_tab(k),
            )
            btn.pack(fill="x", padx=8, pady=2)
            self._nav_buttons[key] = btn

        foot = tk.Frame(side, bg=SIDEBAR, padx=16, pady=14)
        foot.pack(side="bottom", fill="x")
        tk.Frame(foot, bg=BORDER, height=1).pack(fill="x", pady=(0, 10))
        self.mode_badge_var = tk.StringVar(value=f"MODE: {self.cfg.mode.upper()}")
        tk.Label(foot, textvariable=self.mode_badge_var, bg=SURFACE_2, fg=WHITE, font=("Segoe UI Semibold", 8), padx=8, pady=4).pack(fill="x", pady=(0, 4))
        self.stop_badge_var = tk.StringVar(value="GUARD: ESC ×2 READY")
        tk.Label(foot, textvariable=self.stop_badge_var, bg=RED_SOFT, fg=RED, font=("Segoe UI Semibold", 8), padx=8, pady=4).pack(fill="x")

        self.content = tk.Frame(self.root, bg=BG)
        self.content.pack(side="left", fill="both", expand=True)

        self._pages["studio"] = self._build_studio(self.content)
        self._pages["autoconnect"] = self._build_autoconnect(self.content)
        self._pages["cursors"] = self._build_cursors(self.content)
        self._pages["connect"] = self._build_connect(self.content)
        self._pages["safety"] = self._build_safety(self.content)
        self._pages["settings"] = self._build_settings(self.content)

    def _show_tab(self, key: str) -> None:
        self._active_tab = key
        for frame in self._pages.values():
            frame.pack_forget()
        self._pages[key].pack(fill="both", expand=True)
        for k, btn in self._nav_buttons.items():
            if k == key:
                btn.configure(bg=SURFACE_2, fg=WHITE, font=("Segoe UI Semibold", 10))
            else:
                btn.configure(bg=SIDEBAR, fg=MUTED, font=("Segoe UI", 10))
        if key == "autoconnect" and self.cfg.file_access_granted:
            self._refresh_discovery()

    def _header(self, parent: tk.Frame, title: str, subtitle: str) -> None:
        hdr = tk.Frame(parent, bg=BG, padx=26, pady=18)
        hdr.pack(fill="x")
        tk.Label(hdr, text=title, bg=BG, fg=WHITE, font=("Segoe UI Semibold", 16)).pack(anchor="w")
        tk.Label(hdr, text=subtitle, bg=BG, fg=MUTED, font=("Segoe UI", 9)).pack(anchor="w", pady=(2, 0))
        tk.Frame(parent, bg=BORDER, height=1).pack(fill="x", padx=26)

    def _build_studio(self, parent: tk.Frame) -> tk.Frame:
        page = tk.Frame(parent, bg=BG)
        self._header(page, "Studio", "Type a task — CursorFlow animates, enforces Safety Guard, and generates a report for Antigravity/ChatGPT/Claude.")

        body = tk.Frame(page, bg=BG, padx=26, pady=18)
        body.pack(fill="both", expand=True)

        mode_row = tk.Frame(body, bg=BG)
        mode_row.pack(fill="x", pady=(0, 14))
        tk.Label(mode_row, text="Mode", bg=BG, fg=MUTED, font=("Segoe UI Semibold", 9)).pack(side="left", padx=(0, 10))
        self._mode_btns: dict[str, tk.Button] = {}
        for m in ("dry-run", "guide", "live"):
            b = tk.Button(
                mode_row,
                text=m.upper(),
                bg=RED if self.cfg.mode == m else SURFACE,
                fg=WHITE if self.cfg.mode == m else MUTED,
                activebackground=RED_DARK,
                activeforeground=WHITE,
                bd=0,
                font=("Segoe UI Semibold", 8),
                padx=12,
                pady=5,
                cursor="hand2",
                command=lambda mode_name=m: self._set_mode(mode_name),
            )
            b.pack(side="left", padx=(0, 6))
            self._mode_btns[m] = b

        tk.Checkbutton(
            mode_row,
            text="Auto-copy report to clipboard",
            variable=self._auto_copy_var,
            bg=BG,
            fg=MUTED,
            selectcolor=SURFACE_2,
            activebackground=BG,
            activeforeground=WHITE,
            font=("Segoe UI", 8),
        ).pack(side="right")

        comp = tk.Frame(body, bg=SURFACE, padx=12, pady=10, highlightbackground=BORDER, highlightthickness=1)
        comp.pack(fill="x", pady=(0, 12))
        self.cmd_entry = tk.Entry(comp, bg=SURFACE, fg=WHITE, insertbackground=RED, relief="flat", font=("Segoe UI", 11))
        self.cmd_entry.pack(side="left", fill="x", expand=True, padx=(4, 10))
        self.cmd_entry.insert(0, "open YouTube in Chrome")
        self.cmd_entry.bind("<Return>", lambda _e: self._dispatch_command())

        tk.Button(comp, text="Run Task", bg=RED, fg=WHITE, activebackground=RED_DARK, bd=0, font=("Segoe UI Semibold", 9), padx=16, pady=6, cursor="hand2", command=self._dispatch_command).pack(side="right")

        qrow = tk.Frame(body, bg=BG)
        qrow.pack(fill="x", pady=(0, 14))
        for label, sample in (
            ("Demo Cursors", "__demo__"),
            ("Open Floating Capsule", "__capsule__"),
            ("Copy Last Report", "__copy_report__"),
            ("Test Payment Guard", "click pay now checkout"),
            ("Test Delete Guard", "delete old project folder"),
        ):
            tk.Button(qrow, text=label, bg=SURFACE, fg=WHITE, activebackground=SURFACE_2, bd=0, font=("Segoe UI", 8), padx=10, pady=5, cursor="hand2", command=lambda s=sample: self._quick_action(s)).pack(side="left", padx=(0, 6))

        tk.Label(body, text="ACTIVITY & REPORT LOG", bg=BG, fg=MUTED, font=("Segoe UI Semibold", 8)).pack(anchor="w", pady=(4, 6))
        log_wrap = tk.Frame(body, bg=SURFACE, highlightbackground=BORDER, highlightthickness=1)
        log_wrap.pack(fill="both", expand=True)
        self.log_text = tk.Text(log_wrap, bg=SURFACE, fg=WHITE, insertbackground=RED, relief="flat", font=("Consolas", 9), padx=12, pady=10, wrap="word")
        self.log_text.pack(fill="both", expand=True)
        self._log("Ready. Press Esc twice within 1 second anytime for emergency stop.")
        return page

    def _build_autoconnect(self, parent: tk.Frame) -> tk.Frame:
        page = tk.Frame(parent, bg=BG)
        self._header(page, "Auto-Connect (Antigravity & Local AI Apps)", "One-click MCP setup with automatic .bak backups. Never modifies secrets.")

        top = tk.Frame(page, bg=BG, padx=26, pady=12)
        top.pack(fill="x")
        tk.Button(top, text="Scan Local AI Apps", bg=RED, fg=WHITE, activebackground=RED_DARK, bd=0, font=("Segoe UI Semibold", 9), padx=14, pady=6, cursor="hand2", command=self._grant_and_scan).pack(side="left", padx=(0, 8))
        tk.Button(top, text="Connect Antigravity Now", bg=WHITE, fg=BG, bd=0, font=("Segoe UI Semibold", 9), padx=14, pady=6, cursor="hand2", command=lambda: self._do_connect("antigravity")).pack(side="left", padx=(0, 8))
        tk.Button(top, text="Connect All Detected", bg=SURFACE, fg=WHITE, activebackground=SURFACE_2, bd=0, font=("Segoe UI Semibold", 9), padx=14, pady=6, cursor="hand2", command=self._do_connect_all).pack(side="left")

        wrap = tk.Frame(page, bg=BG, padx=26, pady=4)
        wrap.pack(fill="both", expand=True)
        canvas = tk.Canvas(wrap, bg=BG, highlightthickness=0)
        sb = ttk.Scrollbar(wrap, orient="vertical", command=canvas.yview)
        self._scan_inner = tk.Frame(canvas, bg=BG)
        self._scan_inner.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=self._scan_inner, anchor="nw", width=740)
        canvas.configure(yscrollcommand=sb.set)
        canvas.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

        tk.Label(self._scan_inner, text="Click 'Scan Local AI Apps' to detect installed AI tools on this PC.", bg=BG, fg=MUTED, font=("Segoe UI", 9), pady=18).pack(anchor="w")
        return page

    def _grant_and_scan(self) -> None:
        if not self.cfg.file_access_granted:
            ok = messagebox.askyesno(
                "Grant Read-Only Config Access?",
                "Allow CursorFlow to check standard local config folders for installed AI apps (Antigravity, Claude, Cursor, Gemini, Ollama, etc.)?\n\nAPI keys are never read.",
            )
            if not ok:
                return
            self.cfg.file_access_granted = True
            self.cfg.onboarding_done = True
            self.cfg.save()
        self._refresh_discovery()

    def _refresh_discovery(self) -> None:
        for child in self._scan_inner.winfo_children():
            child.destroy()
        detections = scan_ai_apps()
        for det in detections:
            row = tk.Frame(self._scan_inner, bg=SURFACE, highlightbackground=BORDER, highlightthickness=1, padx=14, pady=10)
            row.pack(fill="x", pady=4)
            left = tk.Frame(row, bg=SURFACE)
            left.pack(side="left", fill="x", expand=True)
            status = "CONNECTED" if det.connected else ("FOUND" if det.installed else "NOT FOUND")
            st_col = WHITE if det.connected else (RED if det.installed else MUTED)
            tk.Label(left, text=f"{det.name}   [{status}]", bg=SURFACE, fg=st_col, font=("Segoe UI Semibold", 10)).pack(anchor="w")
            tk.Label(left, text=f"{det.note}  ·  {det.config_path}", bg=SURFACE, fg=MUTED, font=("Segoe UI", 8)).pack(anchor="w")

            if det.kind in ("plugin", "mcp-json") and (det.installed or det.id == "antigravity"):
                btn_lbl = "Reconnect" if det.connected else "Connect MCP"
                tk.Button(
                    row,
                    text=btn_lbl,
                    bg=WHITE if det.id == "antigravity" else SURFACE_2,
                    fg=BG if det.id == "antigravity" else WHITE,
                    bd=0,
                    font=("Segoe UI Semibold", 8),
                    padx=12,
                    pady=5,
                    cursor="hand2",
                    command=lambda aid=det.id: self._do_connect(aid),
                ).pack(side="right")

    def _do_connect(self, app_id: str) -> None:
        ok = messagebox.askyesno(
            "Confirm MCP Connection",
            f"Connect CursorFlow MCP to '{app_id}'?\n\nExisting JSON configs will be backed up to *.cursorflow.bak first.",
        )
        if not ok:
            return
        success, msg = connect_app_mcp(app_id)
        self._log(msg)
        if success:
            messagebox.showinfo("Connected", msg)
            if self.cfg.file_access_granted:
                self._refresh_discovery()
        else:
            messagebox.showerror("Connection Failed", msg)

    def _do_connect_all(self) -> None:
        ok = messagebox.askyesno(
            "Connect All Detected Apps?",
            "Connect CursorFlow MCP to all detected MCP-capable apps on this PC?\n\nExisting JSON configs will be backed up to *.cursorflow.bak first.",
        )
        if not ok:
            return
        results = connect_all_detected()
        lines = [f"• {name}: {msg}" for name, _ok, msg in results]
        self._log("Connect All:\n" + "\n".join(lines))
        self._refresh_discovery()
        messagebox.showinfo("Auto-Connect Complete", "\n".join(lines) if lines else "No MCP-capable apps detected.")

    def _set_mode(self, mode: str) -> None:
        if mode == "live":
            ok = messagebox.askyesno("Enable Live Mode?", "Live mode allows real actions (still protected by Safety Guard and Esc ×2).\n\nSwitch to LIVE mode?", icon="warning")
            if not ok:
                return
        self.cfg.mode = mode
        self.cfg.save()
        self.mode_badge_var.set(f"MODE: {mode.upper()}")
        for m, btn in self._mode_btns.items():
            btn.configure(bg=RED if m == mode else SURFACE, fg=WHITE if m == mode else MUTED)
        self._log(f"Switched mode -> {mode.upper()}")

    def _log(self, msg: str) -> None:
        ts = time.strftime("%H:%M:%S")
        self.log_text.insert("end", f"[{ts}] {msg}\n")
        self.log_text.see("end")

    def _quick_action(self, sample: str) -> None:
        if sample == "__demo__":
            self._log("Playing live animated cursor showcase...")
            threading.Thread(target=lambda: run_demo(self.cfg.cursor_style), daemon=True).start()
            return
        if sample == "__capsule__":
            self._log("Opening Wispr Flow–style floating Mic/Stop Capsule...")
            py = Path(sys.executable)
            pyw = py.with_name("pythonw.exe")
            launcher = str(pyw if pyw.is_file() else py)
            env = os.environ.copy()
            env["PYTHONPATH"] = str(ROOT_DIR)
            try:
                subprocess.Popen(
                    [launcher, "-m", "cursorflow.cli", "capsule"],
                    env=env,
                    cwd=str(ROOT_DIR),
                    creationflags=getattr(subprocess, "DETACHED_PROCESS", 0)
                    | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
                )
            except OSError as exc:
                self._log(f"Failed to launch capsule: {exc}")
                messagebox.showerror("Capsule Error", str(exc))
            return
        if sample == "__copy_report__":
            if self._last_report_md:
                self._copy(self._last_report_md, "Copied latest task report to clipboard.")
            else:
                messagebox.showinfo("No Report", "Run a task first to generate a report.")
            return
        self.cmd_entry.delete(0, "end")
        self.cmd_entry.insert(0, sample)
        self._dispatch_command()

    def _dispatch_command(self) -> None:
        text = self.cmd_entry.get().strip()
        if not text:
            return
        self.stop_badge_var.set("GUARD: ESC ×2 READY")

        def confirm_on_ui(verdict: Verdict, task: str) -> bool:
            done = threading.Event()
            box = {"ok": False}

            def _ask() -> None:
                box["ok"] = messagebox.askyesno(
                    f"Confirm {verdict.category.title()} Action",
                    f"{verdict.reason}\n\nRequested action:\n  {task}\n\nAllow this action?",
                    icon="warning",
                )
                done.set()

            self.root.after(0, _ask)
            done.wait()
            return box["ok"]

        def log_async(msg: str) -> None:
            self.root.after(0, lambda m=msg: self._log(m))

        def _worker() -> None:
            report = self.runner.execute(
                text,
                animate=(self.cfg.mode != "dry-run"),
                confirm_cb=confirm_on_ui,
                log_cb=log_async,
            )
            md = report.format_markdown()

            def _finish() -> None:
                self._last_report_md = md
                self._log(md)
                if report.status == "blocked":
                    messagebox.showerror("Blocked by Safety Guard", report.summary)
                elif report.status == "completed" and self._auto_copy_var.get():
                    self.root.clipboard_clear()
                    self.root.clipboard_append(md)
                    self.root.update_idletasks()
                    self._log("Report auto-copied to clipboard.")

            self.root.after(0, _finish)

        threading.Thread(target=_worker, name="cursorflow-task", daemon=True).start()

    def _build_cursors(self, parent: tk.Frame) -> tk.Frame:
        page = tk.Frame(parent, bg=BG)
        self._header(page, "Cursors", "Minimal black/white/red rounded pointers + liquid-bubble blue loading orb.")

        body = tk.Frame(page, bg=BG, padx=26, pady=18)
        body.pack(fill="both", expand=True)

        top = tk.Frame(body, bg=BG)
        top.pack(fill="x", pady=(0, 14))
        tk.Label(top, text="Pointer Style", bg=BG, fg=MUTED, font=("Segoe UI Semibold", 9)).pack(side="left", padx=(0, 10))
        self._style_btns: dict[str, tk.Button] = {}
        for st in STYLES:
            btn = tk.Button(top, text=st.replace("-", " ").title(), bg=RED if self.cfg.cursor_style == st else SURFACE, fg=WHITE if self.cfg.cursor_style == st else MUTED, bd=0, font=("Segoe UI Semibold", 8), padx=12, pady=5, cursor="hand2", command=lambda s=st: self._select_style(s))
            btn.pack(side="left", padx=(0, 6))
            self._style_btns[st] = btn
        tk.Button(top, text="Play Live Demo on Screen", bg=WHITE, fg=BG, bd=0, font=("Segoe UI Semibold", 9), padx=14, pady=5, cursor="hand2", command=lambda: threading.Thread(target=lambda: run_demo(self.cfg.cursor_style), daemon=True).start()).pack(side="right")

        grid = tk.Frame(body, bg=BG)
        grid.pack(fill="both", expand=True)
        previews = [
            ("LOADING", "loading", "apple-black", None, 0.2),
            ("READY", "pointer", "apple-black", None, 0.0),
            ("WHITE", "pointer", "stealth-white", None, 0.0),
            ("CRIMSON", "pointer", "crimson-edge", None, 0.0),
            ("CLICK", "click", "apple-black", 0.35, 0.35),
            ("DRAG", "drag", "apple-black", None, 0.25),
            ("SCROLL UP", "scroll_up", "apple-black", None, 0.35),
            ("TYPING", "type", "apple-black", None, 0.2),
            ("CONFIRM", "confirm", "apple-black", 0.3, 0.3),
        ]
        for idx, (lbl, act, st, pulse, phase) in enumerate(previews):
            raw = render_cursor_sprite(label=lbl, action=act, style=st, pulse_progress=pulse, anim_phase=phase)
            photo = _bgra_to_photo(raw, scale=0.82)
            self._photos.append(photo)
            card = tk.Frame(grid, bg=SURFACE, highlightbackground=BORDER, highlightthickness=1, padx=8, pady=8)
            card.grid(row=idx // 3, column=idx % 3, padx=6, pady=6, sticky="nsew")
            tk.Label(card, image=photo, bg=SURFACE).pack()
            grid.columnconfigure(idx % 3, weight=1)
        return page

    def _select_style(self, style: str) -> None:
        self.cfg.cursor_style = style
        self.cfg.save()
        for s, btn in self._style_btns.items():
            btn.configure(bg=RED if s == style else SURFACE, fg=WHITE if s == style else MUTED)
        self._log(f"Selected cursor style -> {style}")

    def _build_connect(self, parent: tk.Frame) -> tk.Frame:
        page = tk.Frame(parent, bg=BG)
        self._header(page, "All 20 AI Apps & Providers", "Manual copyable MCP snippets and provider key status.")

        body = tk.Frame(page, bg=BG, padx=26, pady=14)
        body.pack(fill="both", expand=True)
        canvas = tk.Canvas(body, bg=BG, highlightthickness=0)
        sb = ttk.Scrollbar(body, orient="vertical", command=canvas.yview)
        inner = tk.Frame(canvas, bg=BG)
        inner.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=inner, anchor="nw", width=740)
        canvas.configure(yscrollcommand=sb.set)
        canvas.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

        for c in CONNECTORS:
            row = tk.Frame(inner, bg=SURFACE, highlightbackground=BORDER, highlightthickness=1, padx=14, pady=10)
            row.pack(fill="x", pady=4)
            left = tk.Frame(row, bg=SURFACE)
            left.pack(side="left", fill="x", expand=True)
            tag = "FREE TIER" if c.free_tier else c.kind.upper()
            tk.Label(left, text=f"{c.name}", bg=SURFACE, fg=WHITE, font=("Segoe UI Semibold", 10)).pack(anchor="w")
            tk.Label(left, text=f"[{tag}]  {c.description}", bg=SURFACE, fg=MUTED, font=("Segoe UI", 8)).pack(anchor="w")
            if c.kind == "ide-agent":
                cmd = claude_code_command() if c.id == "claude-code" else mcp_snippet(c.id)
                tk.Button(row, text="Copy Config", bg=WHITE, fg=BG, bd=0, font=("Segoe UI Semibold", 8), padx=12, pady=5, cursor="hand2", command=lambda s=cmd, n=c.name: self._copy(s, f"Copied MCP config for {n}")).pack(side="right")
            else:
                has_key = self.cfg.has_api_key(c.id)
                tk.Label(row, text="READY" if has_key else (c.env_key or "LOCAL"), bg=SURFACE_2, fg=WHITE if has_key else RED, font=("Segoe UI Semibold", 8), padx=10, pady=4).pack(side="right")
        return page

    def _copy(self, text: str, note: str) -> None:
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.root.update_idletasks()
        self._log(note)
        messagebox.showinfo("Copied", note)

    def _build_safety(self, parent: tk.Frame) -> tk.Frame:
        page = tk.Frame(parent, bg=BG)
        self._header(page, "Safety Guard", "Prevents accidental deletes, payments, external sends, and untrusted links.")
        body = tk.Frame(page, bg=BG, padx=26, pady=18)
        body.pack(fill="both", expand=True)
        items = [
            ("require_confirm_payment", "Ask confirmation before any payment, checkout, or transfer"),
            ("require_confirm_delete", "Ask confirmation before any delete, remove, or format action"),
            ("require_confirm_send", "Ask confirmation before sending emails, messages, or public posts"),
            ("require_confirm_credentials", "Ask confirmation before touching passwords, OTPs, or API keys"),
            ("block_untrusted_links", "Block dangerous URL schemes and raw executable/admin links"),
        ]
        self._safety_vars: dict[str, tk.BooleanVar] = {}
        for attr, desc in items:
            var = tk.BooleanVar(value=bool(getattr(self.cfg, attr)))
            self._safety_vars[attr] = var
            tk.Checkbutton(body, text=f"  {desc}", variable=var, bg=BG, fg=WHITE, selectcolor=SURFACE_2, activebackground=BG, activeforeground=WHITE, font=("Segoe UI", 10), anchor="w", command=self._save_safety).pack(fill="x", pady=6)
        return page

    def _save_safety(self) -> None:
        for attr, var in self._safety_vars.items():
            setattr(self.cfg, attr, bool(var.get()))
        self.cfg.save()
        self._log("Safety Guard preferences saved.")

    def _build_settings(self, parent: tk.Frame) -> tk.Frame:
        page = tk.Frame(parent, bg=BG)
        self._header(page, "API Connector & Settings", "Connect any free or paid LLM API gateway (keys stay in Windows User Env — never saved to Git).")
        body = tk.Frame(page, bg=BG, padx=26, pady=16)
        body.pack(fill="both", expand=True)

        # Quick provider preset chips
        tk.Label(body, text="QUICK PRESETS", bg=BG, fg=MUTED, font=("Segoe UI Semibold", 8)).pack(anchor="w", pady=(0, 4))
        presets = tk.Frame(body, bg=BG)
        presets.pack(fill="x", pady=(0, 10))
        for label, prov, model, url in (
            ("FreeLLMAPI (Local)", "custom", "auto", "http://127.0.0.1:31415/v1"),
            ("Gemini", "gemini", "gemini-2.5-flash", "https://generativelanguage.googleapis.com/v1beta/openai"),
            ("OpenRouter Free", "openrouter", "openrouter/auto", "https://openrouter.ai/api/v1"),
            ("Groq Fast", "groq", "llama-3.3-70b-versatile", "https://api.groq.com/openai/v1"),
            ("OpenAI", "openai", "gpt-4.1-mini", "https://api.openai.com/v1"),
            ("Ollama Local", "ollama", "llama3.2", "http://127.0.0.1:11434/v1"),
        ):
            tk.Button(
                presets,
                text=label,
                bg=SURFACE,
                fg=WHITE,
                activebackground=SURFACE_2,
                bd=0,
                font=("Segoe UI Semibold", 8),
                padx=10,
                pady=5,
                cursor="hand2",
                command=lambda p=prov, m=model, u=url: self._apply_preset(p, m, u),
            ).pack(side="left", padx=(0, 6))

        def row(label_text: str, default: str, *, show: str = "") -> tk.Entry:
            tk.Label(body, text=label_text, bg=BG, fg=MUTED, font=("Segoe UI Semibold", 9)).pack(anchor="w", pady=(8, 3))
            e = tk.Entry(body, bg=SURFACE, fg=WHITE, insertbackground=RED, relief="flat", highlightbackground=BORDER, highlightthickness=1, font=("Segoe UI", 10), show=show)
            e.pack(fill="x", ipady=5)
            e.insert(0, default)
            return e

        self._prov_e = row("Provider ID (gemini, openrouter, groq, openai, anthropic, ollama, custom)", self.cfg.provider)
        self._model_e = row("Model Name", self.cfg.model)
        self._url_e = row("Gateway Base URL (OpenAI-compatible /v1)", self.cfg.custom_base_url)
        key_hint = self.cfg.env_key_name(self.cfg.provider) or "CURSORFLOW_API_KEY"
        key_status = "key set in env" if self.cfg.has_api_key(self.cfg.provider) else "missing"
        self._key_e = row(f"API Key (stored safely in {key_hint} — currently {key_status})", "", show="•")

        btn_row = tk.Frame(body, bg=BG)
        btn_row.pack(fill="x", pady=(16, 8))
        tk.Button(btn_row, text="Save & Connect API", bg=RED, fg=WHITE, activebackground=RED_DARK, bd=0, font=("Segoe UI Semibold", 9), padx=18, pady=7, cursor="hand2", command=self._save_settings).pack(side="left", padx=(0, 8))
        tk.Button(btn_row, text="Test Connection (ms)", bg=WHITE, fg=BG, bd=0, font=("Segoe UI Semibold", 9), padx=16, pady=7, cursor="hand2", command=self._test_api).pack(side="left")

        self._api_status_var = tk.StringVar(value=f"Status: {key_hint} is {key_status}.")
        tk.Label(body, textvariable=self._api_status_var, bg=BG, fg=MUTED, font=("Consolas", 9), anchor="w", wraplength=700, justify="left").pack(anchor="w", pady=(8, 0))
        return page

    def _apply_preset(self, prov: str, model: str, url: str) -> None:
        self._prov_e.delete(0, "end")
        self._prov_e.insert(0, prov)
        self._model_e.delete(0, "end")
        self._model_e.insert(0, model)
        self._url_e.delete(0, "end")
        self._url_e.insert(0, url)
        self._api_status_var.set(f"Preset loaded: {prov} / {model}. Paste your key if needed, then Save & Test.")

    def _save_settings(self) -> None:
        self.cfg.provider = self._prov_e.get().strip() or "gemini"
        self.cfg.model = self._model_e.get().strip() or "gemini-2.5-flash"
        self.cfg.custom_base_url = self._url_e.get().strip()
        self.cfg.save()
        new_key = self._key_e.get().strip()
        if new_key:
            env_name = self.cfg.env_key_name(self.cfg.provider) or "CURSORFLOW_API_KEY"
            saved_env = set_user_env_key(env_name, new_key)
            self._key_e.delete(0, "end")
            note = f"Saved key to {env_name}." if saved_env else f"Could not save {env_name}."
        else:
            note = "Settings saved."
        self._api_status_var.set(note)
        self._log(f"Saved settings: provider={self.cfg.provider}, model={self.cfg.model} ({note})")
        messagebox.showinfo("Saved", f"CursorFlow settings saved.\n{note}")

    def _test_api(self) -> None:
        self.cfg.provider = self._prov_e.get().strip() or "gemini"
        self.cfg.model = self._model_e.get().strip() or "gemini-2.5-flash"
        self.cfg.custom_base_url = self._url_e.get().strip()
        new_key = self._key_e.get().strip()
        if new_key:
            env_name = self.cfg.env_key_name(self.cfg.provider) or "CURSORFLOW_API_KEY"
            set_user_env_key(env_name, new_key)
            self._key_e.delete(0, "end")
        self._api_status_var.set("Testing connection...")

        def _ping() -> None:
            ok, msg, _ms = test_gateway(self.cfg)
            self.root.after(0, lambda: self._api_status_var.set(("OK — " if ok else "ERROR — ") + msg))
            self.root.after(0, lambda: self._log("API Test: " + msg))

        threading.Thread(target=_ping, daemon=True).start()

    def run(self) -> int:
        self.root.mainloop()
        return 0


def launch_app() -> int:
    return CursorFlowApp().run()
