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


def test_double_esc_monitor():
    from cursorflow.emergency import DoubleEscMonitor

    fired = []
    mon = DoubleEscMonitor(lambda: fired.append(True), window_s=1.0)
    assert mon.feed_press(10.0) is False
    assert mon.feed_press(12.0) is False  # outside 1.0 s window
    assert mon.feed_press(12.5) is True   # inside 1.0 s window -> fires!
    assert len(fired) == 1


def test_task_runner_report_and_guards():
    from cursorflow.runner import TaskRunner

    cfg = CursorFlowConfig()
    runner = TaskRunner(cfg)

    r_ok = runner.execute("scroll down", animate=False)
    assert r_ok.status == "completed"
    assert "COMPLETED" in r_ok.format_markdown()

    r_pay = runner.execute("pay checkout invoice", animate=False, confirm_cb=lambda _v, _t: False)
    assert r_pay.status == "cancelled"
    assert r_pay.verdict.category == "payment"

    r_blk = runner.execute("open javascript:alert(1)", animate=False)
    assert r_blk.status == "blocked"


def test_auto_connect_creates_backup_and_plugin(tmp_path):
    from cursorflow.discovery import connect_app_mcp

    # Antigravity plugin install
    mcp_file = tmp_path / "cursorflow" / "mcp_config.json"
    ok, _msg = connect_app_mcp("antigravity", config_path=mcp_file)
    assert ok and mcp_file.is_file()
    assert "cursorflow" in mcp_file.read_text(encoding="utf-8")

    # Existing JSON config backup + merge
    claude_cfg = tmp_path / "claude_desktop_config.json"
    claude_cfg.write_text(json.dumps({"mcpServers": {"other": {"command": "foo"}}}), encoding="utf-8")
    ok, _msg = connect_app_mcp("claude-desktop", config_path=claude_cfg)
    assert ok
    assert (tmp_path / "claude_desktop_config.json.cursorflow.bak").is_file()
    merged = json.loads(claude_cfg.read_text(encoding="utf-8"))
    assert "other" in merged["mcpServers"] and "cursorflow" in merged["mcpServers"]
