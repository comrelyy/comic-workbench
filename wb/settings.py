"""Model profiles and prompt templates, persisted as JSON."""
import json
import os
from pathlib import Path

from wb.templates import DEFAULT_CHARACTER_PROMPT, DEFAULT_PAGE_PROMPT, DEFAULT_STORYBOARD


def settings_path() -> Path:
    return Path(os.environ.get("WB_SETTINGS") or "~/.config/comic-workbench/settings.json").expanduser()


def default_settings() -> dict:
    return {
        "profiles": [{"name": "本机 Ollama", "base_url": "http://127.0.0.1:11434/v1",
                      "model": "", "api_key": "", "unload": "ollama"}],
        "active": "本机 Ollama",
        "templates": {
            "storyboard": DEFAULT_STORYBOARD,
            "page_prompt": DEFAULT_PAGE_PROMPT,
            "character_prompt": DEFAULT_CHARACTER_PROMPT,
        },
    }


def load_settings() -> dict:
    p = settings_path()
    if not p.exists():
        return default_settings()
    return json.loads(p.read_text(encoding="utf-8"))


def save_settings(s: dict) -> None:
    p = settings_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(s, ensure_ascii=False, indent=2), encoding="utf-8")


def active_profile(s: dict) -> dict:
    for p in s["profiles"]:
        if p["name"] == s["active"]:
            return p
    raise KeyError(f"active profile not found: {s['active']}")
