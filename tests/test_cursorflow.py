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
    assert "pythonw.exe" not in merged["mcpServers"]["cursorflow"]["command"].lower()


def test_runner_instant_sites_and_apps():
    from cursorflow.runner import TaskRunner

    cfg = CursorFlowConfig(mode="dry-run")
    runner = TaskRunner(cfg)

    r_google = runner.execute("open google", animate=False)
    assert r_google.status == "completed"
    assert "https://www.google.com" in r_google.summary

    r_yt = runner.execute("open youtube", animate=False)
    assert r_yt.status == "completed"
    assert "https://www.youtube.com" in r_yt.summary

    r_search = runner.execute("search python tutorials", animate=False)
    assert r_search.status == "completed"
    assert "google.com/search?q=python+tutorials" in r_search.summary

    r_np = runner.execute("open notepad", animate=False)
    assert r_np.status == "completed"
    assert "notepad" in r_np.summary.lower()


def test_capsule_and_speech_imports_without_optional_deps():
    from cursorflow.capsule import FloatingCapsule
    from cursorflow.speech import ContinuousSpeechListener

    cap = FloatingCapsule(CursorFlowConfig())
    assert cap.listening is False
    listener = ContinuousSpeechListener(on_text=lambda _t: None)
    assert listener is not None


def test_parse_command_natural_language():
    from cursorflow.runner import TaskRunner, parse_command

    p1 = parse_command("open YouTube in Chrome")
    assert p1.kind == "open_url"
    assert p1.target == "https://www.youtube.com"
    assert p1.browser and p1.browser.lower() == "chrome"

    p2 = parse_command("search lo-fi music on youtube in edge")
    assert p2.kind == "search"
    assert "youtube.com/results?search_query=lo-fi+music" in p2.target
    assert p2.browser and p2.browser.lower() == "edge"

    p3 = parse_command("please open github.com on firefox")
    assert p3.kind == "open_url"
    assert p3.target == "https://github.com"
    assert p3.browser and p3.browser.lower() == "firefox"

    p4 = parse_command("open notepad")
    assert p4.kind == "open_app"
    assert p4.target.lower() == "notepad"

    runner = TaskRunner(CursorFlowConfig(mode="dry-run"))
    r = runner.execute("open YouTube in Chrome and open Google in Edge", animate=False)
    assert r.status == "completed"
    assert "youtube.com" in r.summary and "Chrome" in r.summary
    assert "google.com" in r.summary and "Edge" in r.summary

    r_comma = runner.execute("open google, open youtube", animate=False)
    assert r_comma.status == "completed"
    assert "google.com" in r_comma.summary and "youtube.com" in r_comma.summary


def test_virtual_voice_end_to_end(tmp_path):
    """Generate a real virtual spoken WAV via Windows TTS and feed it through
    ContinuousSpeechListener -> TaskRunner to prove voice commands work end-to-end.
    """
    import subprocess
    import sys

    if sys.platform != "win32":
        return

    from cursorflow.runner import TaskRunner
    from cursorflow.speech import ContinuousSpeechListener

    wav = tmp_path / "virtual_voice.wav"
    tts_cmd = (
        "Add-Type -AssemblyName System.Speech; "
        f"$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        f"$s.SetOutputToWaveFile('{str(wav).replace(chr(39), chr(39)*2)}'); "
        "$s.Speak('open YouTube in Chrome'); "
        "$s.Dispose()"
    )
    subprocess.run(["powershell.exe", "-NoProfile", "-Command", tts_cmd], check=True, timeout=15)
    assert wav.is_file() and wav.stat().st_size > 1000

    heard: list[str] = []
    statuses: list[str] = []
    listener = ContinuousSpeechListener(
        on_text=heard.append,
        on_status=statuses.append,
        wave_file=str(wav),
    )
    assert listener.start() is True
    assert listener.wait(timeout=15) is True
    listener.stop()

    assert "Listening" in statuses
    assert heard, f"expected virtual voice phrase, got statuses={statuses}"
    joined = " ".join(heard).lower()
    assert "youtube" in joined and "chrome" in joined, f"unexpected transcript: {heard}"

    runner = TaskRunner(CursorFlowConfig(mode="dry-run"))
    report = runner.execute(heard[0], animate=False)
    assert report.status == "completed"
    assert "youtube.com" in report.summary.lower() and "chrome" in report.summary.lower()


def test_auto_connect_vscode_zed_and_corrupt_backup(tmp_path):
    from cursorflow.discovery import connect_app_mcp

    vs = tmp_path / "mcp.json"
    ok, _ = connect_app_mcp("vscode", config_path=vs)
    assert ok and "servers" in json.loads(vs.read_text(encoding="utf-8"))

    zd = tmp_path / "settings.json"
    ok, _ = connect_app_mcp("zed", config_path=zd)
    assert ok
    zed_data = json.loads(zd.read_text(encoding="utf-8"))
    assert "path" in zed_data["context_servers"]["cursorflow"]["command"]

    bad = tmp_path / "bad_claude.json"
    bad.write_text("{not valid json", encoding="utf-8")
    ok, msg = connect_app_mcp("claude-desktop", config_path=bad)
    assert ok is False and "not valid JSON" in msg
    assert (tmp_path / "bad_claude.json.cursorflow.bak").is_file()


def test_action_engine_and_youtube_play_parser():
    from cursorflow.actions import ActionExecutor, parse_action_line
    from cursorflow.runner import TaskRunner, parse_command

    ex = ActionExecutor(dry_run=True)
    for line in (
        "click 420 310",
        "double 100 200",
        "right_click 50 60",
        "move 300 400",
        "drag 10 20 300 400",
        "scroll down 5",
        'type "hello world"',
        "press ctrl+t",
        "hold w 450",
        "wait 100",
        'done "finished"',
    ):
        cmd = parse_action_line(line)
        assert cmd is not None, f"failed to parse: {line}"
        out = ex.execute(cmd)
        assert out.startswith("[dry-run]")

    p_play = parse_command("play Samay Raina Indias Got Latent Season 2 on youtube in chrome")
    assert p_play.kind == "play_youtube"
    assert p_play.browser and p_play.browser.lower() == "chrome"
    assert "samay raina" in p_play.query.lower()

    r = TaskRunner(CursorFlowConfig(mode="dry-run")).execute(
        "play latest episode on youtube in chrome", animate=False
    )
    assert r.status == "completed"
    assert "play" in r.summary.lower() and "chrome" in r.summary.lower()
