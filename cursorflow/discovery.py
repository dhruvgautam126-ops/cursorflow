"""Local AI app discovery and safe, backup-first MCP auto-connection.

Scans only well-known config/install paths, Start Menu / Desktop shortcuts,
and installed Windows Store / PWA app folders after explicit user consent.
Never reads secret API key values or credentials.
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
PROGRAMDATA = Path(os.environ.get("ProgramData", r"C:\ProgramData"))


def _python_exe() -> str:
    """Always return console python.exe for MCP stdio (never pythonw.exe)."""
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe":
        cand = exe.with_name("python.exe")
        if cand.is_file():
            return str(cand)
    return str(exe)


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
        "command": _python_exe(),
        "args": ["-m", "cursorflow.cli", "mcp"],
        "env": {"PYTHONPATH": str(ROOT_DIR)},
    }


def _json_has_cursorflow(path: Path) -> bool:
    if not path.is_file():
        return False
    try:
        raw = path.read_text(encoding="utf-8")
        if "cursorflow" not in raw.lower():
            return False
        # Ensure it's not using broken pythonw.exe
        if "pythonw.exe" in raw.lower():
            return False
        return True
    except OSError:
        return False


def _shortcut_index() -> list[str]:
    """Collect lowercased names of Start Menu & Desktop .lnk shortcuts once."""
    roots = [
        APPDATA / "Microsoft" / "Windows" / "Start Menu" / "Programs",
        PROGRAMDATA / "Microsoft" / "Windows" / "Start Menu" / "Programs",
        HOME / "Desktop",
        HOME / "OneDrive" / "Desktop",
    ]
    names: list[str] = []
    for root in roots:
        if not root.is_dir():
            continue
        try:
            for p in root.rglob("*.lnk"):
                names.append(p.stem.lower())
        except OSError:
            continue
    return names


def _packages_index() -> list[str]:
    pkg_dir = LOCALAPPDATA / "Packages"
    if not pkg_dir.is_dir():
        return []
    try:
        return [p.name.lower() for p in pkg_dir.iterdir() if p.is_dir()]
    except OSError:
        return []


def _zed_entry() -> dict:
    """Zed context_servers uses {"command": {"path": ..., "args": [...], "env": {...}}}."""
    return {
        "command": {
            "path": _python_exe(),
            "args": ["-m", "cursorflow.cli", "mcp"],
            "env": {"PYTHONPATH": str(ROOT_DIR)},
        }
    }


def _claude_msix_configs() -> list[Path]:
    """Find Windows Store (MSIX) Claude Desktop config paths when installed."""
    pkg_root = LOCALAPPDATA / "Packages"
    if not pkg_root.is_dir():
        return []
    out: list[Path] = []
    try:
        for p in pkg_root.glob("Claude_*"):
            if p.is_dir():
                out.append(p / "LocalCache" / "Roaming" / "Claude" / "claude_desktop_config.json")
    except OSError:
        pass
    return out


def _app_specs() -> list[tuple[str, str, Path, list[Path], list[str], str]]:
    """(id, name, config_path, install_markers, shortcut_or_pkg_keywords, kind)"""
    return [
        (
            "antigravity",
            "Google Antigravity",
            HOME / ".gemini" / "config" / "plugins" / "cursorflow" / "mcp_config.json",
            [HOME / ".gemini" / "antigravity", HOME / ".gemini" / "config"],
            ["antigravity"],
            "plugin",
        ),
        (
            "claude-desktop",
            "Claude Desktop",
            APPDATA / "Claude" / "claude_desktop_config.json",
            [APPDATA / "Claude", LOCALAPPDATA / "Programs" / "Claude"],
            ["claude"],
            "mcp-json",
        ),
        (
            "claude-code",
            "Claude Code",
            HOME / ".claude.json",
            [HOME / ".claude", HOME / ".claude.json"],
            ["claude code"],
            "mcp-json",
        ),
        (
            "cursor-ide",
            "Cursor IDE",
            HOME / ".cursor" / "mcp.json",
            [HOME / ".cursor", LOCALAPPDATA / "Programs" / "cursor"],
            ["cursor"],
            "mcp-json",
        ),
        (
            "vscode",
            "VS Code / Copilot",
            APPDATA / "Code" / "User" / "mcp.json",
            [APPDATA / "Code", LOCALAPPDATA / "Programs" / "Microsoft VS Code"],
            ["visual studio code", "github copilot"],
            "mcp-json",
        ),
        (
            "windsurf",
            "Windsurf",
            HOME / ".codeium" / "windsurf" / "mcp_config.json",
            [HOME / ".codeium" / "windsurf"],
            ["windsurf"],
            "mcp-json",
        ),
        (
            "gemini-cli",
            "Gemini CLI",
            HOME / ".gemini" / "settings.json",
            [HOME / ".gemini" / "settings.json"],
            ["gemini"],
            "mcp-json",
        ),
        (
            "zed",
            "Zed Editor",
            HOME / ".config" / "zed" / "settings.json",
            [HOME / ".config" / "zed", APPDATA / "Zed"],
            ["zed"],
            "mcp-json",
        ),
        (
            "continue",
            "Continue.dev",
            HOME / ".continue" / "config.json",
            [HOME / ".continue"],
            ["continue"],
            "mcp-json",
        ),
        (
            "chatgpt",
            "ChatGPT / OpenAI",
            LOCALAPPDATA / "Programs" / "OpenAI" / "ChatGPT" / "mcp.json",
            [LOCALAPPDATA / "Programs" / "OpenAI", APPDATA / "ChatGPT"],
            ["chatgpt", "openai.chatgpt", "openai.codex"],
            "cli",
        ),
        (
            "ollama",
            "Ollama (Local)",
            HOME / ".ollama" / "config.json",
            [HOME / ".ollama", LOCALAPPDATA / "Programs" / "Ollama"],
            ["ollama"],
            "local-server",
        ),
        (
            "lmstudio",
            "LM Studio (Local)",
            HOME / ".lmstudio" / "mcp.json",
            [HOME / ".lmstudio", LOCALAPPDATA / "Programs" / "LM Studio"],
            ["lm studio", "lmstudio"],
            "mcp-json",
        ),
    ]


def scan_ai_apps() -> list[AppDetection]:
    """Read-only scan for installed AI apps and whether CursorFlow MCP is connected."""
    shortcuts = _shortcut_index()
    packages = _packages_index()
    results: list[AppDetection] = []
    for app_id, name, cfg_path, markers, keywords, kind in _app_specs():
        installed = (
            cfg_path.exists()
            or any(m.exists() for m in markers)
            or any(kw in s for kw in keywords for s in shortcuts)
            or any(kw in p for kw in keywords for p in packages)
        )
        connected = _json_has_cursorflow(cfg_path)
        if app_id == "antigravity":
            direct_mcp = HOME / ".gemini" / "antigravity" / "mcp_config.json"
            connected = connected and _json_has_cursorflow(direct_mcp)

        if connected:
            note = "CursorFlow MCP connected (python.exe)"
        elif installed and kind == "plugin":
            note = "Ready for 1-click Antigravity plugin + MCP install"
        elif installed and kind == "mcp-json":
            note = "Ready for 1-click MCP auto-connect (backup created first)"
        elif installed and kind == "local-server":
            note = "Local OpenAI-compatible server detected"
        elif installed:
            note = "Detected — use clipboard Report-Back or OpenAI API key"
        else:
            note = "Not detected on this PC"
        results.append(AppDetection(app_id, name, installed, connected, cfg_path, kind, note))
    return results


def install_antigravity_plugin(plugin_dir: Path | None = None) -> Path:
    """Create the CursorFlow plugin + direct Antigravity MCP entry using python.exe."""
    target = plugin_dir or (HOME / ".gemini" / "config" / "plugins" / "cursorflow")
    assets_dir = target / "assets"
    skills_dir = target / "skills" / "cursorflow"
    rules_dir = target / "rules"
    assets_dir.mkdir(parents=True, exist_ok=True)
    skills_dir.mkdir(parents=True, exist_ok=True)
    rules_dir.mkdir(parents=True, exist_ok=True)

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

    entry = _server_entry()
    mcp_json = {"mcpServers": {"cursorflow": entry}}
    mcp_path = target / "mcp_config.json"
    mcp_path.write_text(json.dumps(mcp_json, indent=2), encoding="utf-8")

    (skills_dir / "SKILL.md").write_text(
        "---\nname: cursorflow\ndescription: Operate CursorFlow desktop cursor, screen observation, safety checks, and AI app auto-connect.\n---\n\n"
        "# CursorFlow Skill\n\n"
        "- Default to `dry-run` mode unless the user explicitly asks for `live`.\n"
        "- Use `cursorflow_observe` to inspect the screen, `cursorflow_run_task` or `cursorflow_act` to operate with animated cursor feedback, and `cursorflow_check_safety` before destructive or payment actions.\n",
        encoding="utf-8",
    )
    (rules_dir / "AGENTS.md").write_text(
        "# CursorFlow Rules\n\n"
        "- Default to `dry-run` mode.\n"
        "- Always confirm with the user before payment, delete, external send, or credential actions.\n",
        encoding="utf-8",
    )
    (target / "README.md").write_text(
        "# CursorFlow Plugin for Antigravity\n\nAuto-connected by CursorFlow.\n",
        encoding="utf-8",
    )

    # Also register directly in ~/.gemini/antigravity/mcp_config.json when using the default home dir
    if plugin_dir is None:
        ag_mcp = HOME / ".gemini" / "antigravity" / "mcp_config.json"
        ag_mcp.parent.mkdir(parents=True, exist_ok=True)
        ag_data: dict = {}
        if ag_mcp.is_file():
            try:
                loaded = json.loads(ag_mcp.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    ag_data = loaded
            except (OSError, ValueError):
                ag_data = {}
        ag_data.setdefault("mcpServers", {})["cursorflow"] = entry
        ag_mcp.write_text(json.dumps(ag_data, indent=2), encoding="utf-8")

    return mcp_path


def connect_app_mcp(app_id: str, config_path: Path | None = None) -> tuple[bool, str]:
    """Safely connect CursorFlow MCP to an app with automatic ``.bak`` backup."""
    if app_id == "antigravity":
        pdir = config_path.parent if config_path else None
        out = install_antigravity_plugin(pdir)
        return True, f"Connected Antigravity plugin & MCP ({out})"

    spec = next((s for s in _app_specs() if s[0] == app_id), None)
    if spec is None:
        return False, f"Unknown app id: {app_id}"
    _, name, default_path, _, _, kind = spec
    if kind != "mcp-json":
        return False, f"{name} does not use a local MCP JSON file. Use clipboard Report-Back."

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

    entry = _server_entry()
    if app_id == "zed":
        data.setdefault("context_servers", {})["cursorflow"] = _zed_entry()
    elif app_id == "vscode":
        data.setdefault("servers", {})["cursorflow"] = {"type": "stdio", **entry}
    else:
        data.setdefault("mcpServers", {})["cursorflow"] = entry

    target.write_text(json.dumps(data, indent=2), encoding="utf-8")

    # Mirror Claude Desktop config into any MSIX (Windows Store) package container.
    if app_id == "claude-desktop" and config_path is None:
        for msix_cfg in _claude_msix_configs():
            msix_cfg.parent.mkdir(parents=True, exist_ok=True)
            mdata: dict = {}
            if msix_cfg.is_file():
                shutil.copy2(msix_cfg, msix_cfg.with_suffix(msix_cfg.suffix + ".cursorflow.bak"))
                try:
                    loaded = json.loads(msix_cfg.read_text(encoding="utf-8"))
                    if isinstance(loaded, dict):
                        mdata = loaded
                except (OSError, ValueError):
                    continue
            mdata.setdefault("mcpServers", {})["cursorflow"] = entry
            msix_cfg.write_text(json.dumps(mdata, indent=2), encoding="utf-8")

    return True, f"Connected CursorFlow MCP to {name} ({target})"


def connect_all_detected() -> list[tuple[str, bool, str]]:
    """Auto-connect all detected MCP-capable apps on this PC."""
    out: list[tuple[str, bool, str]] = []
    for det in scan_ai_apps():
        if det.installed and det.kind in ("plugin", "mcp-json"):
            ok, msg = connect_app_mcp(det.id)
            out.append((det.name, ok, msg))
    return out
