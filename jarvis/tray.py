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
    """Generate a dark carbon rounded badge with an Age of Ultron amber J.A.R.V.I.S. core."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Dark obsidian carbon rounded square badge with subtle amber rim
    pad = max(2, size // 16)
    radius = max(8, size // 4)
    draw.rounded_rectangle(
        (pad, pad, size - pad, size - pad),
        radius=radius,
        fill=(18, 16, 14, 255),
        outline=(255, 140, 26, 210),
        width=max(2, size // 28),
    )

    cx = size / 2.0
    cy = size / 2.0

    # Outer segmented HUD arcs
    r_outer = size * 0.34
    box_o = (cx - r_outer, cy - r_outer, cx + r_outer, cy + r_outer)
    for start, end in ((15, 85), (115, 185), (215, 290), (315, 355)):
        draw.arc(box_o, start=start, end=end, fill=(255, 140, 26, 220), width=max(2, size // 26))

    # Inner orbital ring
    r_mid = size * 0.22
    box_m = (cx - r_mid, cy - r_mid, cx + r_mid, cy + r_mid)
    for start, end in ((0, 120), (160, 270), (300, 345)):
        draw.arc(box_m, start=start, end=end, fill=(255, 195, 95, 235), width=max(1, size // 32))

    # Soft solar amber halo + radiant nucleus
    r_halo = size * 0.14
    draw.ellipse((cx - r_halo, cy - r_halo, cx + r_halo, cy + r_halo), fill=(255, 140, 26, 120))
    r_core = size * 0.085
    draw.ellipse((cx - r_core, cy - r_core, cx + r_core, cy + r_core), fill=(255, 240, 200, 255))

    # Orbital neural nodes
    for nx, ny in ((cx, cy - r_outer), (cx + r_mid, cy), (cx - r_mid, cy)):
        rn = max(1, size // 28)
        draw.ellipse((nx - rn, ny - rn, nx + rn, ny + rn), fill=(255, 215, 130, 255))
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
        on_toggle_startup: Callable[[], None] | None = None,
        is_startup_cb: Callable[[], bool] | None = None,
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
        self._on_toggle_startup = on_toggle_startup
        self._is_startup_cb = is_startup_cb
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
            pystray.MenuItem(
                "Run on Windows Startup",
                lambda icon, item: self._on_toggle_startup() if self._on_toggle_startup else None,
                checked=lambda item: bool(self._is_startup_cb()) if self._is_startup_cb else False,
            ),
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
            "J.A.R.V.I.S.",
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
