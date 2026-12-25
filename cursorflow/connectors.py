"""Registry of 20 AI apps, IDEs, and model providers connectable to CursorFlow."""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Connector:
    id: str
    name: str
    kind: str  # "ide-agent" | "provider" | "local"
    description: str
    env_key: str | None = None
    base_url: str | None = None
    default_model: str | None = None
    config_path_hint: str | None = None
    free_tier: bool = False


CONNECTORS: tuple[Connector, ...] = (
    # Top AI IDEs & Desktop Agents (MCP clients)
    Connector("antigravity", "Google Antigravity", "ide-agent", "Native MCP plugin & side-pane companion.", config_path_hint="~/.gemini/config/plugins/cursorflow/mcp_config.json"),
    Connector("claude-desktop", "Claude Desktop", "ide-agent", "Connect CursorFlow via Claude Desktop MCP.", config_path_hint="%APPDATA%\\Claude\\claude_desktop_config.json"),
    Connector("claude-code", "Claude Code", "ide-agent", "Add via `claude mcp add cursorflow`.", config_path_hint="~/.claude.json"),
    Connector("cursor-ide", "Cursor IDE", "ide-agent", "Add CursorFlow MCP inside Cursor settings.", config_path_hint="~/.cursor/mcp.json"),
    Connector("windsurf", "Windsurf", "ide-agent", "Codeium Windsurf MCP integration.", config_path_hint="~/.codeium/windsurf/mcp_config.json"),
    Connector("vscode", "VS Code (MCP)", "ide-agent", "VS Code / GitHub Copilot MCP server config.", config_path_hint=".vscode/mcp.json"),
    Connector("cline", "Cline", "ide-agent", "Cline autonomous coding agent MCP config.", config_path_hint="cline_mcp_settings.json"),
    Connector("roo-code", "Roo Code", "ide-agent", "Roo Code multi-mode MCP integration.", config_path_hint="mcp_settings.json"),
    Connector("continue", "Continue.dev", "ide-agent", "Open-source IDE assistant MCP block.", config_path_hint="~/.continue/config.json"),
    Connector("zed", "Zed Editor", "ide-agent", "Zed context_servers MCP integration.", config_path_hint="~/.config/zed/settings.json"),
    Connector("gemini-cli", "Gemini CLI", "ide-agent", "Google Gemini CLI MCP settings.", config_path_hint="~/.gemini/settings.json"),
    # Cloud AI Providers & Gateways
    Connector("gemini", "Google Gemini", "provider", "Fast multimodal models (free tier available).", env_key="GEMINI_API_KEY", base_url="https://generativelanguage.googleapis.com/v1beta/openai", default_model="gemini-2.5-flash", free_tier=True),
    Connector("openai", "OpenAI / ChatGPT", "provider", "GPT-4o / GPT-4.1 / o4-mini API gateway.", env_key="OPENAI_API_KEY", base_url="https://api.openai.com/v1", default_model="gpt-4.1-mini"),
    Connector("anthropic", "Anthropic Claude", "provider", "Claude Sonnet / Haiku direct API.", env_key="ANTHROPIC_API_KEY", base_url="https://api.anthropic.com/v1", default_model="claude-3-5-haiku-latest"),
    Connector("openrouter", "OpenRouter", "provider", "One key for 200+ free & paid models.", env_key="OPENROUTER_API_KEY", base_url="https://openrouter.ai/api/v1", default_model="openrouter/auto", free_tier=True),
    Connector("groq", "Groq", "provider", "Ultra-low latency inference (ms response).", env_key="GROQ_API_KEY", base_url="https://api.groq.com/openai/v1", default_model="llama-3.3-70b-versatile", free_tier=True),
    Connector("deepseek", "DeepSeek", "provider", "DeepSeek Chat & R1 OpenAI-compatible API.", env_key="DEEPSEEK_API_KEY", base_url="https://api.deepseek.com/v1", default_model="deepseek-chat"),
    Connector("mistral", "Mistral AI", "provider", "Fast European cloud models.", env_key="MISTRAL_API_KEY", base_url="https://api.mistral.ai/v1", default_model="mistral-small-latest", free_tier=True),
    # Local / Private Zero-Cost Runtimes
    Connector("ollama", "Ollama (Local)", "local", "Run local models offline with zero API cost.", base_url="http://127.0.0.1:11434/v1", default_model="llama3.2", free_tier=True),
    Connector("lmstudio", "LM Studio (Local)", "local", "Local OpenAI-compatible model server.", base_url="http://127.0.0.1:1234/v1", default_model="local-model", free_tier=True),
)


def get_connector(cid: str) -> Connector | None:
    low = cid.strip().lower()
    for c in CONNECTORS:
        if c.id == low:
            return c
    return None


def mcp_snippet(connector_id: str | None = None) -> str:
    """Generate a ready-to-paste MCP server JSON snippet for any IDE/agent."""
    py = sys.executable
    server = {
        "command": py,
        "args": ["-m", "cursorflow.cli", "mcp"],
        "env": {
            "PYTHONPATH": str(ROOT_DIR),
        },
    }
    if connector_id == "zed":
        zed_cmd = {"path": py, "args": server["args"], "env": server["env"]}
        return json.dumps({"context_servers": {"cursorflow": {"command": zed_cmd}}}, indent=2)
    if connector_id == "vscode":
        return json.dumps({"servers": {"cursorflow": {"type": "stdio", **server}}}, indent=2)
    return json.dumps({"mcpServers": {"cursorflow": server}}, indent=2)


def claude_code_command() -> str:
    return f'claude mcp add cursorflow --env PYTHONPATH="{ROOT_DIR}" -- "{sys.executable}" -m cursorflow.cli mcp'
