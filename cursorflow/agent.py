"""Vision-action desktop agent loop powered by the configured LLM gateway.

Observes the screen, asks the connected OpenAI-compatible vision model for
validated action commands (``click``, ``double``, ``right_click``, ``drag``,
``scroll``, ``type``, ``press``, ``hold``, ``wait``, ``done``), checks EVERY
step through CursorFlow's Safety Guard, animates the cursor overlay, and stops
immediately on ``done``, ``max_steps``, or Double-Escape (``Esc ×2``).
"""

from __future__ import annotations

import base64
import io
import json
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Callable

from .actions import ActionExecutor, parse_action_line
from .config import CursorFlowConfig
from .cursor import CursorOverlay
from .runner import _gateway_endpoint
from .safety import Verdict, evaluate_action

_AGENT_SYSTEM = """You are CursorFlow, a fast Windows desktop automation agent.
You receive a screenshot (dimensions given) and a user goal.
Reply ONLY with 1 to 3 action lines (no prose, no markdown fences) using:
- click X Y
- double X Y
- right_click X Y
- move X Y
- drag X1 Y1 X2 Y2
- scroll up N | scroll down N
- type "text"
- press ctrl+t | press enter | press space | press w | press alt+tab
- hold w 400
- wait 500
- done "short summary"

Coordinates are pixels of the provided screenshot.
Never click payment, delete, or credential buttons without stopping via: done "needs user confirmation".
"""


def capture_jpeg_b64(max_edge: int = 1280, quality: int = 68) -> tuple[str, int, int, float, float]:
    """Return (base64_jpeg, sent_w, sent_h, scale_x, scale_y) from screen capture."""
    from PIL import Image, ImageGrab

    img = ImageGrab.grab()
    orig_w, orig_h = img.size
    scale = min(1.0, max_edge / max(orig_w, orig_h))
    if scale < 1.0:
        sent_w, sent_h = max(1, round(orig_w * scale)), max(1, round(orig_h * scale))
        img = img.resize((sent_w, sent_h), Image.Resampling.BILINEAR)
    else:
        sent_w, sent_h = orig_w, orig_h
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="JPEG", quality=quality)
    return base64.b64encode(buf.getvalue()).decode("ascii"), sent_w, sent_h, orig_w / sent_w, orig_h / sent_h


@dataclass
class AgentResult:
    goal: str
    status: str  # "done" | "stopped" | "max_steps" | "error"
    turns: int
    actions: list[str] = field(default_factory=list)
    summary: str = ""
    duration_ms: float = 0.0


def run_agent(
    goal: str,
    cfg: CursorFlowConfig,
    *,
    max_steps: int = 8,
    stop_event: threading.Event | None = None,
    confirm_cb: Callable[[Verdict, str], bool] | None = None,
    log_cb: Callable[[str], None] | None = None,
) -> AgentResult:
    t0 = time.perf_counter()
    stop = stop_event or threading.Event()
    actions_done: list[str] = []
    dry_run = cfg.mode == "dry-run"

    def emit(msg: str) -> None:
        if log_cb:
            log_cb(msg)

    base_url, api_key = _gateway_endpoint(cfg)
    if not base_url:
        return AgentResult(goal, "error", 0, [], "No gateway base URL configured.", (time.perf_counter() - t0) * 1000)

    overlay = CursorOverlay(style=cfg.cursor_style)
    executor = ActionExecutor(dry_run=dry_run, overlay=overlay)
    try:
        for turn in range(1, max_steps + 1):
            if stop.is_set():
                return AgentResult(goal, "stopped", turn - 1, actions_done, "Stopped (Esc ×2).", (time.perf_counter() - t0) * 1000)

            overlay.move_to(640, 320, label=f"THINK {turn}", action="loading", animate=False)
            try:
                b64, sw, sh, sx, sy = capture_jpeg_b64()
            except Exception as exc:
                return AgentResult(goal, "error", turn, actions_done, f"Capture failed: {exc}", (time.perf_counter() - t0) * 1000)

            payload = {
                "model": cfg.model,
                "messages": [
                    {"role": "system", "content": _AGENT_SYSTEM},
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": f"Goal: {goal}\nScreen size: {sw}x{sh}\nCompleted so far: {actions_done[-5:]}"},
                            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
                        ],
                    },
                ],
                "max_tokens": 180,
                "temperature": 0.1,
            }
            headers = {"Content-Type": "application/json"}
            if api_key:
                headers["Authorization"] = f"Bearer {api_key}"
            req = urllib.request.Request(
                f"{base_url}/chat/completions",
                data=json.dumps(payload).encode("utf-8"),
                headers=headers,
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=20) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                    reply = ((data.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
            except (urllib.error.URLError, TimeoutError, ValueError, KeyError) as exc:
                return AgentResult(goal, "error", turn, actions_done, f"Gateway error: {exc}", (time.perf_counter() - t0) * 1000)

            lines = [ln.strip().strip("`") for ln in reply.splitlines() if ln.strip() and not ln.strip().startswith("```")]
            if not lines:
                return AgentResult(goal, "error", turn, actions_done, "Model returned no actions.", (time.perf_counter() - t0) * 1000)

            for raw_line in lines:
                if stop.is_set():
                    return AgentResult(goal, "stopped", turn, actions_done, "Stopped (Esc ×2).", (time.perf_counter() - t0) * 1000)
                cmd = parse_action_line(raw_line)
                if cmd is None:
                    continue
                # Safety check every single action before execution.
                verdict = evaluate_action(raw_line, cfg)
                if verdict.decision == "block":
                    emit(f"BLOCKED: {raw_line} ({verdict.reason})")
                    return AgentResult(goal, "error", turn, actions_done, f"Blocked: {verdict.reason}", (time.perf_counter() - t0) * 1000)
                if verdict.decision == "confirm":
                    allowed = confirm_cb(verdict, raw_line) if confirm_cb else False
                    if not allowed:
                        emit(f"CANCELLED: {raw_line}")
                        return AgentResult(goal, "stopped", turn, actions_done, f"Needs confirmation ({verdict.category}).", (time.perf_counter() - t0) * 1000)

                # Scale screenshot coords back to real OS pixels.
                if cmd.kind in ("click", "double", "right_click", "move"):
                    cmd = type(cmd)(cmd.kind, round(cmd.x * sx), round(cmd.y * sy), 0, 0, cmd.amount, cmd.text, cmd.keys, cmd.ms)
                elif cmd.kind == "drag":
                    cmd = type(cmd)(cmd.kind, round(cmd.x * sx), round(cmd.y * sy), round(cmd.x2 * sx), round(cmd.y2 * sy), cmd.amount, cmd.text, cmd.keys, cmd.ms)

                res = executor.execute(cmd)
                actions_done.append(res)
                emit(res)
                if cmd.kind == "done":
                    return AgentResult(goal, "done", turn, actions_done, cmd.text or "Done", (time.perf_counter() - t0) * 1000)

            if not dry_run:
                time.sleep(0.25)

        return AgentResult(goal, "max_steps", max_steps, actions_done, f"Reached {max_steps} turns.", (time.perf_counter() - t0) * 1000)
    finally:
        overlay.close()
