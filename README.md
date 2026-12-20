# CursorFlow

> **Minimalist, safety-first AI desktop companion cursor & universal MCP hub** — connect **Antigravity, Gemini, Claude, Claude Code, ChatGPT / OpenAI, Cursor IDE, Windsurf, VS Code, Cline, Roo Code, Continue, Zed, OpenRouter (free & paid), Groq, DeepSeek, Mistral, Ollama, LM Studio**, and any custom OpenAI-compatible gateway.

![Monochrome Red White Black](https://img.shields.io/badge/theme-black_%2F_white_%2F_red-EF4444?style=flat-square)
![MCP Ready](https://img.shields.io/badge/protocol-MCP-111113?style=flat-square)
![Safety First](https://img.shields.io/badge/default_mode-dry--run-DC2626?style=flat-square)
![Platform](https://img.shields.io/badge/platform-Windows-09090B?style=flat-square)

---

## Highlights

- **Ultra-Minimal Monochrome UI** — Obsidian black, crisp white, and signal red palette inspired by modern developer tools.
- **Original Action-Aware Cursor Designs**:
  - **Liquid Bubble Loading State**: Smooth organic blue liquid bubble with an inner animated pointer dot when connecting or thinking.
  - **Minimal Black Rounded Pointer**: Small, smooth-edged Apple-style black cursor with a hairline white rim for everyday precision.
  - **Signal-Red Click Ripples**, **Scroll Wheel Capsule**, **I-Beam Caret**, **Drag Lock Reticle**, **Keycap Badge**, **Done Checkmark**, and **Error Alert Ring**.
  - **60 FPS Asynchronous Bezier Flow**: Glides smoothly across the screen without blocking your real mouse or stealing focus.
- **Safety Guard (No Random Clicks / No Data Loss)**:
  - Always defaults to **`dry-run`** mode.
  - Explicit **Allow / Cancel confirmation prompt** before any **delete**, **payment/checkout**, **external send/email**, **credential input**, or **suspicious link / admin backend** action.
  - Press **`Esc`** twice to stop immediately.
- **18 Built-in AI App & Provider Connectors**:
  - One-click MCP config snippets and provider setup for:
    - **IDEs & Agents**: Google Antigravity, Claude Desktop, Claude Code, Cursor IDE, Windsurf, VS Code (MCP), Cline, Roo Code, Continue.dev, Zed
    - **AI Providers & Gateways**: Google Gemini, OpenAI / ChatGPT, Anthropic Claude, OpenRouter (free tier supported), Groq, DeepSeek, Mistral, Ollama (local), LM Studio (local), Custom OpenAI-compatible Gateway
  - Uses your environment variables / local config — **never hardcodes API keys**.

## Quick Start

```powershell
# Launch the CursorFlow desktop app
.\launch.bat

# Or from Python
python -m cursorflow.cli ui

# Preview every cursor animation (liquid bubble + black rounded pointer + actions)
python -m cursorflow.cli demo-cursor

# Run the standalone MCP server
python -m cursorflow.cli mcp

# List all 18 supported AI connectors
python -m cursorflow.cli connect
```

## GitHub Release Keywords / Topics

`cursorflow`, `mcp`, `mcp-server`, `computer-use`, `ai-cursor`, `claude`, `claude-code`, `antigravity`, `gemini`, `chatgpt`, `openai`, `openrouter`, `ollama`, `lm-studio`, `windsurf`, `vscode`, `cline`, `desktop-automation`, `safety-first`, `windows`

## Security

- Default mode is `dry-run` (no live input injection).
- API keys are read from standard environment variables (`GEMINI_API_KEY`, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `OPENROUTER_API_KEY`, `GROQ_API_KEY`, `DEEPSEEK_API_KEY`, `MISTRAL_API_KEY`) or saved locally in `~/.config/cursorflow/config.json` (git-ignored).
- All destructive or financial actions require explicit user confirmation.
