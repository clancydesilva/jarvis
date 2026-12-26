"""Windows Startup (HKCU Run) helper supporting both dev and frozen EXE builds."""

from __future__ import annotations

from pathlib import Path
import sys
import winreg

from jarvis.config import DEFAULT_CONFIG_PATH, IS_FROZEN, load_config, save_config

RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "JarvisGemini"


def startup_command() -> str:
    """Return the command line registered for Windows startup."""
    if IS_FROZEN:
        return f'"{Path(sys.executable).resolve()}" --hidden'
    root = Path(__file__).resolve().parent.parent
    pythonw = root / ".venv" / "Scripts" / "pythonw.exe"
    script = root / "run_jarvis.py"
    return f'"{pythonw}" "{script}" --hidden'


def is_startup_enabled() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_READ) as key:
            winreg.QueryValueEx(key, VALUE_NAME)
        return True
    except FileNotFoundError:
        return False


def get_startup_value() -> str | None:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_READ) as key:
            value, _ = winreg.QueryValueEx(key, VALUE_NAME)
        return str(value)
    except FileNotFoundError:
        return None


def enable_startup(cfg_path: Path | None = None) -> str:
    cmd = startup_command()
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, VALUE_NAME, 0, winreg.REG_SZ, cmd)
    target = cfg_path or DEFAULT_CONFIG_PATH
    cfg = load_config(target)
    cfg.setdefault("startup", {})["run_on_windows_startup"] = True
    save_config(cfg, target)
    return cmd


def disable_startup(cfg_path: Path | None = None) -> None:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, VALUE_NAME)
    except FileNotFoundError:
        pass
    target = cfg_path or DEFAULT_CONFIG_PATH
    cfg = load_config(target)
    cfg.setdefault("startup", {})["run_on_windows_startup"] = False
    save_config(cfg, target)


def toggle_startup(cfg_path: Path | None = None) -> bool:
    if is_startup_enabled():
        disable_startup(cfg_path)
        return False
    enable_startup(cfg_path)
    return True
