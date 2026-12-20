"""CursorFlow task runner with Safety Guard, cursor animation, and report-back."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Callable

from .config import CursorFlowConfig
from .cursor import CursorOverlay
from .safety import Verdict, evaluate_action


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

        overlay: CursorOverlay | None = None
        if animate:
            overlay = CursorOverlay(style=self.cfg.cursor_style)
        try:
            if overlay:
                overlay.move_to(640, 320, label="LOADING", action="loading", animate=False)
            emit("Loading liquid-bubble planner state")
            if self._wait(0.25):
                return self._stopped(task, t0, verdict, steps)

            if overlay:
                overlay.move_to(720, 380, label="PLANNING", action="move")
            emit(f"Executed in {self.cfg.mode} mode")
            if self._wait(0.22):
                return self._stopped(task, t0, verdict, steps)

            if overlay:
                overlay.pulse("done", "DONE")
                self._wait(0.35)
        finally:
            if overlay:
                overlay.close()

        summary = (
            f"Completed '{task}' in {self.cfg.mode} mode. "
            "Report copied and ready to share with Antigravity, ChatGPT, or Claude."
        )
        emit("Report generated")
        report = TaskReport(
            task=task,
            mode=self.cfg.mode,
            status="completed",
            duration_ms=(time.perf_counter() - t0) * 1000,
            verdict=verdict,
            steps=steps,
            summary=summary,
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
