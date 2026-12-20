"""Local configuration for CursorFlow.

API keys are NEVER hardcoded or written to the repository. Keys are read from
standard environment variables first (e.g. ``GEMINI_API_KEY``, ``OPENAI_API_KEY``,
``ANTHROPIC_API_KEY``, ``OPENROUTER_API_KEY``), with optional local overrides in
``~/.config/cursorflow/config.json``.
"""

from __future__ import annotations

import json
import os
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
        return ENV_KEYS.get((provider or self.provider).lower())

    def has_api_key(self, provider: str | None = None) -> bool:
        prov = (provider or self.provider).lower()
        if prov in ("ollama", "lmstudio"):
            return True
        name = self.env_key_name(prov)
        if not name:
            return False
        return bool(os.environ.get(name, "").strip())

    def get_api_key(self, provider: str | None = None) -> str | None:
        name = self.env_key_name(provider)
        if not name:
            return None
        val = os.environ.get(name, "").strip()
        return val or None
