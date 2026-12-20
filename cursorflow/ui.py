"""Clean, minimalist monochrome (black / white / signal-red) CursorFlow desktop app."""

from __future__ import annotations

import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from PIL import Image, ImageTk

from .config import CursorFlowConfig
from .connectors import CONNECTORS, claude_code_command, mcp_snippet
from .cursor import CANVAS_H, CANVAS_W, STYLES, CursorOverlay, render_cursor_sprite, run_demo
from .safety import evaluate_action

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
BLUE_DOT = "#3B82F6"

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
        self.root = tk.Tk()
        self.root.title("CursorFlow")
        self.root.configure(bg=BG)
        self.root.geometry("980x640")
        self.root.minsize(820, 540)
        if ICON_ICO.is_file():
            try:
                self.root.iconbitmap(str(ICON_ICO))
            except tk.TclError:
                pass

        self._photos: list[ImageTk.PhotoImage] = []
        self._active_tab = "studio"
        self._nav_buttons: dict[str, tk.Button] = {}
        self._pages: dict[str, tk.Frame] = {}
        self._overlay: CursorOverlay | None = None

        self._build_layout()
        self._show_tab("studio")

    def _build_layout(self) -> None:
        # Left Sidebar
        side = tk.Frame(self.root, bg=SIDEBAR, width=210, highlightbackground=BORDER, highlightthickness=1)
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
            ("cursors", "Cursors"),
            ("connect", "Connect (20)"),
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

        # Bottom mode badge in sidebar
        foot = tk.Frame(side, bg=SIDEBAR, padx=16, pady=14)
        foot.pack(side="bottom", fill="x")
        tk.Frame(foot, bg=BORDER, height=1).pack(fill="x", pady=(0, 10))
        self.mode_badge_var = tk.StringVar(value=f"MODE: {self.cfg.mode.upper()}")
        tk.Label(foot, textvariable=self.mode_badge_var, bg=RED_SOFT, fg=RED, font=("Segoe UI Semibold", 8), padx=8, pady=4).pack(fill="x")
        tk.Label(foot, text="Esc ×2 stops any action", bg=SIDEBAR, fg=MUTED, font=("Segoe UI", 8), pady=6).pack(anchor="w")

        # Main Content Area
        self.content = tk.Frame(self.root, bg=BG)
        self.content.pack(side="left", fill="both", expand=True)

        self._pages["studio"] = self._build_studio(self.content)
        self._pages["cursors"] = self._build_cursors(self.content)
        self._pages["connect"] = self._build_connect(self.content)
        self._pages["safety"] = self._build_safety(self.content)
        self._pages["settings"] = self._build_settings(self.content)

    def _show_tab(self, key: str) -> None:
        self._active_tab = key
        for k, frame in self._pages.items():
            frame.pack_forget()
        self._pages[key].pack(fill="both", expand=True)
        for k, btn in self._nav_buttons.items():
            if k == key:
                btn.configure(bg=SURFACE_2, fg=WHITE, font=("Segoe UI Semibold", 10))
            else:
                btn.configure(bg=SIDEBAR, fg=MUTED, font=("Segoe UI", 10))

    def _header(self, parent: tk.Frame, title: str, subtitle: str) -> None:
        hdr = tk.Frame(parent, bg=BG, padx=26, pady=18)
        hdr.pack(fill="x")
        tk.Label(hdr, text=title, bg=BG, fg=WHITE, font=("Segoe UI Semibold", 16)).pack(anchor="w")
        tk.Label(hdr, text=subtitle, bg=BG, fg=MUTED, font=("Segoe UI", 9)).pack(anchor="w", pady=(2, 0))
        tk.Frame(parent, bg=BORDER, height=1).pack(fill="x", padx=26)

    def _build_studio(self, parent: tk.Frame) -> tk.Frame:
        page = tk.Frame(parent, bg=BG)
        self._header(page, "Studio", "Fast, safety-gated command bar. Defaults to dry-run so nothing clicks by mistake.")

        body = tk.Frame(page, bg=BG, padx=26, pady=18)
        body.pack(fill="both", expand=True)

        # Mode selector row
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

        # Command composer
        comp = tk.Frame(body, bg=SURFACE, padx=12, pady=10, highlightbackground=BORDER, highlightthickness=1)
        comp.pack(fill="x", pady=(0, 12))
        self.cmd_entry = tk.Entry(comp, bg=SURFACE, fg=WHITE, insertbackground=RED, relief="flat", font=("Segoe UI", 11))
        self.cmd_entry.pack(side="left", fill="x", expand=True, padx=(4, 10))
        self.cmd_entry.insert(0, "scroll down")
        self.cmd_entry.bind("<Return>", lambda _e: self._dispatch_command())

        tk.Button(
            comp,
            text="Run",
            bg=RED,
            fg=WHITE,
            activebackground=RED_DARK,
            activeforeground=WHITE,
            bd=0,
            font=("Segoe UI Semibold", 9),
            padx=18,
            pady=6,
            cursor="hand2",
            command=self._dispatch_command,
        ).pack(side="right")

        # Quick test buttons
        qrow = tk.Frame(body, bg=BG)
        qrow.pack(fill="x", pady=(0, 16))
        for label, sample in (
            ("Demo Cursor Flow", "__demo__"),
            ("Test Scroll", "scroll down"),
            ("Test Payment Guard", "click pay now checkout"),
            ("Test Delete Guard", "delete old project folder"),
            ("Test Bad Link Block", "open javascript:alert(1)"),
        ):
            tk.Button(
                qrow,
                text=label,
                bg=SURFACE,
                fg=WHITE,
                activebackground=SURFACE_2,
                activeforeground=WHITE,
                bd=0,
                font=("Segoe UI", 8),
                padx=10,
                pady=5,
                cursor="hand2",
                command=lambda s=sample: self._quick_action(s),
            ).pack(side="left", padx=(0, 6))

        # Activity log
        tk.Label(body, text="ACTIVITY LOG", bg=BG, fg=MUTED, font=("Segoe UI Semibold", 8)).pack(anchor="w", pady=(4, 6))
        log_wrap = tk.Frame(body, bg=SURFACE, highlightbackground=BORDER, highlightthickness=1)
        log_wrap.pack(fill="both", expand=True)
        self.log_text = tk.Text(log_wrap, bg=SURFACE, fg=WHITE, insertbackground=RED, relief="flat", font=("Consolas", 9), padx=12, pady=10, wrap="word")
        self.log_text.pack(fill="both", expand=True)
        self._log("Ready. Mode is set to dry-run. Safety Guard active (delete, payment, send, credentials, bad links).")
        return page

    def _set_mode(self, mode: str) -> None:
        if mode == "live":
            ok = messagebox.askyesno(
                "Enable Live Mode?",
                "Live mode allows CursorFlow to send real input actions (still protected by Safety Guard).\n\nSwitch to LIVE mode?",
                icon="warning",
            )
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
            self._log("Launching live animated cursor showcase (Liquid Blue Bubble + Black Rounded Pointer)...")
            threading.Thread(target=lambda: run_demo(self.cfg.cursor_style), daemon=True).start()
            return
        self.cmd_entry.delete(0, "end")
        self.cmd_entry.insert(0, sample)
        self._dispatch_command()

    def _dispatch_command(self) -> None:
        text = self.cmd_entry.get().strip()
        if not text:
            return
        t0 = time.perf_counter()
        v = evaluate_action(text, self.cfg)
        ms = (time.perf_counter() - t0) * 1000
        if v.decision == "block":
            self._log(f"BLOCKED ({v.category}, {ms:.2f} ms): {v.reason}")
            messagebox.showerror("Blocked by Safety Guard", f"{v.reason}\n\nAction: {text}")
            return
        if v.decision == "confirm":
            self._log(f"CONFIRM REQUIRED ({v.category}, {ms:.2f} ms): {text}")
            allow = messagebox.askyesno(
                f"Confirm {v.category.title()} Action",
                f"{v.reason}\n\nRequested action:\n  {text}\n\nAllow this action?",
                icon="warning",
            )
            if not allow:
                self._log(f"CANCELLED by user ({v.category}): {text}")
                return
            self._log(f"USER ALLOWED ({v.category}): {text}")
        self._log(f"[{self.cfg.mode.upper()}] {ms:.2f} ms -> {text}")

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
            btn = tk.Button(
                top,
                text=st.replace("-", " ").title(),
                bg=RED if self.cfg.cursor_style == st else SURFACE,
                fg=WHITE if self.cfg.cursor_style == st else MUTED,
                bd=0,
                font=("Segoe UI Semibold", 8),
                padx=12,
                pady=5,
                cursor="hand2",
                command=lambda s=st: self._select_style(s),
            )
            btn.pack(side="left", padx=(0, 6))
            self._style_btns[st] = btn

        tk.Button(
            top,
            text="Play Live Demo on Screen",
            bg=WHITE,
            fg=BG,
            bd=0,
            font=("Segoe UI Semibold", 9),
            padx=14,
            pady=5,
            cursor="hand2",
            command=lambda: threading.Thread(target=lambda: run_demo(self.cfg.cursor_style), daemon=True).start(),
        ).pack(side="right")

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
        self._header(page, "Connect (20 AI Apps & Providers)", "Copy ready-to-paste MCP configs for Antigravity, Claude, Cursor, Gemini, OpenRouter, Ollama, and more.")

        body = tk.Frame(page, bg=BG, padx=26, pady=14)
        body.pack(fill="both", expand=True)

        canvas = tk.Canvas(body, bg=BG, highlightthickness=0)
        sb = ttk.Scrollbar(body, orient="vertical", command=canvas.yview)
        inner = tk.Frame(canvas, bg=BG)
        inner.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=inner, anchor="nw", width=690)
        canvas.configure(yscrollcommand=sb.set)
        canvas.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

        for c in CONNECTORS:
            row = tk.Frame(inner, bg=SURFACE, highlightbackground=BORDER, highlightthickness=1, padx=14, pady=10)
            row.pack(fill="x", pady=4)
            left = tk.Frame(row, bg=SURFACE)
            left.pack(side="left", fill="x", expand=True)
            tag = "FREE TIER" if c.free_tier else c.kind.upper()
            tk.Label(left, text=f"{c.name}  ", bg=SURFACE, fg=WHITE, font=("Segoe UI Semibold", 10)).pack(anchor="w")
            tk.Label(left, text=f"[{tag}]  {c.description}", bg=SURFACE, fg=MUTED, font=("Segoe UI", 8)).pack(anchor="w")

            if c.kind == "ide-agent":
                cmd = claude_code_command() if c.id == "claude-code" else mcp_snippet(c.id)
                tk.Button(
                    row,
                    text="Copy Config",
                    bg=WHITE,
                    fg=BG,
                    bd=0,
                    font=("Segoe UI Semibold", 8),
                    padx=12,
                    pady=5,
                    cursor="hand2",
                    command=lambda s=cmd, n=c.name: self._copy(s, f"Copied MCP config for {n}"),
                ).pack(side="right")
            else:
                has_key = self.cfg.has_api_key(c.id)
                status_txt = "READY" if has_key else (c.env_key or "LOCAL")
                fg_col = WHITE if has_key else RED
                tk.Label(row, text=status_txt, bg=SURFACE_2, fg=fg_col, font=("Segoe UI Semibold", 8), padx=10, pady=4).pack(side="right")
        return page

    def _copy(self, text: str, note: str) -> None:
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.root.update_idletasks()
        self._log(note)
        messagebox.showinfo("Copied", note)

    def _build_safety(self, parent: tk.Frame) -> tk.Frame:
        page = tk.Frame(parent, bg=BG)
        self._header(page, "Safety Guard", "Protects against accidental deletes, payments, external sends, and bad links.")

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
            cb = tk.Checkbutton(
                body,
                text=f"  {desc}",
                variable=var,
                bg=BG,
                fg=WHITE,
                selectcolor=SURFACE_2,
                activebackground=BG,
                activeforeground=WHITE,
                font=("Segoe UI", 10),
                anchor="w",
                command=self._save_safety,
            )
            cb.pack(fill="x", pady=6)
        return page

    def _save_safety(self) -> None:
        for attr, var in self._safety_vars.items():
            setattr(self.cfg, attr, bool(var.get()))
        self.cfg.save()
        self._log("Safety Guard preferences saved.")

    def _build_settings(self, parent: tk.Frame) -> tk.Frame:
        page = tk.Frame(parent, bg=BG)
        self._header(page, "Settings", "Choose your default provider, model, or custom OpenAI-compatible gateway.")

        body = tk.Frame(page, bg=BG, padx=26, pady=18)
        body.pack(fill="both", expand=True)

        def row(label_text: str, default: str) -> tk.Entry:
            tk.Label(body, text=label_text, bg=BG, fg=MUTED, font=("Segoe UI Semibold", 9)).pack(anchor="w", pady=(8, 3))
            e = tk.Entry(body, bg=SURFACE, fg=WHITE, insertbackground=RED, relief="flat", highlightbackground=BORDER, highlightthickness=1, font=("Segoe UI", 10))
            e.pack(fill="x", ipady=5)
            e.insert(0, default)
            return e

        self._prov_e = row("Default Provider (gemini, openai, anthropic, openrouter, groq, deepseek, mistral, ollama, lmstudio, custom)", self.cfg.provider)
        self._model_e = row("Default Model", self.cfg.model)
        self._url_e = row("Custom Gateway Base URL (optional, e.g. http://localhost:11434/v1)", self.cfg.custom_base_url)

        tk.Label(
            body,
            text="API keys are read securely from your Windows environment variables (e.g. GEMINI_API_KEY, OPENAI_API_KEY, ANTHROPIC_API_KEY, OPENROUTER_API_KEY). Nothing secret is written to disk.",
            bg=BG,
            fg=MUTED,
            font=("Segoe UI", 8),
            wraplength=640,
            justify="left",
        ).pack(anchor="w", pady=(14, 12))

        tk.Button(
            body,
            text="Save Settings",
            bg=RED,
            fg=WHITE,
            activebackground=RED_DARK,
            bd=0,
            font=("Segoe UI Semibold", 9),
            padx=18,
            pady=7,
            cursor="hand2",
            command=self._save_settings,
        ).pack(anchor="w")
        return page

    def _save_settings(self) -> None:
        self.cfg.provider = self._prov_e.get().strip() or "gemini"
        self.cfg.model = self._model_e.get().strip() or "gemini-2.5-flash"
        self.cfg.custom_base_url = self._url_e.get().strip()
        self.cfg.save()
        self._log(f"Saved settings: provider={self.cfg.provider}, model={self.cfg.model}")
        messagebox.showinfo("Saved", "CursorFlow settings saved.")

    def run(self) -> int:
        self.root.mainloop()
        return 0


def launch_app() -> int:
    return CursorFlowApp().run()
