"""Low-level Win32 keyboard hook (WH_KEYBOARD_LL) and dual-signal press/hold chord matcher."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import logging
import sys
import threading
import time
from typing import Any, Callable

from jarvis.win32_utils import get_foreground_hwnd, send_menu_mask_key

log = logging.getLogger("jarvis.hotkey")

WH_KEYBOARD_LL = 13
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_QUIT = 0x0012

VK_ESCAPE = 0x1B
VK_APPS = 0x5D     # 93 — paired Menu key sent by Copilot key firmware on this laptop
VK_F23 = 0x86      # 134
VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_LSHIFT = 0xA0
VK_RSHIFT = 0xA1
VK_LCONTROL = 0xA2
VK_RCONTROL = 0xA3
VK_LMENU = 0xA4
VK_RMENU = 0xA5
VK_LWIN = 0x5B
VK_RWIN = 0x5C

MODIFIER_VKS: dict[str, tuple[int, ...]] = {
    "win": (VK_LWIN, VK_RWIN),
    "shift": (VK_LSHIFT, VK_RSHIFT, VK_SHIFT),
    "ctrl": (VK_LCONTROL, VK_RCONTROL, VK_CONTROL),
    "alt": (VK_LMENU, VK_RMENU, VK_MENU),
}

ALL_MODIFIER_VKS: set[int] = {
    VK_LWIN,
    VK_RWIN,
    VK_LSHIFT,
    VK_RSHIFT,
    VK_SHIFT,
    VK_LCONTROL,
    VK_RCONTROL,
    VK_CONTROL,
    VK_LMENU,
    VK_RMENU,
    VK_MENU,
}

VK_TO_MODIFIER: dict[int, str] = {
    VK_LWIN: "win",
    VK_RWIN: "win",
    VK_LSHIFT: "shift",
    VK_RSHIFT: "shift",
    VK_SHIFT: "shift",
    VK_LCONTROL: "ctrl",
    VK_RCONTROL: "ctrl",
    VK_CONTROL: "ctrl",
    VK_LMENU: "alt",
    VK_RMENU: "alt",
    VK_MENU: "alt",
}

LLKHF_INJECTED = 0x10
LRESULT = ctypes.c_ssize_t if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_long


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

if sys.platform == "win32":
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
    user32.SetWindowsHookExW.restype = wintypes.HHOOK

    user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
    user32.UnhookWindowsHookEx.restype = wintypes.BOOL

    user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
    user32.CallNextHookEx.restype = LRESULT

    user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
    user32.GetMessageW.restype = wintypes.BOOL

    user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.TranslateMessage.restype = wintypes.BOOL

    user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.DispatchMessageW.restype = LRESULT

    user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.PostThreadMessageW.restype = wintypes.BOOL

    user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    user32.GetAsyncKeyState.restype = ctypes.c_short

    kernel32.GetCurrentThreadId.argtypes = []
    kernel32.GetCurrentThreadId.restype = wintypes.DWORD

    kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    kernel32.GetModuleHandleW.restype = wintypes.HMODULE
else:
    user32 = None
    kernel32 = None


def normalize_modifiers(mods: list[str] | set[str] | tuple[str, ...]) -> frozenset[str]:
    """Normalize modifier names to lowercase canonical set."""
    mapping = {
        "win": "win",
        "lwin": "win",
        "rwin": "win",
        "super": "win",
        "meta": "win",
        "shift": "shift",
        "lshift": "shift",
        "rshift": "shift",
        "ctrl": "ctrl",
        "control": "ctrl",
        "lctrl": "ctrl",
        "rctrl": "ctrl",
        "alt": "alt",
        "menu": "alt",
        "lalt": "alt",
        "ralt": "alt",
    }
    out: set[str] = set()
    for m in mods:
        key = mapping.get(str(m).strip().lower())
        if key:
            out.add(key)
    return frozenset(out)


class ChordSpec:
    """Represents a single hotkey chord from config."""

    def __init__(self, name: str, cfg: dict[str, Any]) -> None:
        self.name = name
        self.enabled = bool(cfg.get("enabled", True))
        raw_mods = cfg.get("modifiers")
        # None (JSON null) means wildcard: match key regardless of active modifiers
        self.modifiers: frozenset[str] | None = (
            None if raw_mods is None else normalize_modifiers(raw_mods)
        )
        vk = cfg.get("vk_code")
        self.vk_code = int(vk) if vk is not None else None
        sc = cfg.get("scan_code")
        self.scan_code = int(sc) if sc is not None else None
        self.suppress_os_default = bool(cfg.get("suppress_os_default", True))

    def matches_key(self, vk_code: int, scan_code: int | None = None) -> bool:
        if not self.enabled:
            return False
        if self.vk_code is not None and vk_code != self.vk_code:
            return False
        if self.scan_code is not None and scan_code is not None and scan_code != self.scan_code:
            return False
        return self.vk_code is not None or self.scan_code is not None

    def matches_modifiers(self, active_mods: frozenset[str]) -> bool:
        if self.modifiers is None:
            return True
        return active_mods == self.modifiers


class ChordMatcher:
    """Unit-testable tap / hold / press_and_hold chord state machine."""

    def __init__(
        self,
        hotkey_cfg: dict[str, Any],
        on_toggle: Callable[[], None] | None = None,
        *,
        on_tap: Callable[[], None] | None = None,
        on_hold: Callable[[], None] | None = None,
        use_timers: bool = True,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.trigger_mode = str(hotkey_cfg.get("trigger_mode", "press_and_hold")).strip().lower()
        self.hold_threshold_ms = int(hotkey_cfg.get("hold_threshold_ms", 300))
        noop = lambda: None  # noqa: E731
        self.on_toggle = on_toggle or on_tap or noop
        self.on_tap = on_tap or self.on_toggle
        self.on_hold = on_hold or self.on_toggle
        self._use_timers = use_timers
        self._clock = clock or time.monotonic

        self.chords: list[ChordSpec] = []
        for name in ("copilot_key", "fallback_hotkey"):
            raw = hotkey_cfg.get(name)
            if isinstance(raw, dict) and raw.get("enabled", False):
                self.chords.append(ChordSpec(name, raw))

        self._lock = threading.Lock()
        self._held: dict[str, dict[str, Any]] = {}
        self._copilot_pending: dict[str, Any] | None = None

    def _find_matching_chord(
        self,
        vk_code: int,
        scan_code: int | None,
        active_mods: frozenset[str],
    ) -> ChordSpec | None:
        for chord in self.chords:
            if chord.matches_key(vk_code, scan_code) and chord.matches_modifiers(active_mods):
                return chord
        return None

    def _find_held_by_key(self, vk_code: int, scan_code: int | None) -> tuple[str, ChordSpec] | None:
        for chord in self.chords:
            if chord.name not in self._held:
                continue
            if chord.vk_code is not None and vk_code == chord.vk_code:
                return chord.name, chord
            if chord.matches_key(vk_code, scan_code):
                return chord.name, chord
        return None

    @staticmethod
    def _cancel_timer(timer: threading.Timer | None) -> None:
        if timer is not None:
            timer.cancel()

    def _cleanup_copilot_pending(self) -> None:
        with self._lock:
            p = self._copilot_pending
            if p is not None and p["triggered"] and not p["has_apps"]:
                self._cancel_timer(p.get("fallback_timer"))
                self._cancel_timer(p.get("hold_timer"))
                self._cancel_timer(p.get("cleanup_timer"))
                self._copilot_pending = None

    def _schedule_copilot_cleanup_locked(self, p: dict[str, Any]) -> None:
        if not self._use_timers or p["has_apps"]:
            return
        self._cancel_timer(p.get("cleanup_timer"))
        ct = threading.Timer(0.22, self._cleanup_copilot_pending)
        ct.daemon = True
        p["cleanup_timer"] = ct
        ct.start()

    def _fire_copilot_fallback_tap(self) -> None:
        fire = False
        with self._lock:
            p = self._copilot_pending
            if p is not None and not p["has_apps"] and not p["triggered"]:
                p["triggered"] = True
                self._cancel_timer(p.get("hold_timer"))
                self._cancel_timer(p.get("cleanup_timer"))
                self._copilot_pending = None
                fire = True
        if fire:
            log.info("Copilot TAP")
            self.on_tap()

    def _fire_copilot_hold_timer(self) -> None:
        fire = False
        with self._lock:
            p = self._copilot_pending
            if p is not None and not p["triggered"]:
                p["triggered"] = True
                self._cancel_timer(p.get("fallback_timer"))
                self._schedule_copilot_cleanup_locked(p)
                fire = True
        if fire:
            log.info("Copilot HOLD threshold reached (%dms)", self.hold_threshold_ms)
            self.on_hold()

    def _fire_hold(self, chord_name: str) -> None:
        should_fire = False
        with self._lock:
            state = self._held.get(chord_name)
            if state is not None and not state["triggered"]:
                state["triggered"] = True
                should_fire = True
        if should_fire:
            log.info("Hold threshold reached for %s (%dms)", chord_name, self.hold_threshold_ms)
            if self.trigger_mode == "press_and_hold":
                self.on_hold()
            else:
                self.on_toggle()

    def _handle_press_and_hold_copilot(
        self,
        *,
        is_down: bool,
        vk_code: int,
        scan_code: int | None,
        active_mods: frozenset[str],
    ) -> tuple[bool, bool] | None:
        """Handle the exact dual-signal Copilot hardware sequence:

        Tap:  SHIFT+WIN+VK_F23 down/up -> VK_APPS (0x5D) down -> up (~47ms)
        Hold: SHIFT+WIN+VK_F23 down/up -> VK_APPS (0x5D) down -> bare VK_F23 down (~500ms) -> up -> VK_APPS up
        """
        # 1. Paired VK_APPS (0x5D) — only intercept if a Copilot F23 just fired
        if vk_code == VK_APPS:
            action: str | None = None
            with self._lock:
                p = self._copilot_pending
                if p is None:
                    return None
                now = self._clock()
                if is_down:
                    if not p["has_apps"] and (now - p["down_at"]) <= 0.25:
                        p["has_apps"] = True
                        p["last_at"] = now
                        self._cancel_timer(p.get("fallback_timer"))
                        p["fallback_timer"] = None
                        self._cancel_timer(p.get("cleanup_timer"))
                        p["cleanup_timer"] = None
                        if self._use_timers and not p["triggered"] and p.get("hold_timer") is None:
                            ht = threading.Timer(
                                self.hold_threshold_ms / 1000.0,
                                self._fire_copilot_hold_timer,
                            )
                            ht.daemon = True
                            p["hold_timer"] = ht
                            ht.start()
                        return (True, False)
                    if p["has_apps"]:
                        return (True, False)
                    return None
                else:
                    if not p["has_apps"]:
                        return None
                    self._cancel_timer(p.get("fallback_timer"))
                    self._cancel_timer(p.get("hold_timer"))
                    self._cancel_timer(p.get("cleanup_timer"))
                    dur_ms = (now - p["down_at"]) * 1000.0
                    already = bool(p["triggered"])
                    self._copilot_pending = None
                    if not already:
                        action = "hold" if dur_ms >= self.hold_threshold_ms else "tap"
            if action == "hold":
                log.info("Copilot HOLD on release (%.0fms)", dur_ms)
                self.on_hold()
            elif action == "tap":
                log.info("Copilot TAP on release (%.0fms)", dur_ms)
                self.on_tap()
            return (True, False)

        # 2. VK_F23 events (supports BOTH VK_APPS-paired AND auto-repeating F23 firmware)
        copilot_chord = next((c for c in self.chords if c.name == "copilot_key" and c.enabled), None)
        if copilot_chord is None or not copilot_chord.matches_key(vk_code, scan_code):
            return None

        has_win_or_shift = bool(active_mods & {"win", "shift"})
        now = self._clock()
        fire_hold_now = False

        with self._lock:
            p = self._copilot_pending
            # Clean up stale pending record if no events arrived for >15s
            if p is not None and (now - p.get("last_at", p["down_at"])) > 15.0:
                self._cancel_timer(p.get("fallback_timer"))
                self._cancel_timer(p.get("hold_timer"))
                self._cancel_timer(p.get("cleanup_timer"))
                self._copilot_pending = None
                p = None

            if is_down:
                if p is not None:
                    # NEVER overwrite p["down_at"] on repeats!
                    p["last_at"] = now
                    if p["triggered"]:
                        self._schedule_copilot_cleanup_locked(p)
                        return (copilot_chord.suppress_os_default, False)

                    elapsed_ms = (now - p["down_at"]) * 1000.0
                    # Definitive hold: secondary bare VK_F23 OR repeating F23 past threshold
                    if (not has_win_or_shift) or (elapsed_ms >= self.hold_threshold_ms):
                        p["triggered"] = True
                        self._cancel_timer(p.get("fallback_timer"))
                        self._cancel_timer(p.get("hold_timer"))
                        self._schedule_copilot_cleanup_locked(p)
                        fire_hold_now = True
                    else:
                        # Repeat arrived before hold_threshold_ms: keep extending inactivity tap timer
                        if self._use_timers and not p["has_apps"]:
                            self._cancel_timer(p.get("fallback_timer"))
                            ft = threading.Timer(0.14, self._fire_copilot_fallback_tap)
                            ft.daemon = True
                            p["fallback_timer"] = ft
                            ft.start()
                        return (copilot_chord.suppress_os_default, False)
                else:
                    # Initial VK_F23 press
                    if has_win_or_shift:
                        state: dict[str, Any] = {
                            "down_at": now,
                            "last_at": now,
                            "triggered": False,
                            "has_apps": False,
                            "fallback_timer": None,
                            "hold_timer": None,
                            "cleanup_timer": None,
                        }
                        if self._use_timers:
                            ft = threading.Timer(0.14, self._fire_copilot_fallback_tap)
                            ft.daemon = True
                            state["fallback_timer"] = ft
                            ft.start()

                            ht = threading.Timer(
                                self.hold_threshold_ms / 1000.0,
                                self._fire_copilot_hold_timer,
                            )
                            ht.daemon = True
                            state["hold_timer"] = ht
                            ht.start()
                        self._copilot_pending = state
                        return (copilot_chord.suppress_os_default, "win" in active_mods)
                    # Bare VK_F23 with no pending state -> handle via standard press_and_hold path
                    return None
            else:
                # VK_F23 key up: suppress cleanly without prematurely cancelling repeats/VK_APPS
                if p is not None:
                    if not p["has_apps"] and p["triggered"]:
                        if (not self._use_timers) or (now - p.get("last_at", p["down_at"])) >= 0.15:
                            self._cancel_timer(p.get("fallback_timer"))
                            self._cancel_timer(p.get("hold_timer"))
                            self._cancel_timer(p.get("cleanup_timer"))
                            self._copilot_pending = None
                    return (copilot_chord.suppress_os_default, False)
                return None

        if fire_hold_now:
            log.info("Copilot HOLD detected (repeating/secondary VK_F23)")
            self.on_hold()
            return (copilot_chord.suppress_os_default, False)
        return None

    def handle_key_event(
        self,
        *,
        is_down: bool,
        vk_code: int,
        scan_code: int | None,
        active_mods: frozenset[str],
    ) -> tuple[bool, bool]:
        """Process a key event.

        Returns (matched_and_suppress, has_win_modifier).
        """
        if self.trigger_mode == "press_and_hold":
            special = self._handle_press_and_hold_copilot(
                is_down=is_down,
                vk_code=vk_code,
                scan_code=scan_code,
                active_mods=active_mods,
            )
            if special is not None:
                return special

        if is_down:
            chord = self._find_matching_chord(vk_code, scan_code, active_mods)
            if chord is None:
                return (False, False)

            fire_now = False
            with self._lock:
                now = self._clock()
                has_win = chord.modifiers is not None and "win" in chord.modifiers
                if chord.name in self._held:
                    held_age = now - float(self._held[chord.name]["down_at"])
                    if self.trigger_mode in ("hold", "press_and_hold") or held_age < 0.6:
                        return (chord.suppress_os_default, has_win)
                    self._cancel_timer(self._held[chord.name].get("timer"))
                    self._held.pop(chord.name, None)

                state: dict[str, Any] = {
                    "down_at": now,
                    "triggered": False,
                    "timer": None,
                }
                if self.trigger_mode in ("hold", "press_and_hold"):
                    if self._use_timers:
                        timer = threading.Timer(
                            self.hold_threshold_ms / 1000.0,
                            self._fire_hold,
                            args=(chord.name,),
                        )
                        timer.daemon = True
                        state["timer"] = timer
                        timer.start()
                else:
                    state["triggered"] = True
                    fire_now = True

                self._held[chord.name] = state

            if fire_now:
                log.info("Hotkey triggered: %s (mode=%s)", chord.name, self.trigger_mode)
                self.on_toggle()

            return (chord.suppress_os_default, has_win)

        # Key up
        with self._lock:
            held_match = self._find_held_by_key(vk_code, scan_code)
            if held_match is None:
                return (False, False)
            chord_name, chord = held_match
            state = self._held.pop(chord_name)
            self._cancel_timer(state.get("timer"))
            duration_ms = (self._clock() - state["down_at"]) * 1000.0
            was_triggered = state["triggered"]
            has_win = chord.modifiers is not None and "win" in chord.modifiers

        if self.trigger_mode == "tap_or_hold":
            log.info("Hotkey released: %s held for %.0fms", chord_name, duration_ms)
        elif self.trigger_mode == "hold" and not was_triggered and duration_ms >= self.hold_threshold_ms:
            log.info("Hold threshold reached on release for %s (%.0fms)", chord_name, duration_ms)
            self.on_toggle()
        elif self.trigger_mode == "press_and_hold" and not was_triggered:
            if duration_ms >= self.hold_threshold_ms:
                log.info("Hotkey HOLD on release: %s (%.0fms)", chord_name, duration_ms)
                self.on_hold()
            else:
                log.info("Hotkey TAP on release: %s (%.0fms)", chord_name, duration_ms)
                self.on_tap()

        return (chord.suppress_os_default, has_win)

    def cancel_all(self) -> None:
        """Cancel any pending timers."""
        with self._lock:
            for state in self._held.values():
                self._cancel_timer(state.get("timer"))
            self._held.clear()
            if self._copilot_pending is not None:
                self._cancel_timer(self._copilot_pending.get("fallback_timer"))
                self._cancel_timer(self._copilot_pending.get("hold_timer"))
                self._cancel_timer(self._copilot_pending.get("cleanup_timer"))
                self._copilot_pending = None


class HotkeyManager:
    """Manages a WH_KEYBOARD_LL hook on a dedicated daemon message-loop thread."""

    def __init__(
        self,
        hotkey_cfg: dict[str, Any],
        *,
        hide_on_escape: bool,
        on_toggle: Callable[[], None],
        on_tap: Callable[[], None] | None = None,
        on_hold: Callable[[], None] | None = None,
        on_escape: Callable[[], None],
        is_visible_cb: Callable[[], bool],
        get_hwnd_cb: Callable[[], int],
    ) -> None:
        self._hotkey_cfg = hotkey_cfg
        self._hide_on_escape = hide_on_escape
        self._on_toggle = on_toggle
        self._on_tap = on_tap or on_toggle
        self._on_hold = on_hold or on_toggle
        self._on_escape = on_escape
        self._is_visible_cb = is_visible_cb
        self._get_hwnd_cb = get_hwnd_cb

        self._matcher = ChordMatcher(
            hotkey_cfg,
            on_toggle=self._dispatch_toggle,
            on_tap=self._dispatch_tap,
            on_hold=self._dispatch_hold,
            use_timers=True,
        )
        # Fast-path filter so unrelated keystrokes never call GetAsyncKeyState
        self._watched_vks: set[int] = set()
        self._watch_all = False
        for chord in self._matcher.chords:
            if chord.vk_code is not None:
                self._watched_vks.add(chord.vk_code)
            else:
                self._watch_all = True
        if self._hide_on_escape:
            self._watched_vks.add(VK_ESCAPE)
        if any(c.name == "copilot_key" for c in self._matcher.chords):
            self._watched_vks.add(VK_APPS)

        self._pressed_mod_vks: set[int] = set()
        self._hook_handle: Any = None
        self._hook_proc: Any = None
        self._thread: threading.Thread | None = None
        self._thread_id: int = 0
        self._ready = threading.Event()
        self._running = False

    def _dispatch_delayed(self, fn: Callable[[], None], delay: float = 0.04) -> None:
        def _run() -> None:
            if delay > 0:
                time.sleep(delay)
            self._safe_call(fn)

        threading.Thread(target=_run, daemon=True).start()

    def _dispatch_toggle(self) -> None:
        self._dispatch_delayed(self._on_toggle, 0.04)

    def _dispatch_tap(self) -> None:
        self._dispatch_delayed(self._on_tap, 0.04)

    def _dispatch_hold(self) -> None:
        self._dispatch_delayed(self._on_hold, 0.02)

    def _dispatch_escape(self) -> None:
        threading.Thread(target=self._safe_call, args=(self._on_escape,), daemon=True).start()

    @staticmethod
    def _safe_call(fn: Callable[[], None]) -> None:
        try:
            fn()
        except Exception:
            log.exception("Error in hotkey callback")

    def _get_active_modifiers(self) -> frozenset[str]:
        active: set[str] = set()
        for vk in list(self._pressed_mod_vks):
            mod = VK_TO_MODIFIER.get(vk)
            if mod:
                active.add(mod)
        if user32 is not None:
            for mod, vks in MODIFIER_VKS.items():
                if any(user32.GetAsyncKeyState(vk) & 0x8000 for vk in vks):
                    active.add(mod)
                else:
                    active.discard(mod)
                    for vk in vks:
                        self._pressed_mod_vks.discard(vk)
        return frozenset(active)

    def _hook_callback(self, n_code: int, w_param: int, l_param: int) -> int:
        if n_code >= 0 and l_param:
            try:
                info = ctypes.cast(l_param, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                vk = int(info.vkCode)
                scan = int(info.scanCode)
                is_injected = bool(info.flags & LLKHF_INJECTED)
                is_down = w_param in (WM_KEYDOWN, WM_SYSKEYDOWN)
                is_up = w_param in (WM_KEYUP, WM_SYSKEYUP)

                if not (is_injected and vk == 0xE8):
                    if vk in ALL_MODIFIER_VKS:
                        if is_down:
                            self._pressed_mod_vks.add(vk)
                        elif is_up:
                            self._pressed_mod_vks.discard(vk)
                    elif is_down or is_up:
                        if is_down and 0x7C <= vk <= 0x87:
                            log.debug("Function key event: vk=%d (0x%02X) scan=%d flags=0x%X", vk, vk, scan, int(info.flags))

                        if not self._watch_all and vk not in self._watched_vks:
                            return int(user32.CallNextHookEx(self._hook_handle, n_code, w_param, l_param))

                        active_mods = self._get_active_modifiers()

                        if (
                            self._hide_on_escape
                            and is_down
                            and vk == VK_ESCAPE
                            and not active_mods
                            and self._is_visible_cb()
                        ):
                            hwnd = self._get_hwnd_cb()
                            if hwnd and get_foreground_hwnd() == hwnd:
                                self._dispatch_escape()
                                return 1

                        suppress, has_win = self._matcher.handle_key_event(
                            is_down=is_down,
                            vk_code=vk,
                            scan_code=scan,
                            active_mods=active_mods,
                        )
                        if suppress:
                            if is_down and (has_win or (vk == VK_F23 and "win" in active_mods)):
                                threading.Thread(target=send_menu_mask_key, daemon=True).start()
                            return 1
            except Exception:
                log.exception("Exception inside WH_KEYBOARD_LL callback")

        if user32 is not None:
            return int(user32.CallNextHookEx(self._hook_handle, n_code, w_param, l_param))
        return 0

    def _run_loop(self) -> None:
        if user32 is None or kernel32 is None:
            self._ready.set()
            return
        self._thread_id = int(kernel32.GetCurrentThreadId())
        self._hook_proc = HOOKPROC(self._hook_callback)
        self._hook_handle = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._hook_proc, None, 0)
        if not self._hook_handle:
            h_mod = kernel32.GetModuleHandleW(None)
            self._hook_handle = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._hook_proc, h_mod, 0)
        if not self._hook_handle:
            log.error("Failed to install WH_KEYBOARD_LL hook (error=%s)", ctypes.get_last_error())
            self._ready.set()
            return

        log.info("Global keyboard hook installed (thread=%s, mode=%s)", self._thread_id, self._matcher.trigger_mode)
        self._running = True
        self._ready.set()

        msg = wintypes.MSG()
        while True:
            ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if ret == 0 or ret == -1:
                break
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        if self._hook_handle:
            user32.UnhookWindowsHookEx(self._hook_handle)
            self._hook_handle = None
        self._running = False
        log.info("Global keyboard hook uninstalled")

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._ready.clear()
        self._thread = threading.Thread(target=self._run_loop, name="JarvisHotkeyHook", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=3.0)

    def stop(self) -> None:
        self._matcher.cancel_all()
        if user32 is not None and self._thread_id:
            user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
        self._thread_id = 0
