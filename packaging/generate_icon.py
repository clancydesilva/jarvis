"""Generate multi-resolution Windows .ico icon from the J.A.R.V.I.S. tray badge."""

from __future__ import annotations

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from jarvis.tray import create_tray_icon_image  # noqa: E402


def main() -> int:
    out_path = ROOT / "assets" / "jarvis.ico"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img = create_tray_icon_image(256)
    img.save(
        out_path,
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print(f"Generated {out_path} ({out_path.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
