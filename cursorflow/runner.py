"""CursorFlow task runner with instant site/app actions, custom LLM gateway, Safety Guard, and report-back."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable
from urllib.parse import quote_plus

from .config import CursorFlowConfig
from .connectors import get_connector
from .cursor import CursorOverlay
from .safety import Verdict, evaluate_action

_OPEN_CMD_RE = re.compile(
    r"^(?:open|launch|start|go\s+to|visit)\s+(.+?)(?:\s+from\s+(?:my\s+)?(?:desktop|pc|computer))?\s*$",
    re.I,
)
_SEARCH_CMD_RE = re.compile(r"^(?:search(?:\s+for|\s+google\s+for)?|google)\s+(.+)$", re.I)

KNOWN_SITES = {
    "google": "https://www.google.com",
    "youtube": "https://www.youtube.com",
    "github": "https://github.com",
    "chatgpt": "https://chatgpt.com",
    "claude": "https://claude.ai",
    "gemini": "https://gemini.google.com",
    "gmail": "https://mail.google.com",
    "reddit": "https://www.reddit.com",
    "maps": "https://maps.google.com",
    "drive": "https://drive.google.com",
    "openrouter": "https://openrouter.ai",
}

# Common Windows desktop apps mapped to executable name or known path.
KNOWN_APPS = {
    "chrome": r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    "google chrome": r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    "firefox": r"C:\Program Files\Mozilla Firefox\firefox.exe",
    "microsoft edge": r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    "edge": r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
    "calc": "calc.exe",
    "cmd": "cmd.exe",
    "command prompt": "cmd.exe",
    "powershell": "powershell.exe",
    "explorer": "explorer.exe",
    "file explorer": "explorer.exe",
    "paint": "mspaint.exe",
    "task manager": "taskmgr.exe",
    "taskmgr": "taskmgr.exe",
    "vs code": r"%LOCALAPPDATA%\Programs\Microsoft VS Code\Code.exe",
    "vscode": r"%LOCALAPPDATA%\Programs\Microsoft VS Code\Code.exe",
    "cursor": r"%LOCALAPPDATA%\Programs\cursor\Cursor.exe",
    "claude desktop": r"%LOCALAPPDATA%\Programs\Claude\claude.exe",
}


def _find_app_exe(app_name: str) -> str | None:
    """Locate an executable only in KNOWN_APPS or PATH (never blind-runs arbitrary strings)."""
    low = app_name.strip().strip(" .\"'").lower()
    if not low or low in KNOWN_SITES:
        return None
    direct = KNOWN_APPS.get(low)
    if direct:
        expanded = os.path.expandvars(direct)
        if Path(expanded).is_file():
            return expanded
        found = shutil.which(expanded)
        if found:
            return found
    return None


@dataclass
class TaskReport:
    task: str
    mode: str
    status: str  # "completed" | "blocked" | "cancelled" | "stopped"
    duration_ms: float
    verdict: Verdict
    steps: list[str] = field(default_factory=list)
    summary: str = ""

    def format_markdown(self) -> str:
        lines = [
            "### CursorFlow Task Report",
            f"- **Task:** `{self.task}`",
            f"- **Mode:** `{self.mode}`",
            f"- **Status:** **{self.status.upper()}** ({self.duration_ms:.1f} ms)",
            f"- **Safety:** `{self.verdict.decision}` ({self.verdict.category}) — {self.verdict.reason}",
        ]
        if self.steps:
            lines.append("- **Steps:**")
            for s in self.steps:
                lines.append(f"  - {s}")
        if self.summary:
            lines.append(f"- **Summary:** {self.summary}")
        return "\n".join(lines)


def _call_gateway(cfg: CursorFlowConfig, task: str) -> str | None:
    """Call configured OpenAI-compatible gateway (or provider) if key & URL are available."""
    conn = get_connector(cfg.provider)
    base_url = (cfg.custom_base_url or (conn.base_url if conn else "") or "").rstrip("/")
    api_key = cfg.get_api_key(cfg.provider) or cfg.get_api_key("custom")
    if not base_url:
        return None
    if not api_key and cfg.provider not in ("ollama", "lmstudio"):
        return None

    url = f"{base_url}/chat/completions"
    payload = {
        "model": cfg.model,
        "messages": [
            {
                "role": "system",
                "content": "You are CursorFlow, a concise desktop assistant. Reply in 1-2 short sentences with the exact action or answer.",
            },
            {"role": "user", "content": task},
        ],
        "max_tokens": 180,
        "temperature": 0.2,
    }
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            choices = data.get("choices") or []
            if choices:
                return (choices[0].get("message") or {}).get("content") or None
    except (urllib.error.URLError, TimeoutError, ValueError, KeyError):
        return None
    return None


def _resolve_url(target: str) -> str:
    clean = target.strip().strip("\"' .")
    low = clean.lower()
    if low in KNOWN_SITES:
        return KNOWN_SITES[low]
    if low.startswith(("http://", "https://")):
        return clean
    if "." in low and " " not in low:
        return f"https://{clean}"
    return f"https://www.google.com/search?q={quote_plus(clean)}"


class TaskRunner:
    def __init__(self, cfg: CursorFlowConfig) -> None:
        self.cfg = cfg
        self.stop_event = threading.Event()
        self._reports: list[TaskReport] = []

    def emergency_stop(self) -> None:
        self.stop_event.set()

    def clear_stop(self) -> None:
        self.stop_event.clear()

    @property
    def reports(self) -> list[TaskReport]:
        return list(self._reports)

    def execute(
        self,
        task: str,
        *,
        animate: bool = True,
        confirm_cb: Callable[[Verdict, str], bool] | None = None,
        log_cb: Callable[[str], None] | None = None,
    ) -> TaskReport:
        t0 = time.perf_counter()
        self.clear_stop()
        steps: list[str] = []

        def emit(msg: str) -> None:
            steps.append(msg)
            if log_cb:
                log_cb(msg)

        verdict = evaluate_action(task, self.cfg)
        emit(f"Safety check: {verdict.decision} ({verdict.category})")

        if verdict.decision == "block":
            report = TaskReport(
                task=task,
                mode=self.cfg.mode,
                status="blocked",
                duration_ms=(time.perf_counter() - t0) * 1000,
                verdict=verdict,
                steps=steps,
                summary=verdict.reason,
            )
            self._reports.append(report)
            return report

        if verdict.decision == "confirm":
            allowed = confirm_cb(verdict, task) if confirm_cb else False
            if not allowed:
                emit("User cancelled action at Safety Guard prompt.")
                report = TaskReport(
                    task=task,
                    mode=self.cfg.mode,
                    status="cancelled",
                    duration_ms=(time.perf_counter() - t0) * 1000,
                    verdict=verdict,
                    steps=steps,
                    summary="Cancelled by user before execution.",
                )
                self._reports.append(report)
                return report
            emit("User approved action.")

        overlay: CursorOverlay | None = CursorOverlay(style=self.cfg.cursor_style) if animate else None
        action_summary = ""
        try:
            if overlay:
                overlay.move_to(640, 320, label="LOADING", action="loading", animate=False)
            if self._wait(0.14):
                return self._stopped(task, t0, verdict, steps)

            clean_task = task.strip()
            m_search = _SEARCH_CMD_RE.match(clean_task)
            m_open = _OPEN_CMD_RE.match(clean_task)

            if m_search:
                query = m_search.group(1).strip().strip("\"'")
                url = f"https://www.google.com/search?q={quote_plus(query)}"
                if self.cfg.mode != "dry-run":
                    webbrowser.open(url)
                    action_summary = f"Searched {url}"
                else:
                    action_summary = f"[dry-run] Would search {url}"
                emit(action_summary)
            elif m_open:
                target = m_open.group(1).strip().strip("\"'")
                # Check known desktop apps first (never shadows KNOWN_SITES like google/youtube)
                exe_path = _find_app_exe(target)
                if exe_path is not None:
                    if self.cfg.mode != "dry-run":
                        try:
                            subprocess.Popen(
                                [exe_path],
                                stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL,
                                creationflags=getattr(subprocess, "DETACHED_PROCESS", 0)
                                | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
                            )
                            action_summary = f"Opened app {target}"
                        except OSError as exc:
                            action_summary = f"Failed to open {target}: {exc}"
                    else:
                        action_summary = f"[dry-run] Would open app {target}"
                else:
                    url = _resolve_url(target)
                    if self.cfg.mode != "dry-run":
                        webbrowser.open(url)
                        action_summary = f"Opened {url}"
                    else:
                        action_summary = f"[dry-run] Would open {url}"
                emit(action_summary)
            else:
                reply = _call_gateway(self.cfg, clean_task)
                if reply:
                    action_summary = reply.strip()
                    emit(f"Gateway ({self.cfg.provider}/{self.cfg.model}): {action_summary}")
                else:
                    action_summary = f"Planned '{clean_task}' in {self.cfg.mode} mode."
                    emit(action_summary)

            if overlay:
                overlay.pulse("done", "DONE")
                self._wait(0.28)
        finally:
            if overlay:
                overlay.close()

        emit("Report generated")
        report = TaskReport(
            task=task,
            mode=self.cfg.mode,
            status="completed",
            duration_ms=(time.perf_counter() - t0) * 1000,
            verdict=verdict,
            steps=steps,
            summary=action_summary,
        )
        self._reports.append(report)
        return report

    def _wait(self, duration_s: float) -> bool:
        return self.stop_event.wait(timeout=duration_s)

    def _stopped(self, task: str, t0: float, verdict: Verdict, steps: list[str]) -> TaskReport:
        steps.append("Emergency stop triggered (Esc ×2).")
        report = TaskReport(
            task=task,
            mode=self.cfg.mode,
            status="stopped",
            duration_ms=(time.perf_counter() - t0) * 1000,
            verdict=verdict,
            steps=steps,
            summary="Stopped immediately via Double-Escape emergency stop.",
        )
        self._reports.append(report)
        return report
