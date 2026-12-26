"""CLI entry point for J.A.R.V.I.S."""

from __future__ import annotations

import argparse
import sys

from jarvis.app import run_app


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="J.A.R.V.I.S. - Floating AI Quick-View for Windows")
    parser.add_argument(
        "--config",
        type=str,
        default=None,
        help="Path to custom config.json (default: %%LOCALAPPDATA%%\\Jarvis\\config.json when packaged)",
    )
    parser.add_argument(
        "--hidden",
        action="store_true",
        help="Start hidden in the system tray (used for Windows startup)",
    )
    parser.add_argument(
        "--smoke-test",
        action="store_true",
        help="Initialize popup, write geometry diagnostics, and exit cleanly",
    )
    parser.add_argument(
        "--smoke-out",
        type=str,
        default=None,
        help="Optional file path to write smoke-test diagnostics (useful for windowed EXE)",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Enable verbose debug logging",
    )
    args = parser.parse_args(argv)
    return run_app(
        config_path=args.config,
        start_hidden_override=args.hidden,
        smoke_test=args.smoke_test,
        smoke_out=args.smoke_out,
        debug=args.debug,
    )


if __name__ == "__main__":
    sys.exit(main())
