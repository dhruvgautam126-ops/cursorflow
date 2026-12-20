"""Local AI app discovery and safe, backup-first MCP auto-connection.

Scans only well-known config/install paths after explicit user consent.
Never reads secret API key values or credentials — only checks whether
each AI application is installed and whether CursorFlow MCP is registered.
Always creates a ``.bak`` backup before modifying an existing JSON config.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

from .connectors import ROOT_DIR

HOME = Path.home()
APPDATA = Path(os.environ.get("APPDATA", str(HOME / "AppData" / "Roaming")))
LOCALAPPDATA = Path(os.environ.get("LOCALAPPDATA", str(HOME / "AppData" / "Local")))


@dataclass(frozen=True)
class AppDetection:
    id: str
    name: str
    installed: bool
    connected: bool
    config_path: Path
    kind: str  # "plugin" | "mcp-json" | "cli" | "local-server"
    note: str


def _server_entry() -> dict:
    return {
        "command": sys.executable,
        "args": ["-m", "cursorflow.cli", "mcp"],
        "env": {"PYTHONPATH": str(ROOT_DIR)},
    }


def _json_has_cursorflow(path: Path) -> bool:
    if not path.is_file():
        return False
    try:
        raw = path.read_text(encoding="utf-8")
        return "cursorflow" in raw.lower()
    except OSError:
        return False


def _app_specs() -> list[tuple[str, str, Path, list[Path], str]]:
    """(id, name, config_path, install_markers, kind)"""
    return [
        (
            "antigravity",
            "Google Antigravity",
            HOME / ".gemini" / "config" / "plugins" / "cursorflow" / "mcp_config.json",
            [HOME / ".gemini" / "antigravity", HOME / ".gemini" / "config"],
            "plugin",
        ),
        (
            "claude-desktop",
            "Claude Desktop",
            APPDATA / "Claude" / "claude_desktop_config.json",
            [APPDATA / "Claude", LOCALAPPDATA / "Programs" / "Claude"],
            "mcp-json",
        ),
        (
            "claude-code",
            "Claude Code",
            HOME / ".claude.json",
            [HOME / ".claude", HOME / ".claude.json"],
            "mcp-json",
        ),
        (
            "cursor-ide",
            "Cursor IDE",
            HOME / ".cursor" / "mcp.json",
            [HOME / ".cursor", LOCALAPPDATA / "Programs" / "cursor"],
            "mcp-json",
        ),
        (
            "windsurf",
            "Windsurf",
            HOME / ".codeium" / "windsurf" / "mcp_config.json",
            [HOME / ".codeium" / "windsurf"],
            "mcp-json",
        ),
        (
            "gemini-cli",
            "Gemini CLI",
            HOME / ".gemini" / "settings.json",
            [HOME / ".gemini" / "settings.json"],
            "mcp-json",
        ),
        (
            "zed",
            "Zed Editor",
            HOME / ".config" / "zed" / "settings.json",
            [HOME / ".config" / "zed", APPDATA / "Zed"],
            "mcp-json",
        ),
        (
            "continue",
            "Continue.dev",
            HOME / ".continue" / "config.json",
            [HOME / ".continue"],
            "mcp-json",
        ),
        (
            "chatgpt-desktop",
            "ChatGPT Desktop",
            LOCALAPPDATA / "Programs" / "OpenAI" / "ChatGPT" / "mcp.json",
            [LOCALAPPDATA / "Packages" / "OpenAI.ChatGPT-Desktop_2p2nqsd0c76g0", LOCALAPPDATA / "Programs" / "OpenAI"],
            "cli",
        ),
        (
            "ollama",
            "Ollama (Local)",
            HOME / ".ollama" / "config.json",
            [HOME / ".ollama", LOCALAPPDATA / "Programs" / "Ollama"],
            "local-server",
        ),
        (
            "lmstudio",
            "LM Studio (Local)",
            HOME / ".lmstudio" / "mcp.json",
            [HOME / ".lmstudio", LOCALAPPDATA / "Programs" / "LM Studio"],
            "mcp-json",
        ),
    ]


def scan_ai_apps() -> list[AppDetection]:
    """Read-only scan for installed AI apps and whether CursorFlow MCP is already connected."""
    results: list[AppDetection] = []
    for app_id, name, cfg_path, markers, kind in _app_specs():
        installed = cfg_path.exists() or any(m.exists() for m in markers)
        connected = _json_has_cursorflow(cfg_path)
        if connected:
            note = "CursorFlow MCP connected"
        elif installed and kind == "plugin":
            note = "Ready for 1-click Antigravity plugin install"
        elif installed and kind == "mcp-json":
            note = "Ready for 1-click MCP auto-connect (backup created first)"
        elif installed and kind == "local-server":
            note = "Local OpenAI-compatible server detected"
        elif installed:
            note = "Detected — use MCP report-back / copy workflow"
        else:
            note = "Not detected on this PC"
        results.append(AppDetection(app_id, name, installed, connected, cfg_path, kind, note))
    return results


def install_antigravity_plugin(plugin_dir: Path | None = None) -> Path:
    """Create the CursorFlow plugin inside Antigravity's global plugins folder."""
    target = plugin_dir or (HOME / ".gemini" / "config" / "plugins" / "cursorflow")
    assets_dir = target / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)

    svg_src = ROOT_DIR / "assets" / "cursorflow.svg"
    if svg_src.is_file():
        shutil.copy2(svg_src, assets_dir / "logo.svg")

    plugin_json = {
        "name": "cursorflow",
        "displayName": "CursorFlow",
        "version": "0.1.0",
        "description": "Minimalist safety-first AI desktop companion cursor & MCP hub.",
        "logo": "assets/logo.svg",
    }
    (target / "plugin.json").write_text(json.dumps(plugin_json, indent=2), encoding="utf-8")

    mcp_json = {"mcpServers": {"cursorflow": _server_entry()}}
    mcp_path = target / "mcp_config.json"
    mcp_path.write_text(json.dumps(mcp_json, indent=2), encoding="utf-8")

    (target / "README.md").write_text(
        "# CursorFlow Plugin for Antigravity\n\nAuto-connected by CursorFlow.\n",
        encoding="utf-8",
    )
    return mcp_path


def connect_app_mcp(app_id: str, config_path: Path | None = None) -> tuple[bool, str]:
    """Safely connect CursorFlow MCP to an app with automatic ``.bak`` backup."""
    if app_id == "antigravity":
        pdir = config_path.parent if config_path else None
        out = install_antigravity_plugin(pdir)
        return True, f"Installed Antigravity plugin at {out}"

    spec = next((s for s in _app_specs() if s[0] == app_id), None)
    if spec is None:
        return False, f"Unknown app id: {app_id}"
    _, name, default_path, _, kind = spec
    if kind not in ("mcp-json",):
        return False, f"{name} does not use a local MCP JSON file. Use Copy Config or Report-Back."

    target = config_path or default_path
    target.parent.mkdir(parents=True, exist_ok=True)
    data: dict = {}
    if target.is_file():
        backup = target.with_suffix(target.suffix + ".cursorflow.bak")
        shutil.copy2(target, backup)
        try:
            loaded = json.loads(target.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data = loaded
        except (OSError, ValueError):
            return False, f"Existing config at {target} is not valid JSON (backup saved to {backup})."

    if app_id == "zed":
        servers = data.setdefault("context_servers", {})
        servers["cursorflow"] = {"command": _server_entry()}
    else:
        servers = data.setdefault("mcpServers", {})
        servers["cursorflow"] = _server_entry()

    target.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return True, f"Connected CursorFlow MCP to {name} ({target})"
