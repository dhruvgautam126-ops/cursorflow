"""Standalone CursorFlow MCP server (stdio)."""

from __future__ import annotations

import json

from .config import CursorFlowConfig
from .connectors import CONNECTORS, mcp_snippet
from .safety import evaluate_action


def build_server():
    from mcp.server.fastmcp import FastMCP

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
    def cursorflow_check_safety(action: str) -> dict:
        """Evaluate whether an action is allow, confirm (payment/delete/send/credentials), or block."""
        cfg = CursorFlowConfig.load()
        v = evaluate_action(action, cfg)
        return {"decision": v.decision, "category": v.category, "reason": v.reason}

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
        import threading
        import time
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
