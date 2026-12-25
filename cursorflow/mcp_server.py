"""Standalone CursorFlow MCP server (stdio) with observe, act, run_task, and auto_connect."""

from __future__ import annotations

import base64
import io
import json
import threading
import time

from .config import CursorFlowConfig
from .connectors import CONNECTORS, mcp_snippet
from .discovery import connect_app_mcp, scan_ai_apps
from .runner import TaskRunner
from .safety import evaluate_action


def _capture_screen_b64() -> tuple[str, int, int]:
    from PIL import ImageGrab

    img = ImageGrab.grab()
    w, h = img.size
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="JPEG", quality=72)
    return base64.b64encode(buf.getvalue()).decode("ascii"), w, h


def build_server():
    from mcp.server.fastmcp import FastMCP
    from mcp.types import ImageContent, TextContent

    m = FastMCP("cursorflow")

    @m.tool()
    def cursorflow_status() -> dict:
        """Return CursorFlow version, active mode (defaults to dry-run), cursor style, and safety flags."""
        cfg = CursorFlowConfig.load()
        return {
            "app": "CursorFlow",
            "mode": cfg.mode,
            "provider": cfg.provider,
            "model": cfg.model,
            "custom_base_url": cfg.custom_base_url,
            "cursor_style": cfg.cursor_style,
            "loading_style": cfg.loading_style,
            "has_api_key": cfg.has_api_key(),
            "safety": {
                "confirm_delete": cfg.require_confirm_delete,
                "confirm_payment": cfg.require_confirm_payment,
                "confirm_send": cfg.require_confirm_send,
                "block_untrusted_links": cfg.block_untrusted_links,
            },
        }

    @m.tool()
    def cursorflow_observe() -> list:
        """Capture the current screen as a JPEG image plus screen dimensions and mode."""
        cfg = CursorFlowConfig.load()
        try:
            b64, w, h = _capture_screen_b64()
        except Exception as exc:
            return [TextContent(type="text", text=json.dumps({"error": f"Screen capture unavailable: {exc}", "mode": cfg.mode}))]
        meta = {"width": w, "height": h, "mode": cfg.mode, "cursor_style": cfg.cursor_style}
        return [
            TextContent(type="text", text=json.dumps(meta)),
            ImageContent(type="image", data=b64, mimeType="image/jpeg"),
        ]

    @m.tool()
    def cursorflow_check_safety(action: str) -> dict:
        """Evaluate whether an action is allow, confirm (payment/delete/send/credentials), or block."""
        cfg = CursorFlowConfig.load()
        v = evaluate_action(action, cfg)
        return {"decision": v.decision, "category": v.category, "reason": v.reason}

    @m.tool()
    def cursorflow_run_task(task: str, mode: str = "dry-run") -> dict:
        """Run a task through CursorFlow's Safety Guard, instant/gateway planner, and animated cursor."""
        cfg = CursorFlowConfig.load()
        if mode in ("dry-run", "guide", "live"):
            cfg.mode = mode
        runner = TaskRunner(cfg)
        report = runner.execute(task, animate=True, confirm_cb=lambda _v, _t: False)
        return {
            "status": report.status,
            "mode": report.mode,
            "duration_ms": round(report.duration_ms, 1),
            "verdict": report.verdict.decision,
            "category": report.verdict.category,
            "steps": report.steps,
            "summary": report.summary,
            "markdown": report.format_markdown(),
        }

    @m.tool()
    def cursorflow_act(lines: list[str], mode: str = "dry-run") -> dict:
        """Execute validated desktop action lines (click, double, right_click, drag, scroll, type, press, hold, wait) through Safety Guard."""
        from .actions import ActionExecutor, parse_action_line
        from .cursor import CursorOverlay

        cfg = CursorFlowConfig.load()
        if mode in ("dry-run", "guide", "live"):
            cfg.mode = mode
        dry_run = cfg.mode == "dry-run"
        overlay = CursorOverlay(style=cfg.cursor_style)
        executor = ActionExecutor(dry_run=dry_run, overlay=overlay)
        results: list[str] = []
        try:
            for ln in lines:
                verdict = evaluate_action(ln, cfg)
                if verdict.decision in ("block", "confirm"):
                    results.append(f"{verdict.decision.upper()} ({verdict.category}): {ln}")
                    break
                cmd = parse_action_line(ln)
                if cmd is None:
                    results.append(f"IGNORED (invalid): {ln}")
                    continue
                results.append(executor.execute(cmd))
        finally:
            overlay.close()
        return {"mode": cfg.mode, "results": results}

    @m.tool()
    def cursorflow_run_agent(goal: str, mode: str = "dry-run", max_steps: int = 8) -> dict:
        """Run the vision-action agent loop using the configured LLM gateway to achieve a desktop goal."""
        from .agent import run_agent

        cfg = CursorFlowConfig.load()
        if mode in ("dry-run", "guide", "live"):
            cfg.mode = mode
        res = run_agent(goal, cfg, max_steps=max(1, min(20, max_steps)))
        return {
            "status": res.status,
            "turns": res.turns,
            "duration_ms": round(res.duration_ms, 1),
            "actions": res.actions,
            "summary": res.summary,
        }

    @m.tool()
    def cursorflow_auto_connect(app_id: str = "antigravity") -> dict:
        """Auto-connect CursorFlow MCP to an installed AI app (with .bak backup) or scan all."""
        if app_id == "scan":
            return {
                "apps": [
                    {
                        "id": d.id,
                        "name": d.name,
                        "installed": d.installed,
                        "connected": d.connected,
                        "note": d.note,
                    }
                    for d in scan_ai_apps()
                ]
            }
        ok, msg = connect_app_mcp(app_id)
        return {"ok": ok, "message": msg}

    @m.tool()
    def cursorflow_list_connectors() -> list[dict]:
        """List all 20 AI apps, IDEs, cloud providers, and local gateways CursorFlow connects to."""
        return [
            {
                "id": c.id,
                "name": c.name,
                "kind": c.kind,
                "description": c.description,
                "env_key": c.env_key,
                "free_tier": c.free_tier,
                "config_path": c.config_path_hint,
            }
            for c in CONNECTORS
        ]

    @m.tool()
    def cursorflow_mcp_config(app_id: str = "claude-desktop") -> str:
        """Return a ready-to-paste MCP JSON config snippet for the specified AI app."""
        return mcp_snippet(app_id)

    @m.tool()
    def cursorflow_preview_cursor(action: str = "loading", style: str = "apple-black") -> str:
        """Trigger a brief non-destructive visual cursor preview on the user's screen."""
        from .cursor import CursorOverlay

        def _flash():
            ov = CursorOverlay(style=style)
            try:
                ov.move_to(640, 360, label=action.upper(), action=action, animate=False)
                if action in ("click", "double", "confirm", "done", "error"):
                    ov.pulse(action, action.upper())
                time.sleep(1.2)
            finally:
                ov.close()

        threading.Thread(target=_flash, daemon=True).start()
        return json.dumps({"ok": True, "action": action, "style": style})

    return m


def run() -> None:
    try:
        build_server().run()
    except (KeyboardInterrupt, BrokenPipeError):
        return
