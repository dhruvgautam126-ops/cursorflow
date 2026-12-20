from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cursorflow.config import CursorFlowConfig
from cursorflow.connectors import CONNECTORS, claude_code_command, get_connector, mcp_snippet
from cursorflow.cursor import ACTIONS, CANVAS_H, CANVAS_W, STYLES, render_cursor_sprite
from cursorflow.safety import evaluate_action


def test_default_config_is_dry_run():
    cfg = CursorFlowConfig()
    assert cfg.mode == "dry-run"
    assert cfg.cursor_style == "apple-black"
    assert cfg.loading_style == "liquid-blue"
    assert cfg.require_confirm_delete is True
    assert cfg.require_confirm_payment is True


def test_safety_guard_confirms_and_blocks():
    cfg = CursorFlowConfig()
    assert evaluate_action("scroll down", cfg).decision == "allow"
    assert evaluate_action("click pay now checkout", cfg).category == "payment"
    assert evaluate_action("click pay now checkout", cfg).decision == "confirm"
    assert evaluate_action("delete important folder", cfg).category == "delete"
    assert evaluate_action("delete important folder", cfg).decision == "confirm"
    assert evaluate_action("send email to boss", cfg).category == "send"
    assert evaluate_action("enter password", cfg).category == "credentials"
    assert evaluate_action("open javascript:alert(1)", cfg).decision == "block"
    assert evaluate_action("http://192.168.1.1/admin/delete", cfg).decision == "block"


def test_twenty_connectors_and_snippets():
    assert len(CONNECTORS) == 20
    assert get_connector("antigravity") is not None
    assert get_connector("claude-code") is not None
    assert get_connector("openrouter") is not None
    assert get_connector("ollama") is not None
    for cid in ("claude-desktop", "cursor-ide", "zed", "vscode"):
        data = json.loads(mcp_snippet(cid))
        assert data
    assert "claude mcp add cursorflow" in claude_code_command()


def test_all_cursor_designs_render():
    for style in STYLES:
        raw = render_cursor_sprite("READY", action="pointer", style=style)
        assert len(raw) == CANVAS_W * CANVAS_H * 4
    for action in ACTIONS:
        raw = render_cursor_sprite(action.upper(), action=action, pulse_progress=0.35, anim_phase=0.25)
        assert len(raw) == CANVAS_W * CANVAS_H * 4
