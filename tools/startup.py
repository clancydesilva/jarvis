"""Manage Windows startup registry entry (HKCU Run) for Jarvis."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from jarvis.config import DEFAULT_CONFIG_PATH  # noqa: E402
from jarvis.startup_utils import (  # noqa: E402
    VALUE_NAME,
    disable_startup,
    enable_startup,
    get_startup_value,
)


def main() -> int:
    parser = argparse.ArgumentParser(description="Configure Jarvis to launch on Windows startup")
    parser.add_argument("action", choices=("enable", "disable", "status"))
    parser.add_argument("--config", type=str, default=str(DEFAULT_CONFIG_PATH))
    args = parser.parse_args()
    cfg_path = Path(args.config)

    if args.action == "enable":
        cmd = enable_startup(cfg_path)
        print(f"Enabled startup entry '{VALUE_NAME}': {cmd}")
    elif args.action == "disable":
        disable_startup(cfg_path)
        print(f"Disabled startup entry '{VALUE_NAME}'.")
    else:
        val = get_startup_value()
        if val is not None:
            print(f"ENABLED: {VALUE_NAME} -> {val}")
        else:
            print(f"DISABLED: {VALUE_NAME} is not registered.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
