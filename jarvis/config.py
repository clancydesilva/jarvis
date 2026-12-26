"""Configuration management for Jarvis."""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import sys
from typing import Any

IS_FROZEN: bool = bool(getattr(sys, "frozen", False))
BUNDLE_DIR: Path = (
    Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
    if IS_FROZEN
    else Path(__file__).resolve().parent.parent
)
USER_DATA_DIR: Path = (
    (Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "Jarvis").resolve()
    if IS_FROZEN
    else BUNDLE_DIR
)
BASE_DIR: Path = USER_DATA_DIR
DEFAULT_CONFIG_PATH: Path = USER_DATA_DIR / "config.json"

DEFAULT_CONFIG: dict[str, Any] = {
    "mode": "api",
    "web": {
        "url": "https://gemini.google.com/app",
        "profile_dir": "data/webview2_profile",
        "auto_focus_input": True,
        "collapse_sidebar": False,
    },
    "api": {
        "gemini_api_key": "YOUR_GEMINI_API_KEY_HERE",
        "model": "gemini-3.5-flash-lite",
        "models": [
            "gemini-3.5-flash-lite",
            "gemini-3.5-flash",
            "gemini-4-helium",
            "gemini-helium",
        ],
        "chats_file": "data/chats.json",
        "system_prompt": "You are Jarvis, a concise and helpful Windows desktop assistant.",
    },
    "providers": {
        "active": "gemini",
        "gemini": {
            "type": "gemini",
            "api_key": "",
            "model": "gemini-3.5-flash-lite",
            "models": [
                "gemini-3.5-flash-lite",
                "gemini-3.5-flash",
                "gemini-4-helium",
                "gemini-helium",
            ],
        },
        "claude": {
            "type": "anthropic",
            "base_url": "https://api.anthropic.com/v1",
            "api_key": "YOUR_ANTHROPIC_API_KEY_HERE",
            "model": "claude-sonnet-4-5",
            "models": [
                "claude-sonnet-4-5",
                "claude-opus-4-1",
                "claude-3-5-haiku-latest",
            ],
        },
        "deepseek": {
            "type": "openai_compatible",
            "base_url": "https://api.deepseek.com/v1",
            "api_key": "YOUR_DEEPSEEK_API_KEY_HERE",
            "model": "deepseek-chat",
            "models": [
                "deepseek-chat",
                "deepseek-reasoner",
            ],
        },
        "openai": {
            "type": "openai_compatible",
            "base_url": "https://api.openai.com/v1",
            "api_key": "YOUR_OPENAI_API_KEY_HERE",
            "model": "gpt-4.1-mini",
            "models": [
                "gpt-4.1-mini",
                "gpt-4.1",
                "o4-mini",
            ],
        },
        "openrouter": {
            "type": "openai_compatible",
            "base_url": "https://openrouter.ai/api/v1",
            "api_key": "YOUR_OPENROUTER_API_KEY_HERE",
            "model": "anthropic/claude-sonnet-4.5",
            "models": [
                "anthropic/claude-sonnet-4.5",
                "deepseek/deepseek-chat",
                "openai/gpt-4.1-mini",
            ],
        },
        "ollama": {
            "type": "openai_compatible",
            "base_url": "http://localhost:11434/v1",
            "api_key": "ollama",
            "model": "llama3.2",
            "models": [
                "llama3.2",
                "qwen2.5-coder",
            ],
        },
    },
    "agent": {
        "enabled": False,
        "workspace_dir": "",
        "permission_mode": "ask",
        "deny_patterns": [
            "run_command(rm -rf *)",
            "run_command(Remove-Item *-Recurse*-Force*)",
        ],
    },
    "hotkey": {
        "trigger_mode": "press_and_hold",
        "hold_threshold_ms": 300,
        "copilot_key": {
            "enabled": True,
            "modifiers": None,
            "vk_code": 134,
            "vk_name": "VK_F23",
            "scan_code": None,
            "suppress_os_default": True,
        },
        "fallback_hotkey": {
            "enabled": True,
            "modifiers": ["ctrl", "alt"],
            "vk_code": 71,
            "vk_name": "G",
            "suppress_os_default": True,
        },
    },
    "window": {
        "anchor": "bottom_right",
        "width": 480,
        "compact_height": 64,
        "expanded_height": 460,
        "height": 460,
        "margin_left": 12,
        "margin_right": 12,
        "margin_bottom": 12,
        "dpi_scale_dimensions": True,
        "start_compact": True,
        "animate_expand": True,
        "always_on_top": True,
        "auto_hide_on_blur": True,
        "hide_on_escape": True,
        "start_hidden": False,
        "rounded_corners": True,
        "frameless": True,
        "show_control_bar": True,
    },
    "startup": {
        "run_on_windows_startup": False,
    },
}


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Recursively merge override onto a copy of base."""
    result = copy.deepcopy(base)
    for key, value in override.items():
        if (
            key in result
            and isinstance(result[key], dict)
            and isinstance(value, dict)
        ):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def load_config(path: Path | str | None = None) -> dict[str, Any]:
    """Load config.json deep-merged onto DEFAULT_CONFIG."""
    cfg_path = Path(path) if path is not None else DEFAULT_CONFIG_PATH
    if not cfg_path.exists():
        return copy.deepcopy(DEFAULT_CONFIG)
    with cfg_path.open("r", encoding="utf-8") as fh:
        raw = json.load(fh)
    if not isinstance(raw, dict):
        raise ValueError(f"Config file must contain a JSON object: {cfg_path}")
    return _deep_merge(DEFAULT_CONFIG, raw)


def save_config(cfg: dict[str, Any], path: Path | str | None = None) -> None:
    """Save configuration as formatted JSON."""
    cfg_path = Path(path) if path is not None else DEFAULT_CONFIG_PATH
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    with cfg_path.open("w", encoding="utf-8") as fh:
        json.dump(cfg, fh, indent=2)
        fh.write("\n")


def resolve_path(relative_or_abs: str | Path) -> Path:
    """Resolve a mutable user-data path relative to USER_DATA_DIR if not absolute."""
    p = Path(relative_or_abs)
    if p.is_absolute():
        return p
    return (USER_DATA_DIR / p).resolve()


def resolve_asset(relative_or_abs: str | Path) -> Path:
    """Resolve a bundled read-only asset path relative to BUNDLE_DIR if not absolute."""
    p = Path(relative_or_abs)
    if p.is_absolute():
        return p
    return (BUNDLE_DIR / p).resolve()


def ensure_config_file(path: Path | str | None = None) -> Path:
    """Ensure config.json exists on disk (used on first launch of frozen EXE)."""
    cfg_path = Path(path) if path is not None else DEFAULT_CONFIG_PATH
    if not cfg_path.exists():
        save_config(copy.deepcopy(DEFAULT_CONFIG), cfg_path)
    return cfg_path
