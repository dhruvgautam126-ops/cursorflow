# CursorFlow

> **Minimalist, safety-first AI desktop companion cursor, Wispr Flow–style voice capsule & universal MCP hub** — connect **Google Antigravity, Claude Desktop, Claude Code, Cursor IDE, VS Code / Copilot, Zed, Windsurf, Gemini, OpenAI / ChatGPT, Anthropic Claude, OpenRouter (free & paid), Groq, DeepSeek, Mistral, Ollama, LM Studio**, and any custom OpenAI-compatible LLM API gateway.

![Theme](https://img.shields.io/badge/theme-black_%2F_white_%2F_red-EF4444?style=flat-square)
![MCP Ready](https://img.shields.io/badge/protocol-MCP-111113?style=flat-square)
![Voice](https://img.shields.io/badge/voice-continuous_capsule-3B82F6?style=flat-square)
![Safety First](https://img.shields.io/badge/default_mode-dry--run-DC2626?style=flat-square)
![Platform](https://img.shields.io/badge/platform-Windows-09090B?style=flat-square)

---

## Features

### 1. Natural-Language Desktop Commands
Type or speak everyday commands — CursorFlow parses them accurately instead of failing on phrases:
- `open YouTube in Chrome`
- `open GitHub in Edge` / `open chatgpt.com in Firefox`
- `search lo-fi music on YouTube` / `search python tutorials on Google`
- `search cursorflow on GitHub in Chrome`
- `open Google and open YouTube` (chained commands)
- `open notepad`, `open calculator`, `open vs code`, `open explorer` (plus automatic Start Menu / Desktop shortcut lookup)
- Any conversational or complex prompt routes straight to your connected **LLM API Gateway**.

### 2. Wispr Flow–Style Minimal Voice Capsule
- True rounded oval pill hovering above every window (`HWND_TOPMOST` re-asserted cleanly without stealing focus).
- Remembers its dragged desktop position and collapses down to a tiny floating nub (`–` / `+`).
- **Live voice amplitude box** (11 smoothed bars reacting to your microphone level).
- **Continuous listening** via Windows built-in `System.Speech` (`RecognizeMode::Multiple`) — zero extra pip packages required. Say *"open Google"*, then *"open YouTube"*, and it keeps listening until you click **■** or press **`Esc`**.

### 3. Action-Aware Minimalist Cursors
- **Blue Liquid Bubble Loader (`LOADING`)**: Organic glossy blue bubble with an orbiting inner pointer while connecting or thinking.
- **Small Apple-Style Black Rounded Pointer (`READY`)**: Smooth rounded edges with a crisp white rim (plus selectable **Stealth White** and **Crimson Edge** styles).
- **Monochrome Signal-Red / White / Black States**: `FLOW` trail dots, `CLICK` / `DOUBLE` ripples, `MENU`, `DRAG` lock reticle, `SCROLL UP`/`DOWN` wheel capsule, `TYPING` I-beam, `SHORTCUT` keycap, `CONFIRM PAY?` warning ring, and `DONE` checkmark.
- Asynchronous 60 FPS Bezier gliding with quantized sprite caching for fast, low-CPU responsiveness.

### 4. Built-in API Connector (Windows User Env Security)
- One-click presets for **Gemini**, **OpenRouter (free tier)**, **Groq**, **OpenAI**, **Ollama (local)**, and **Custom OpenAI-Compatible Gateways**.
- API keys entered in the UI are saved **only** to your Windows User environment (`HKCU\Environment`) — never written to `config.json` or committed to Git.
- Live **Test Connection (ms)** latency check.

### 5. Auto-Connect MCP Hub (20 AI Apps & Providers)
- First-run read-only discovery scan (explicit user permission prompt) detects installed AI apps via standard config folders, Start Menu/Desktop shortcuts, and Windows Store packages.
- One-click MCP setup with automatic `*.cursorflow.bak` backups for **Google Antigravity**, **Claude Desktop**, **Claude Code**, **Cursor IDE**, **VS Code / Copilot**, **Zed**, **Windsurf**, **Gemini CLI**, **Continue.dev**, and **LM Studio**.
- Exposes **10 MCP tools**: `cursorflow_status`, `cursorflow_observe`, `cursorflow_check_safety`, `cursorflow_run_task`, `cursorflow_act`, `cursorflow_run_agent`, `cursorflow_auto_connect`, `cursorflow_list_connectors`, `cursorflow_mcp_config`, `cursorflow_preview_cursor`.
- Includes a **vision-action desktop agent loop** (`cursorflow/agent.py`) that captures screenshots, requests validated actions (`click`, `double`, `right_click`, `drag`, `scroll`, `type`, `press`, `hold`, `wait`, `done`), checks every step through Safety Guard, animates the cursor overlay, and stops on `done`, `max_steps`, or Double-Escape (`Esc ×2`).

### 6. Safety Guard & Double-Escape Stop
- Defaults to **`dry-run`** mode.
- Always asks **Allow / Cancel** confirmation before **payments**, **deletes**, **external sends**, or **credential inputs**, and blocks dangerous URL schemes (`javascript:`, `vbscript:`, `data:`, `file://`) and raw-IP admin / executable URLs.
- Press **`Esc` twice within 1 second** anywhere on Windows for immediate emergency stop.

---

## Quick Start

```powershell
# Launch the desktop app (or double-click CursorFlow on your Desktop)
.\launch.bat

# Launch only the Wispr Flow–style floating voice capsule
python -m cursorflow.cli capsule

# Preview every cursor design & animation live on screen
python -m cursorflow.cli demo-cursor

# Scan installed AI apps on this PC
python -m cursorflow.cli scan

# Auto-connect Google Antigravity plugin & MCP
python -m cursorflow.cli auto-connect antigravity

# Run the standalone MCP server over stdio
python -m cursorflow.cli mcp

# Check provider API key status (env var names only, never prints values)
python -m cursorflow.cli doctor
```

## Run Tests

```powershell
pytest tests/test_cursorflow.py -v
```

## Repository Topics / Search Keywords

`cursorflow`, `mcp`, `mcp-server`, `ai-cursor`, `voice-capsule`, `wispr-flow-alternative`, `computer-use`, `antigravity`, `claude`, `claude-code`, `cursor-ide`, `vscode`, `copilot`, `gemini`, `chatgpt`, `openai`, `openrouter`, `groq`, `ollama`, `lm-studio`, `safety-first`, `windows`

## License

MIT License — see [LICENSE](LICENSE).
