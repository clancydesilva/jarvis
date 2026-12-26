"""Manage Windows startup registry entry (HKCU Run) for Jarvis."""

from __future__ import annotations

import argparse
import sys
import winreg
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from jarvis.config import DEFAULT_CONFIG_PATH, load_config, save_config  # noqa: E402

RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "JarvisGemini"


def _startup_command() -> str:
    pythonw = ROOT / ".venv" / "Scripts" / "pythonw.exe"
    script = ROOT / "run_jarvis.py"
    return f'"{pythonw}" "{script}" --hidden'


def enable(cfg_path: Path) -> None:
    cmd = _startup_command()
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, VALUE_NAME, 0, winreg.REG_SZ, cmd)
    cfg = load_config(cfg_path)
    cfg.setdefault("startup", {})["run_on_windows_startup"] = True
    save_config(cfg, cfg_path)
    print(f"Enabled startup entry '{VALUE_NAME}': {cmd}")


def disable(cfg_path: Path) -> None:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, VALUE_NAME)
        print(f"Removed startup entry '{VALUE_NAME}'.")
    except FileNotFoundError:
        print(f"Startup entry '{VALUE_NAME}' was not present.")
    cfg = load_config(cfg_path)
    cfg.setdefault("startup", {})["run_on_windows_startup"] = False
    save_config(cfg, cfg_path)


def status() -> None:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_READ) as key:
            value, _ = winreg.QueryValueEx(key, VALUE_NAME)
        print(f"ENABLED: {VALUE_NAME} -> {value}")
    except FileNotFoundError:
        print(f"DISABLED: {VALUE_NAME} is not registered.")


def main() -> int:
    parser = argparse.ArgumentParser(description="Configure Jarvis to launch on Windows startup")
    parser.add_argument("action", choices=("enable", "disable", "status"))
    parser.add_argument("--config", type=str, default=str(DEFAULT_CONFIG_PATH))
    args = parser.parse_args()
    cfg_path = Path(args.config)

    if args.action == "enable":
        enable(cfg_path)
    elif args.action == "disable":
        disable(cfg_path)
    else:
        status()
    return 0


if __name__ == "__main__":
    sys.exit(main())
