"""Local configuration for CursorFlow.

API keys are NEVER hardcoded or written to the repository or config.json.
Keys are read from Windows User / process environment variables (e.g.
``GEMINI_API_KEY``, ``OPENAI_API_KEY``, ``ANTHROPIC_API_KEY``,
``OPENROUTER_API_KEY``, ``CURSORFLOW_API_KEY``).
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

CONFIG_DIR = Path.home() / ".config" / "cursorflow"
CONFIG_FILE = CONFIG_DIR / "config.json"

ENV_KEYS: dict[str, str] = {
    "gemini": "GEMINI_API_KEY",
    "openai": "OPENAI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
    "groq": "GROQ_API_KEY",
    "deepseek": "DEEPSEEK_API_KEY",
    "mistral": "MISTRAL_API_KEY",
    "custom": "CURSORFLOW_API_KEY",
}


def set_user_env_key(env_name: str, value: str) -> bool:
    """Persist an API key in the current process and Windows HKCU\\Environment."""
    clean = value.strip()
    if not env_name or not clean:
        return False
    os.environ[env_name] = clean
    if sys.platform != "win32":
        return True
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Environment", 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, env_name, 0, winreg.REG_SZ, clean)
        return True
    except OSError:
        return False


def _read_user_env(env_name: str) -> str:
    val = os.environ.get(env_name, "").strip()
    if val or sys.platform != "win32":
        return val
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Environment", 0, winreg.KEY_READ) as key:
            reg_val, _kind = winreg.QueryValueEx(key, env_name)
            return str(reg_val).strip()
    except OSError:
        return ""


@dataclass
class CursorFlowConfig:
    mode: str = "dry-run"
    provider: str = "gemini"
    model: str = "gemini-2.5-flash"
    cursor_style: str = "apple-black"
    loading_style: str = "liquid-blue"
    custom_base_url: str = ""
    require_confirm_delete: bool = True
    require_confirm_payment: bool = True
    require_confirm_send: bool = True
    require_confirm_credentials: bool = True
    block_untrusted_links: bool = True
    fast_mode: bool = True
    onboarding_done: bool = False
    file_access_granted: bool = False
    capsule_x: int | None = None
    capsule_y: int | None = None
    connected_apps: list[str] = field(default_factory=lambda: ["antigravity"])

    def save(self, path: Path | None = None) -> Path:
        target = path or CONFIG_FILE
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
        return target

    @classmethod
    def load(cls, path: Path | None = None) -> "CursorFlowConfig":
        target = path or CONFIG_FILE
        if not target.is_file():
            return cls()
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()
        if not isinstance(raw, dict):
            return cls()
        valid = {k: v for k, v in raw.items() if k in cls.__dataclass_fields__}
        cfg = cls(**valid)
        if cfg.mode not in ("dry-run", "guide", "live"):
            cfg.mode = "dry-run"
        return cfg

    def env_key_name(self, provider: str | None = None) -> str | None:
        return ENV_KEYS.get((provider or self.provider).lower(), "CURSORFLOW_API_KEY")

    def has_api_key(self, provider: str | None = None) -> bool:
        prov = (provider or self.provider).lower()
        if prov in ("ollama", "lmstudio"):
            return True
        name = self.env_key_name(prov)
        return bool(name and _read_user_env(name))

    def get_api_key(self, provider: str | None = None) -> str | None:
        name = self.env_key_name(provider)
        if not name:
            return None
        val = _read_user_env(name)
        return val or None
