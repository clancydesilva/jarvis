"""System tray icon controller for Jarvis."""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Callable

from PIL import Image, ImageDraw
import pystray

log = logging.getLogger("jarvis.tray")


def create_tray_icon_image(size: int = 64) -> Image.Image:
    """Generate a crisp dark rounded badge with a 4-point Gemini sparkle."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Dark rounded square badge
    pad = max(2, size // 16)
    radius = max(8, size // 4)
    draw.rounded_rectangle(
        (pad, pad, size - pad, size - pad),
        radius=radius,
        fill=(24, 25, 28, 255),
        outline=(138, 180, 248, 200),
        width=max(2, size // 24),
    )

    # 4-point Gemini sparkle star
    cx = size / 2.0
    cy = size / 2.0
    outer = size * 0.30
    inner = size * 0.085
    points = [
        (cx, cy - outer),
        (cx + inner, cy - inner),
        (cx + outer, cy),
        (cx + inner, cy + inner),
        (cx, cy + outer),
        (cx - inner, cy + inner),
        (cx - outer, cy),
        (cx - inner, cy - inner),
    ]
    draw.polygon(points, fill=(138, 180, 248, 255))

    # Small highlight dot near top-right
    r = max(2, size // 18)
    hx = cx + size * 0.22
    hy = cy - size * 0.22
    draw.ellipse((hx - r, hy - r, hx + r, hy + r), fill=(196, 181, 253, 255))
    return img


class TrayController:
    """Wraps pystray icon running detached on a background thread."""

    def __init__(
        self,
        *,
        config_path: Path,
        on_toggle: Callable[[], None],
        on_toggle_pin: Callable[[], None],
        is_pinned_cb: Callable[[], bool],
        on_open_history: Callable[[], None] | None = None,
        on_new_chat: Callable[[], None],
        on_reload: Callable[[], None],
        on_reset_position: Callable[[], None],
        on_quit: Callable[[], None],
    ) -> None:
        self._config_path = config_path
        self._on_toggle = on_toggle
        self._on_toggle_pin = on_toggle_pin
        self._is_pinned_cb = is_pinned_cb
        self._on_open_history = on_open_history
        self._on_new_chat = on_new_chat
        self._on_reload = on_reload
        self._on_reset_position = on_reset_position
        self._on_quit = on_quit
        self._icon: pystray.Icon | None = None

    def _open_config(self) -> None:
        try:
            if hasattr(os, "startfile"):
                os.startfile(str(self._config_path))
        except Exception:
            log.exception("Failed to open config file: %s", self._config_path)

    def _build_menu(self) -> pystray.Menu:
        return pystray.Menu(
            pystray.MenuItem(
                "Show / Hide Gemini",
                lambda icon, item: self._on_toggle(),
                default=True,
            ),
            pystray.MenuItem(
                "Pin Window",
                lambda icon, item: self._on_toggle_pin(),
                checked=lambda item: self._is_pinned_cb(),
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                "Open Chat History",
                lambda icon, item: self._on_open_history() if self._on_open_history else None,
            ),
            pystray.MenuItem("New Chat", lambda icon, item: self._on_new_chat()),
            pystray.MenuItem("Reload", lambda icon, item: self._on_reload()),
            pystray.MenuItem(
                "Reset Position",
                lambda icon, item: self._on_reset_position(),
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Open config.json", lambda icon, item: self._open_config()),
            pystray.MenuItem("Quit Jarvis", lambda icon, item: self._on_quit()),
        )

    def start(self) -> None:
        if self._icon is not None:
            return
        image = create_tray_icon_image(64)
        self._icon = pystray.Icon(
            "Jarvis",
            image,
            "Jarvis · Gemini",
            menu=self._build_menu(),
        )
        self._icon.run_detached()
        log.info("System tray icon started")

    def stop(self) -> None:
        if self._icon is not None:
            try:
                self._icon.stop()
            except Exception:
                log.exception("Error stopping tray icon")
            self._icon = None
