"""Interactive Copilot key detector and config.json updater."""

from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from jarvis.config import DEFAULT_CONFIG_PATH, load_config, save_config  # noqa: E402
from jarvis.hotkey import (  # noqa: E402
    ALL_MODIFIER_VKS,
    HOOKPROC,
    KBDLLHOOKSTRUCT,
    VK_ESCAPE,
    VK_TO_MODIFIER,
    WH_KEYBOARD_LL,
    WM_KEYDOWN,
    WM_KEYUP,
    WM_SYSKEYDOWN,
    WM_SYSKEYUP,
    user32,
    kernel32,
)

VK_NAMES: dict[int, str] = {
    0x7C: "VK_F13",
    0x7D: "VK_F14",
    0x7E: "VK_F15",
    0x7F: "VK_F16",
    0x80: "VK_F17",
    0x81: "VK_F18",
    0x82: "VK_F19",
    0x83: "VK_F20",
    0x84: "VK_F21",
    0x85: "VK_F22",
    0x86: "VK_F23",
    0x87: "VK_F24",
    0x1B: "VK_ESCAPE",
    0x20: "VK_SPACE",
}


def vk_to_name(vk: int) -> str:
    if vk in VK_NAMES:
        return VK_NAMES[vk]
    if 0x30 <= vk <= 0x39 or 0x41 <= vk <= 0x5A:
        return chr(vk)
    return f"VK_0x{vk:02X}"


def main() -> int:
    parser = argparse.ArgumentParser(description="Inspect Copilot key VK/scan code and hold duration")
    parser.add_argument(
        "--save",
        action="store_true",
        help="Automatically save the last non-modifier chord to config.json on exit",
    )
    parser.add_argument(
        "--config",
        type=str,
        default=str(DEFAULT_CONFIG_PATH),
        help="Path to config.json",
    )
    args = parser.parse_args()

    print("=== Jarvis Copilot Key Inspector ===")
    print("1. Tap your physical Copilot key once.")
    print("2. Hold your physical Copilot key for ~1 second and release it.")
    print("3. Press Esc twice (or Ctrl+C) to stop.\n")

    pressed_mods: set[int] = set()
    down_times: dict[int, float] = {}
    last_chord: dict | None = None
    esc_count = 0
    hook_handle = None
    stopping = False

    def callback(n_code: int, w_param: int, l_param: int) -> int:
        nonlocal last_chord, esc_count, stopping
        if n_code >= 0 and l_param:
            info = ctypes.cast(l_param, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
            vk = int(info.vkCode)
            scan = int(info.scanCode)
            is_down = w_param in (WM_KEYDOWN, WM_SYSKEYDOWN)
            is_up = w_param in (WM_KEYUP, WM_SYSKEYUP)

            if vk in ALL_MODIFIER_VKS:
                if is_down:
                    pressed_mods.add(vk)
                elif is_up:
                    pressed_mods.discard(vk)
            elif is_down:
                if vk == VK_ESCAPE:
                    esc_count += 1
                    print(f"[ESC] ({esc_count}/2 to quit)", flush=True)
                    if esc_count >= 2:
                        stopping = True
                        user32.PostQuitMessage(0)
                else:
                    esc_count = 0
                    if vk not in down_times:
                        down_times[vk] = time.monotonic()
                        mods = sorted({VK_TO_MODIFIER[m] for m in pressed_mods if m in VK_TO_MODIFIER})
                        name = vk_to_name(vk)
                        mod_str = "+".join(m.upper() for m in mods)
                        chord_str = f"{mod_str}+{name}" if mod_str else name
                        print(
                            f"[DOWN] {chord_str:<22} vk={vk:<3} (0x{vk:02X}) scan={scan:<3} mods={mods}",
                            flush=True,
                        )
                        last_chord = {
                            "modifiers": mods,
                            "vk_code": vk,
                            "vk_name": name,
                            "scan_code": scan,
                        }
            elif is_up and vk in down_times:
                dur_ms = (time.monotonic() - down_times.pop(vk)) * 1000.0
                name = vk_to_name(vk)
                print(f"[UP]   {name:<22} held={dur_ms:.0f} ms", flush=True)

        return int(user32.CallNextHookEx(hook_handle, n_code, w_param, l_param))

    hook_proc = HOOKPROC(callback)
    hook_handle = user32.SetWindowsHookExW(WH_KEYBOARD_LL, hook_proc, None, 0)
    if not hook_handle:
        print(f"ERROR: Could not install WH_KEYBOARD_LL hook (error={ctypes.get_last_error()})")
        return 1

    try:
        msg = wintypes.MSG()
        while not stopping:
            ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if ret == 0 or ret == -1:
                break
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
    except KeyboardInterrupt:
        print("\nStopped by user.")
    finally:
        user32.UnhookWindowsHookEx(hook_handle)

    if last_chord is None:
        print("\nNo key chord detected.")
        return 0

    print("\nLast detected chord:")
    print(f"  modifiers : {last_chord['modifiers']}")
    print(f"  vk_code   : {last_chord['vk_code']} ({last_chord['vk_name']})")
    print(f"  scan_code : {last_chord['scan_code']}")

    save = args.save
    if not save:
        try:
            ans = input("\nSave this as hotkey.copilot_key in config.json? [y/N]: ").strip().lower()
            save = ans in ("y", "yes")
        except EOFError:
            save = False

    if save:
        cfg_path = Path(args.config)
        cfg = load_config(cfg_path)
        cfg.setdefault("hotkey", {}).setdefault("copilot_key", {}).update(
            {
                "enabled": True,
                "modifiers": last_chord["modifiers"],
                "vk_code": last_chord["vk_code"],
                "vk_name": last_chord["vk_name"],
                "scan_code": last_chord["scan_code"],
            }
        )
        save_config(cfg, cfg_path)
        print(f"Saved to {cfg_path}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
