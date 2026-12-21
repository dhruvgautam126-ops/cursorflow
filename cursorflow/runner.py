"""CursorFlow task runner with instant actions, custom LLM gateway, Safety Guard, and report-back."""

from __future__ import annotations

import json
import re
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from dataclasses import dataclass, field
from typing import Callable

from .config import CursorFlowConfig
from .connectors import get_connector
from .cursor import CursorOverlay
from .safety import Verdict, evaluate_action

_OPEN_SITE_RE = re.compile(r"^(?:open|go\s+to|visit|search)\s+(.+)$", re.I)

KNOWN_SITES = {
    "google": "https://www.google.com",
    "youtube": "https://www.youtube.com",
    "github": "https://github.com",
    "chatgpt": "https://chatgpt.com",
    "claude": "https://claude.ai",
    "gemini": "https://gemini.google.com",
    "gmail": "https://mail.google.com",
    "reddit": "https://www.reddit.com",
}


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

            # 1. Instant local URL / site open
            m_open = _OPEN_SITE_RE.match(task.strip())
            if m_open:
                target = m_open.group(1).strip().strip("\"'")
                low = target.lower()
                url = KNOWN_SITES.get(low)
                if not url:
                    if low.startswith(("http://", "https://")):
                        url = target
                    elif "." in low and " " not in low:
                        url = f"https://{target}"
                    else:
                        from urllib.parse import quote_plus

                        url = f"https://www.google.com/search?q={quote_plus(target)}"
                if self.cfg.mode != "dry-run":
                    webbrowser.open(url)
                    action_summary = f"Opened {url}"
                else:
                    action_summary = f"[dry-run] Would open {url}"
                emit(action_summary)
            else:
                # 2. Try configured LLM gateway / provider
                reply = _call_gateway(self.cfg, task)
                if reply:
                    action_summary = reply.strip()
                    emit(f"Gateway ({self.cfg.provider}/{self.cfg.model}): {action_summary}")
                else:
                    action_summary = f"Planned '{task}' in {self.cfg.mode} mode."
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
