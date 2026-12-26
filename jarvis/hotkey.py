"""Low-level Win32 keyboard hook (WH_KEYBOARD_LL) and configurable chord matcher."""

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
    """Pure, unit-testable tap/hold chord state machine."""

    def __init__(
        self,
        hotkey_cfg: dict[str, Any],
        on_toggle: Callable[[], None],
        *,
        use_timers: bool = True,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.trigger_mode = str(hotkey_cfg.get("trigger_mode", "tap")).strip().lower()
        self.hold_threshold_ms = int(hotkey_cfg.get("hold_threshold_ms", 300))
        self.on_toggle = on_toggle
        self._use_timers = use_timers
        self._clock = clock or time.monotonic

        self.chords: list[ChordSpec] = []
        for name in ("copilot_key", "fallback_hotkey"):
            raw = hotkey_cfg.get(name)
            if isinstance(raw, dict) and raw.get("enabled", False):
                self.chords.append(ChordSpec(name, raw))

        self._lock = threading.Lock()
        self._held: dict[str, dict[str, Any]] = {}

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
            # Match held chord by vk_code even if scan_code differs on WM_KEYUP
            if chord.vk_code is not None and vk_code == chord.vk_code:
                return chord.name, chord
            if chord.matches_key(vk_code, scan_code):
                return chord.name, chord
        return None

    def _fire_hold(self, chord_name: str) -> None:
        should_fire = False
        with self._lock:
            state = self._held.get(chord_name)
            if state is not None and not state["triggered"]:
                state["triggered"] = True
                should_fire = True
        if should_fire:
            log.info("Hold threshold reached for %s (%dms)", chord_name, self.hold_threshold_ms)
            self.on_toggle()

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
                    # In tap/tap_or_hold mode, recover automatically if a WM_KEYUP was missed
                    if self.trigger_mode == "hold" or held_age < 0.6:
                        return (chord.suppress_os_default, has_win)
                    # Stale held entry: treat as a fresh press
                    old_timer = self._held[chord.name].get("timer")
                    if old_timer is not None:
                        old_timer.cancel()
                    self._held.pop(chord.name, None)

                state: dict[str, Any] = {
                    "down_at": now,
                    "triggered": False,
                    "timer": None,
                }
                if self.trigger_mode == "hold":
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
                    # "tap" or "tap_or_hold": trigger immediately on initial press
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
            timer = state.get("timer")
            if timer is not None:
                timer.cancel()
            duration_ms = (self._clock() - state["down_at"]) * 1000.0
            was_triggered = state["triggered"]

        if self.trigger_mode == "tap_or_hold":
            log.info("Hotkey released: %s held for %.0fms", chord_name, duration_ms)
        elif self.trigger_mode == "hold" and not was_triggered and duration_ms >= self.hold_threshold_ms:
            log.info("Hold threshold reached on release for %s (%.0fms)", chord_name, duration_ms)
            self.on_toggle()

        has_win = chord.modifiers is not None and "win" in chord.modifiers
        return (chord.suppress_os_default, has_win)

    def cancel_all(self) -> None:
        """Cancel any pending hold timers."""
        with self._lock:
            for state in self._held.values():
                timer = state.get("timer")
                if timer is not None:
                    timer.cancel()
            self._held.clear()


class HotkeyManager:
    """Manages a WH_KEYBOARD_LL hook on a dedicated daemon message-loop thread."""

    def __init__(
        self,
        hotkey_cfg: dict[str, Any],
        *,
        hide_on_escape: bool,
        on_toggle: Callable[[], None],
        on_escape: Callable[[], None],
        is_visible_cb: Callable[[], bool],
        get_hwnd_cb: Callable[[], int],
    ) -> None:
        self._hotkey_cfg = hotkey_cfg
        self._hide_on_escape = hide_on_escape
        self._on_toggle = on_toggle
        self._on_escape = on_escape
        self._is_visible_cb = is_visible_cb
        self._get_hwnd_cb = get_hwnd_cb

        self._matcher = ChordMatcher(
            hotkey_cfg,
            on_toggle=self._dispatch_toggle,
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

        self._pressed_mod_vks: set[int] = set()
        self._hook_handle: Any = None
        self._hook_proc: Any = None  # Keep reference to avoid GC crash
        self._thread: threading.Thread | None = None
        self._thread_id: int = 0
        self._ready = threading.Event()
        self._running = False

    def _dispatch_toggle(self) -> None:
        def _delayed() -> None:
            # Tiny settle delay so firmware-synthesized Shift/Win keyups finish before focus switches
            time.sleep(0.05)
            self._safe_call(self._on_toggle)

        threading.Thread(target=_delayed, daemon=True).start()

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

        # Cross-check with GetAsyncKeyState to avoid stuck modifier state
        if user32 is not None:
            for mod, vks in MODIFIER_VKS.items():
                if any(user32.GetAsyncKeyState(vk) & 0x8000 for vk in vks):
                    active.add(mod)
                else:
                    # Drop stale tracked modifiers if OS says none are down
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

                # Ignore our own injected menu-mask key events
                if not (is_injected and vk == 0xE8):
                    if vk in ALL_MODIFIER_VKS:
                        if is_down:
                            self._pressed_mod_vks.add(vk)
                        elif is_up:
                            self._pressed_mod_vks.discard(vk)
                    elif is_down or is_up:
                        if is_down and 0x7C <= vk <= 0x87:
                            log.info(
                                "Function key event: vk=%d (0x%02X) scan=%d flags=0x%X",
                                vk,
                                vk,
                                scan,
                                int(info.flags),
                            )

                        if not self._watch_all and vk not in self._watched_vks:
                            return int(user32.CallNextHookEx(self._hook_handle, n_code, w_param, l_param))

                        active_mods = self._get_active_modifiers()

                        # Escape closes popup if visible and focused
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
                            if is_down and (has_win or "win" in active_mods):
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
        # NULL module handle is standard and most reliable for WH_KEYBOARD_LL in Python
        self._hook_handle = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._hook_proc, None, 0)
        if not self._hook_handle:
            h_mod = kernel32.GetModuleHandleW(None)
            self._hook_handle = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._hook_proc, h_mod, 0)
        if not self._hook_handle:
            log.error("Failed to install WH_KEYBOARD_LL hook (error=%s)", ctypes.get_last_error())
            self._ready.set()
            return

        log.info("Global keyboard hook installed (thread=%s)", self._thread_id)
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
