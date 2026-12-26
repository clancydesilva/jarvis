"""Unit tests for Jarvis core modules."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

from jarvis.agent_backend import (
    AntigravityBackend,
    _format_agent_error,
    build_agent_policies,
    format_prior_context_prompt,
    format_tool_summary,
    normalize_permission_mode,
    patch_antigravity_no_window,
)
from jarvis.chat_store import ChatStore
from jarvis.config import DEFAULT_CONFIG, load_config, resolve_asset, save_config
from jarvis.startup_utils import startup_command
from jarvis.gemini_client import filter_chat_models, parse_sse_chunk, resolve_api_key
from jarvis.hotkey import VK_APPS, ChordMatcher
from jarvis.popup import GeminiPopup
from jarvis.llm_client import (
    parse_anthropic_sse_chunk,
    parse_openai_sse_chunk,
    resolve_provider_key,
)
from jarvis.tray import create_tray_icon_image
from jarvis.win32_utils import compute_popup_rect, get_work_area


class TestConfig(unittest.TestCase):
    def test_load_merges_defaults_and_preserves_placeholders(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            cfg_path.write_text('{"window": {"width": 520}}', encoding="utf-8")
            cfg = load_config(cfg_path)
            self.assertEqual(cfg["window"]["width"], 520)
            self.assertEqual(cfg["window"]["anchor"], "bottom_right")
            self.assertTrue(cfg["window"]["start_compact"])
            self.assertEqual(cfg["api"]["gemini_api_key"], "YOUR_GEMINI_API_KEY_HERE")
            self.assertEqual(cfg["api"]["model"], "gemini-3.5-flash-lite")
            self.assertEqual(cfg["mode"], "api")

    def test_save_and_reload_round_trip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "nested" / "config.json"
            cfg = dict(DEFAULT_CONFIG)
            save_config(cfg, cfg_path)
            reloaded = load_config(cfg_path)
            self.assertEqual(reloaded["hotkey"]["copilot_key"]["vk_code"], 134)
            self.assertIsNone(reloaded["hotkey"]["copilot_key"]["modifiers"])
            self.assertIsNone(reloaded["hotkey"]["copilot_key"]["scan_code"])
            self.assertEqual(reloaded["hotkey"]["fallback_hotkey"]["vk_code"], 71)


class TestChatStore(unittest.TestCase):
    def test_create_append_autotitle_reload_and_delete(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "chats.json"
            store = ChatStore(path)
            c1 = store.create_chat(model="gemini-2.5-flash")
            c2 = store.create_chat(model="gemini-2.5-pro")

            store.append_message(c1["id"], "user", "Explain quantum tunneling in simple words please")
            store.append_message(c1["id"], "model", "Particles can pass through barriers.")
            store.append_message(c2["id"], "user", "Hello!")

            # Reload from disk to verify persistence
            reloaded = ChatStore(path)
            listed = reloaded.list_chats()
            self.assertEqual(len(listed), 2)
            # Most recently updated chat (c2) appears first
            self.assertEqual(listed[0]["id"], c2["id"])
            self.assertEqual(listed[1]["id"], c1["id"])
            self.assertTrue(listed[1]["title"].startswith("Explain quantum tunneling"))
            self.assertTrue(listed[1]["title"].endswith("..."))

            contents = reloaded.to_gemini_contents(c1["id"])
            self.assertEqual(
                contents,
                [
                    {"role": "user", "parts": [{"text": "Explain quantum tunneling in simple words please"}]},
                    {"role": "model", "parts": [{"text": "Particles can pass through barriers."}]},
                ],
            )

            self.assertTrue(reloaded.delete_chat(c2["id"]))
            self.assertFalse(reloaded.delete_chat("nonexistent"))
            self.assertEqual(len(ChatStore(path).list_chats()), 1)


class TestGeminiClient(unittest.TestCase):
    def test_resolve_api_key_placeholder_env_and_explicit(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(resolve_api_key({"gemini_api_key": "YOUR_GEMINI_API_KEY_HERE"}), "")
            self.assertEqual(resolve_api_key({"gemini_api_key": ""}), "")
            self.assertEqual(resolve_api_key({"gemini_api_key": "AIzaRealKey"}), "AIzaRealKey")

        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "EnvKey123"}, clear=True):
            self.assertEqual(resolve_api_key({"gemini_api_key": "YOUR_GEMINI_API_KEY_HERE"}), "EnvKey123")
            self.assertEqual(resolve_api_key({"gemini_api_key": "ConfigWins"}), "ConfigWins")

    def test_parse_sse_chunk(self) -> None:
        valid = 'data: {"candidates":[{"content":{"parts":[{"text":"Hello "},{"text":"world"}]}}]}'
        self.assertEqual(parse_sse_chunk(valid), "Hello world")
        self.assertEqual(parse_sse_chunk("data: [DONE]"), "")
        self.assertEqual(parse_sse_chunk("event: message"), "")
        self.assertEqual(parse_sse_chunk("data: {not json"), "")
        self.assertEqual(parse_sse_chunk(""), "")

    def test_filter_chat_models_prioritizes_fast_models_and_excludes_non_chat(self) -> None:
        raw = [
            {"name": "models/gemini-3.5-flash", "supportedGenerationMethods": ["generateContent"]},
            {"name": "models/text-embedding-004", "supportedGenerationMethods": ["embedContent"]},
            {"name": "models/gemini-3.8-live", "supportedGenerationMethods": ["generateContent"]},
            {"name": "models/gemini-3-pro-image", "supportedGenerationMethods": ["generateContent"]},
            {"name": "models/gemini-3.5-transcribe", "supportedGenerationMethods": ["generateContent"]},
            {"name": "models/gemini-3.1-pro-preview-customtools", "supportedGenerationMethods": ["generateContent"]},
            {"name": "models/gemini-helium", "supportedGenerationMethods": ["generateContent"]},
            {"name": "models/gemini-4-helium", "supportedGenerationMethods": ["generateContent"]},
            {"name": "models/gemini-3.5-flash-lite", "supportedGenerationMethods": ["generateContent"]},
            {"name": "models/gemini-3.5-flash-lite", "supportedGenerationMethods": ["generateContent"]},
            {"name": "models/gemini-4-carbon", "supportedGenerationMethods": ["countTokens"]},
        ]
        result = filter_chat_models(raw)
        self.assertEqual(
            result,
            ["gemini-3.5-flash-lite", "gemini-3.5-flash", "gemini-4-helium", "gemini-helium"],
        )

    def test_jarvis_theme_and_core_present(self) -> None:
        root = Path(__file__).resolve().parent.parent
        ui_src = (root / "ui" / "jarvis_popup.html").read_text(encoding="utf-8")
        self.assertIn("jarvis-core", ui_src)
        self.assertIn("jarvisSpinCW", ui_src)
        self.assertIn("#ff8c1a", ui_src.lower())

    def test_drag_capture_disabled_in_popup_and_ui(self) -> None:
        root = Path(__file__).resolve().parent.parent
        popup_src = (root / "jarvis" / "popup.py").read_text(encoding="utf-8")
        ui_src = (root / "ui" / "jarvis_popup.html").read_text(encoding="utf-8")
        self.assertIn("easy_drag=False", popup_src)
        self.assertNotIn("start_drag", ui_src)


class TestMultiProviderClient(unittest.TestCase):
    def test_resolve_provider_key_fallback_and_placeholders(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(
                resolve_provider_key("gemini", {"api_key": ""}, {"gemini_api_key": "LegacyKey"}),
                "LegacyKey",
            )
            self.assertEqual(
                resolve_provider_key("claude", {"api_key": "YOUR_ANTHROPIC_API_KEY_HERE"}, None),
                "",
            )
            self.assertEqual(
                resolve_provider_key("deepseek", {"api_key": "sk-ds-123"}, None),
                "sk-ds-123",
            )
            self.assertEqual(
                resolve_provider_key("ollama", {"type": "openai_compatible", "api_key": ""}, None),
                "ollama",
            )
        with mock.patch.dict(os.environ, {"DEEPSEEK_API_KEY": "env-ds"}, clear=True):
            self.assertEqual(
                resolve_provider_key("deepseek", {"api_key": "YOUR_DEEPSEEK_API_KEY_HERE"}, None),
                "env-ds",
            )

    def test_parse_openai_sse_chunk(self) -> None:
        line = 'data: {"choices":[{"delta":{"content":"Hi there"}}]}'
        self.assertEqual(parse_openai_sse_chunk(line), "Hi there")
        self.assertEqual(parse_openai_sse_chunk("data: [DONE]"), "")
        self.assertEqual(parse_openai_sse_chunk('data: {"choices":[{"delta":{}}]}'), "")
        self.assertEqual(parse_openai_sse_chunk("data: {broken"), "")

    def test_parse_anthropic_sse_chunk(self) -> None:
        line = 'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"Hello"}}'
        self.assertEqual(parse_anthropic_sse_chunk(line), "Hello")
        self.assertEqual(parse_anthropic_sse_chunk('data: {"type":"message_start"}'), "")
        self.assertEqual(parse_anthropic_sse_chunk("event: ping"), "")


class TestAgentBackend(unittest.TestCase):
    def test_build_agent_policies_modes(self) -> None:
        self.assertEqual(normalize_permission_mode("read_only"), "ask")
        self.assertEqual(normalize_permission_mode("ask_all"), "ask_all")
        self.assertEqual(normalize_permission_mode("allow_all"), "allow_all")
        self.assertEqual(normalize_permission_mode("unknown"), "ask")

        ask_all = build_agent_policies("ask_all", [], approval_handler=lambda tc: False)
        self.assertTrue(any(getattr(p, "tool", "") == "*" and str(getattr(p, "decision", "")).endswith("ASK_USER") for p in ask_all))

        legacy_ro = build_agent_policies("read_only", [], approval_handler=lambda tc: False)
        self.assertTrue(any(getattr(p, "tool", "") == "view_file" and str(getattr(p, "decision", "")).endswith("APPROVE") for p in legacy_ro))
        self.assertTrue(any(getattr(p, "tool", "") == "run_command" and str(getattr(p, "decision", "")).endswith("ASK_USER") for p in legacy_ro))

        ask = build_agent_policies("ask", ["run_command(rm -rf *)"], approval_handler=lambda tc: False)
        self.assertTrue(any(getattr(p, "tool", "") == "run_command" and str(getattr(p, "decision", "")).endswith("ASK_USER") for p in ask))
        allow = build_agent_policies("allow_all", ["run_command(rm -rf *)"])
        self.assertTrue(len(allow) >= 2)

    def test_format_tool_summary(self) -> None:
        self.assertEqual(
            format_tool_summary("run_command", {"CommandLine": "git status"}),
            "run_command: git status",
        )
        self.assertEqual(format_tool_summary("list_directory", {}), "list_directory")

    def test_resolve_approval_missing_returns_false(self) -> None:
        backend = AntigravityBackend()
        self.assertFalse(backend.resolve_approval("missing", True))

    def test_gitignore_excludes_secrets(self) -> None:
        root = Path(__file__).resolve().parent.parent
        gi = (root / ".gitignore").read_text(encoding="utf-8")
        for pat in ("config.json", ".venv/", "data/", "build/", "dist/"):
            self.assertIn(pat, gi)

    def test_packaging_assets_and_frozen_helpers(self) -> None:
        root = Path(__file__).resolve().parent.parent
        self.assertTrue(resolve_asset("ui/jarvis_popup.html").exists())
        self.assertIn("--hidden", startup_command())
        for rel in (
            "packaging/generate_icon.py",
            "packaging/jarvis.spec",
            "packaging/jarvis_installer.iss",
            ".github/workflows/release.yml",
        ):
            self.assertTrue((root / rel).exists(), f"Missing {rel}")


class TestWin32Geometry(unittest.TestCase):
    def test_get_work_area_valid(self) -> None:
        left, top, right, bottom = get_work_area()
        self.assertGreater(right, left)
        self.assertGreater(bottom, top)

    def test_compute_popup_rect_bottom_left_above_taskbar(self) -> None:
        work_area = (0, 0, 1920, 1032)
        window_cfg = {
            "anchor": "bottom_left",
            "width": 440,
            "height": 620,
            "margin_left": 12,
            "margin_bottom": 12,
            "dpi_scale_dimensions": False,
        }
        x, y, w, h = compute_popup_rect(window_cfg, work_area=work_area)
        self.assertEqual(x, 12)
        self.assertEqual(w, 440)
        self.assertEqual(h, 620)
        self.assertEqual(y, 1032 - 620 - 12)
        self.assertLess(y + h, work_area[3])

    def test_compute_popup_rect_bottom_right_dpi_scaled_compact_and_expanded(self) -> None:
        work_area = (0, 0, 2880, 1704)
        window_cfg = {
            "anchor": "bottom_right",
            "width": 480,
            "compact_height": 64,
            "expanded_height": 460,
            "margin_right": 12,
            "margin_bottom": 12,
            "dpi_scale_dimensions": True,
        }
        cx, cy, cw, ch = compute_popup_rect(
            window_cfg, work_area=work_area, height_override=64, dpi_scale=2.0
        )
        self.assertEqual((cw, ch), (960, 128))
        self.assertEqual(cx + cw, 2880 - 24)
        self.assertEqual(cy + ch, 1704 - 24)

        ex, ey, ew, eh = compute_popup_rect(
            window_cfg, work_area=work_area, height_override=460, dpi_scale=2.0
        )
        self.assertEqual((ew, eh), (960, 920))
        self.assertEqual(ex + ew, 2880 - 24)
        self.assertEqual(ey + eh, 1704 - 24)
        self.assertEqual(ex, cx)
        self.assertEqual(ey + eh, cy + ch)
        self.assertLess(ey, cy)


class TestChordMatcher(unittest.TestCase):
    def _base_cfg(self, mode: str = "tap", threshold_ms: int = 300, modifiers=None) -> dict:
        return {
            "trigger_mode": mode,
            "hold_threshold_ms": threshold_ms,
            "copilot_key": {
                "enabled": True,
                "modifiers": modifiers,
                "vk_code": 134,
                "scan_code": 110,
                "suppress_os_default": True,
            },
            "fallback_hotkey": {
                "enabled": True,
                "modifiers": ["ctrl", "alt"],
                "vk_code": 71,
                "suppress_os_default": True,
            },
        }

    def test_wildcard_modifiers_match_bare_and_chorded_f23(self) -> None:
        hits = []
        matcher = ChordMatcher(
            self._base_cfg("tap", modifiers=None),
            lambda: hits.append(1),
            use_timers=False,
        )
        s1, hw1 = matcher.handle_key_event(
            is_down=True, vk_code=134, scan_code=110, active_mods=frozenset()
        )
        self.assertTrue(s1)
        self.assertFalse(hw1)
        matcher.handle_key_event(
            is_down=False, vk_code=134, scan_code=110, active_mods=frozenset()
        )
        s2, hw2 = matcher.handle_key_event(
            is_down=True, vk_code=134, scan_code=110, active_mods=frozenset({"win", "shift"})
        )
        self.assertTrue(s2)
        self.assertFalse(hw2)
        self.assertEqual(len(hits), 2)

    def test_missed_keyup_recovers_after_stale_timeout(self) -> None:
        now = [0.0]
        hits = []
        matcher = ChordMatcher(
            self._base_cfg("tap", modifiers=None),
            lambda: hits.append(1),
            use_timers=False,
            clock=lambda: now[0],
        )
        matcher.handle_key_event(
            is_down=True, vk_code=134, scan_code=110, active_mods=frozenset()
        )
        self.assertEqual(len(hits), 1)
        now[0] = 0.2
        matcher.handle_key_event(
            is_down=True, vk_code=134, scan_code=110, active_mods=frozenset()
        )
        self.assertEqual(len(hits), 1)
        now[0] = 1.0
        matcher.handle_key_event(
            is_down=True, vk_code=134, scan_code=110, active_mods=frozenset()
        )
        self.assertEqual(len(hits), 2)

    def test_keyup_clears_held_even_with_different_scan_code(self) -> None:
        now = [0.0]
        hits = []
        matcher = ChordMatcher(
            self._base_cfg("tap", modifiers=None),
            lambda: hits.append(1),
            use_timers=False,
            clock=lambda: now[0],
        )
        matcher.handle_key_event(
            is_down=True, vk_code=134, scan_code=110, active_mods=frozenset()
        )
        self.assertEqual(len(hits), 1)
        now[0] = 0.05
        matcher.handle_key_event(
            is_down=False, vk_code=134, scan_code=99, active_mods=frozenset()
        )
        now[0] = 0.10
        matcher.handle_key_event(
            is_down=True, vk_code=134, scan_code=110, active_mods=frozenset()
        )
        self.assertEqual(len(hits), 2)

    def test_tap_mode_triggers_once_and_ignores_repeats(self) -> None:
        hits = []
        matcher = ChordMatcher(
            self._base_cfg("tap", modifiers=["win", "shift"]),
            lambda: hits.append(1),
            use_timers=False,
        )
        suppress, has_win = matcher.handle_key_event(
            is_down=True,
            vk_code=134,
            scan_code=110,
            active_mods=frozenset({"win", "shift"}),
        )
        self.assertTrue(suppress)
        self.assertTrue(has_win)
        self.assertEqual(len(hits), 1)

        matcher.handle_key_event(
            is_down=True,
            vk_code=134,
            scan_code=110,
            active_mods=frozenset({"win", "shift"}),
        )
        self.assertEqual(len(hits), 1)

        suppress_up, _ = matcher.handle_key_event(
            is_down=False,
            vk_code=134,
            scan_code=110,
            active_mods=frozenset({"win", "shift"}),
        )
        self.assertTrue(suppress_up)

        matcher.handle_key_event(
            is_down=True,
            vk_code=134,
            scan_code=110,
            active_mods=frozenset({"win", "shift"}),
        )
        self.assertEqual(len(hits), 2)

    def test_scan_code_mismatch_ignored(self) -> None:
        hits = []
        matcher = ChordMatcher(
            self._base_cfg("tap", modifiers=["win", "shift"]),
            lambda: hits.append(1),
            use_timers=False,
        )
        suppress, _ = matcher.handle_key_event(
            is_down=True,
            vk_code=134,
            scan_code=99,
            active_mods=frozenset({"win", "shift"}),
        )
        self.assertFalse(suppress)
        self.assertEqual(len(hits), 0)

    def test_fallback_hotkey_matches(self) -> None:
        hits = []
        matcher = ChordMatcher(
            self._base_cfg("tap", modifiers=["win", "shift"]),
            lambda: hits.append(1),
            use_timers=False,
        )
        suppress, has_win = matcher.handle_key_event(
            is_down=True,
            vk_code=71,
            scan_code=34,
            active_mods=frozenset({"ctrl", "alt"}),
        )
        self.assertTrue(suppress)
        self.assertFalse(has_win)
        self.assertEqual(len(hits), 1)

    def test_hold_mode_ignores_short_tap_and_triggers_long_hold(self) -> None:
        now = [0.0]
        hits = []
        matcher = ChordMatcher(
            self._base_cfg("hold", threshold_ms=300, modifiers=["win", "shift"]),
            lambda: hits.append(1),
            use_timers=False,
            clock=lambda: now[0],
        )
        matcher.handle_key_event(
            is_down=True,
            vk_code=134,
            scan_code=110,
            active_mods=frozenset({"win", "shift"}),
        )
        now[0] = 0.100
        matcher.handle_key_event(
            is_down=False,
            vk_code=134,
            scan_code=110,
            active_mods=frozenset({"win", "shift"}),
        )
        self.assertEqual(len(hits), 0)

        now[0] = 1.000
        matcher.handle_key_event(
            is_down=True,
            vk_code=134,
            scan_code=110,
            active_mods=frozenset({"win", "shift"}),
        )
        now[0] = 1.350
        matcher.handle_key_event(
            is_down=False,
            vk_code=134,
            scan_code=110,
            active_mods=frozenset({"win", "shift"}),
        )
        self.assertEqual(len(hits), 1)

    def test_press_and_hold_copilot_tap_sequence(self) -> None:
        now = [0.0]
        taps, holds = [], []
        matcher = ChordMatcher(
            self._base_cfg("press_and_hold", threshold_ms=300, modifiers=None),
            on_tap=lambda: taps.append(1),
            on_hold=lambda: holds.append(1),
            use_timers=False,
            clock=lambda: now[0],
        )
        # Exact laptop tap trace: SHIFT+WIN+F23 down/up -> VK_APPS down -> 47ms -> VK_APPS up
        self.assertEqual(
            matcher.handle_key_event(is_down=True, vk_code=134, scan_code=110, active_mods=frozenset({"win", "shift"})),
            (True, True),
        )
        self.assertEqual(
            matcher.handle_key_event(is_down=False, vk_code=134, scan_code=110, active_mods=frozenset({"win", "shift"})),
            (True, False),
        )
        self.assertEqual(
            matcher.handle_key_event(is_down=True, vk_code=VK_APPS, scan_code=93, active_mods=frozenset()),
            (True, False),
        )
        now[0] = 0.047
        self.assertEqual(
            matcher.handle_key_event(is_down=False, vk_code=VK_APPS, scan_code=93, active_mods=frozenset()),
            (True, False),
        )
        self.assertEqual(len(taps), 1)
        self.assertEqual(len(holds), 0)

    def test_press_and_hold_copilot_hold_sequence(self) -> None:
        now = [0.0]
        taps, holds = [], []
        matcher = ChordMatcher(
            self._base_cfg("press_and_hold", threshold_ms=300, modifiers=None),
            on_tap=lambda: taps.append(1),
            on_hold=lambda: holds.append(1),
            use_timers=False,
            clock=lambda: now[0],
        )
        # Exact laptop hold trace: SHIFT+WIN+F23 down/up -> VK_APPS down -> 500ms -> bare F23 down -> 1141ms -> F23 up -> VK_APPS up
        matcher.handle_key_event(is_down=True, vk_code=134, scan_code=110, active_mods=frozenset({"win", "shift"}))
        matcher.handle_key_event(is_down=False, vk_code=134, scan_code=110, active_mods=frozenset({"win", "shift"}))
        matcher.handle_key_event(is_down=True, vk_code=VK_APPS, scan_code=93, active_mods=frozenset())
        now[0] = 0.500
        self.assertEqual(
            matcher.handle_key_event(is_down=True, vk_code=134, scan_code=110, active_mods=frozenset()),
            (True, False),
        )
        now[0] = 1.641
        self.assertEqual(
            matcher.handle_key_event(is_down=False, vk_code=134, scan_code=110, active_mods=frozenset()),
            (True, False),
        )
        self.assertEqual(
            matcher.handle_key_event(is_down=False, vk_code=VK_APPS, scan_code=93, active_mods=frozenset()),
            (True, False),
        )
        self.assertEqual(len(taps), 0)
        self.assertEqual(len(holds), 1)

    def test_press_and_hold_copilot_repeating_f23_hold_without_vk_apps(self) -> None:
        now = [0.0]
        taps, holds = [], []
        matcher = ChordMatcher(
            self._base_cfg("press_and_hold", threshold_ms=300, modifiers=None),
            on_tap=lambda: taps.append(1),
            on_hold=lambda: holds.append(1),
            use_timers=False,
            clock=lambda: now[0],
        )
        # Reproduces user's live log: vk=134 repeats every 50ms for 1.0s with win+shift and no VK_APPS
        for step in range(21):
            now[0] = step * 0.05
            suppress, _ = matcher.handle_key_event(
                is_down=True,
                vk_code=134,
                scan_code=110,
                active_mods=frozenset({"win", "shift"}),
            )
            self.assertTrue(suppress)
        self.assertEqual(len(taps), 0)
        self.assertEqual(len(holds), 1)

        # Simulated keyup after gap cleans up so a future press works cleanly
        now[0] = 1.25
        matcher.handle_key_event(
            is_down=False,
            vk_code=134,
            scan_code=110,
            active_mods=frozenset({"win", "shift"}),
        )
        self.assertIsNone(matcher._copilot_pending)

    def test_press_and_hold_unrelated_vk_apps_not_suppressed(self) -> None:
        taps, holds = [], []
        matcher = ChordMatcher(
            self._base_cfg("press_and_hold", threshold_ms=300, modifiers=None),
            on_tap=lambda: taps.append(1),
            on_hold=lambda: holds.append(1),
            use_timers=False,
        )
        self.assertEqual(
            matcher.handle_key_event(is_down=True, vk_code=VK_APPS, scan_code=93, active_mods=frozenset()),
            (False, False),
        )
        self.assertEqual(
            matcher.handle_key_event(is_down=False, vk_code=VK_APPS, scan_code=93, active_mods=frozenset()),
            (False, False),
        )
        self.assertEqual(len(taps), 0)
        self.assertEqual(len(holds), 0)

    def test_press_and_hold_fallback_hotkey_tap_vs_hold(self) -> None:
        now = [0.0]
        taps, holds = [], []
        matcher = ChordMatcher(
            self._base_cfg("press_and_hold", threshold_ms=300, modifiers=None),
            on_tap=lambda: taps.append(1),
            on_hold=lambda: holds.append(1),
            use_timers=False,
            clock=lambda: now[0],
        )
        # Short tap on Ctrl+Alt+G
        matcher.handle_key_event(is_down=True, vk_code=71, scan_code=34, active_mods=frozenset({"ctrl", "alt"}))
        now[0] = 0.080
        matcher.handle_key_event(is_down=False, vk_code=71, scan_code=34, active_mods=frozenset({"ctrl", "alt"}))
        self.assertEqual((len(taps), len(holds)), (1, 0))

        # Long hold on Ctrl+Alt+G
        now[0] = 1.000
        matcher.handle_key_event(is_down=True, vk_code=71, scan_code=34, active_mods=frozenset({"ctrl", "alt"}))
        now[0] = 1.400
        matcher.handle_key_event(is_down=False, vk_code=71, scan_code=34, active_mods=frozenset({"ctrl", "alt"}))
        self.assertEqual((len(taps), len(holds)), (1, 1))

    def test_background_activity_routing(self) -> None:
        cfg = dict(DEFAULT_CONFIG)
        popup = GeminiPopup(cfg, smoke_test=True)
        popup._visible = False
        calls = []
        popup.show = lambda **kw: calls.append(("show", kw))  # type: ignore
        popup.hide = lambda: calls.append(("hide", {}))  # type: ignore
        popup.expand = lambda animate=None: calls.append(("expand", {"animate": animate}))  # type: ignore

        # Idle + tap -> compact + new chat
        popup.has_background_activity = lambda: False  # type: ignore
        popup.handle_hotkey_tap()
        self.assertEqual(calls[-1], ("show", {"force_expanded": False, "start_new_chat": True}))

        # Idle + hold -> expanded + new chat
        popup.handle_hotkey_hold()
        self.assertEqual(calls[-1], ("show", {"force_expanded": True, "start_new_chat": True}))

        # Background activity + tap -> expanded + resume same chat
        popup.has_background_activity = lambda: True  # type: ignore
        popup.handle_hotkey_tap()
        self.assertEqual(calls[-1], ("show", {"force_expanded": True, "start_new_chat": False}))

        # Background activity + hold -> expanded + resume same chat
        popup.handle_hotkey_hold()
        self.assertEqual(calls[-1], ("show", {"force_expanded": True, "start_new_chat": False}))

        # Visible + compact + hold -> expand
        popup._visible = True
        popup._expanded = False
        popup.handle_hotkey_hold()
        self.assertEqual(calls[-1], ("expand", {"animate": True}))

        # Visible + tap -> hide
        popup.handle_hotkey_tap()
        self.assertEqual(calls[-1], ("hide", {}))


class TestTrayIcon(unittest.TestCase):
    def test_create_tray_icon_image(self) -> None:
        img = create_tray_icon_image(64)
        self.assertIsInstance(img, Image.Image)
        self.assertEqual(img.size, (64, 64))
        self.assertEqual(img.mode, "RGBA")
        # Center nucleus should be bright warm amber/gold (R > G > B)
        r, g, b, a = img.getpixel((32, 32))
        self.assertGreater(a, 200)
        self.assertGreater(r, g)
        self.assertGreater(g, b)


class TestAgentBackendFixes(unittest.TestCase):
    def test_patch_antigravity_no_window_injects_creationflags_and_is_idempotent(self) -> None:
        calls: list[tuple[tuple, dict]] = []

        class FakeStartupInfo:
            def __init__(self) -> None:
                self.dwFlags = 0
                self.wShowWindow = -1

        class FakeSubprocess:
            PIPE = "PIPE_SENTINEL"
            CREATE_NO_WINDOW = 0x08000000
            STARTF_USESHOWWINDOW = 1
            SW_HIDE = 0
            STARTUPINFO = FakeStartupInfo

            def Popen(self, *args, **kwargs):
                calls.append((args, kwargs))
                return "PROC"

        class FakeModule:
            subprocess = FakeSubprocess()

        fake_mod = FakeModule()
        self.assertTrue(patch_antigravity_no_window(fake_mod))
        proxy_once = fake_mod.subprocess
        self.assertTrue(patch_antigravity_no_window(fake_mod))
        self.assertIs(fake_mod.subprocess, proxy_once)
        self.assertEqual(fake_mod.subprocess.PIPE, "PIPE_SENTINEL")

        result = fake_mod.subprocess.Popen(["localharness.exe"], stdin=fake_mod.subprocess.PIPE)
        self.assertEqual(result, "PROC")
        self.assertEqual(len(calls), 1)
        args, kwargs = calls[0]
        self.assertEqual(args, (["localharness.exe"],))
        self.assertEqual(kwargs["stdin"], "PIPE_SENTINEL")
        if os.name == "nt":
            self.assertTrue(kwargs["creationflags"] & FakeSubprocess.CREATE_NO_WINDOW)
            self.assertTrue(kwargs["startupinfo"].dwFlags & FakeSubprocess.STARTF_USESHOWWINDOW)
            self.assertEqual(kwargs["startupinfo"].wShowWindow, FakeSubprocess.SW_HIDE)

    def test_format_agent_error_truncates_harness_stderr(self) -> None:
        noisy = (
            "Harness process exited unexpectedly (WS close code 1006). "
            "Harness stderr: " + ("ERROR: logging before google.Init: verbose line\n" * 20)
        )
        formatted = _format_agent_error(RuntimeError(noisy))
        self.assertLessEqual(len(formatted), 500)
        self.assertIn("WS close code 1006", formatted)
        self.assertIn("session was reset", formatted)

    def test_chat_store_ensure_agent_conversation_id_persists_valid_uuid(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "chats.json"
            store = ChatStore(path)
            chat = store.create_chat(model="gemini-3.5-flash-lite")
            cid = chat["id"]

            conv_id_1, created_1 = store.ensure_agent_conversation_id(cid)
            self.assertTrue(created_1)
            self.assertGreaterEqual(len(conv_id_1), 32)
            self.assertRegex(conv_id_1, r"^[a-zA-Z0-9-]+$")

            conv_id_2, created_2 = store.ensure_agent_conversation_id(cid)
            self.assertFalse(created_2)
            self.assertEqual(conv_id_2, conv_id_1)

            reloaded = ChatStore(path)
            conv_id_3, created_3 = reloaded.ensure_agent_conversation_id(cid)
            self.assertFalse(created_3)
            self.assertEqual(conv_id_3, conv_id_1)

    def test_format_prior_context_prompt(self) -> None:
        self.assertEqual(format_prior_context_prompt([], "Hello"), "Hello")
        seeded = format_prior_context_prompt(
            [
                {"role": "user", "text": "Find my passport"},
                {"role": "model", "text": "Found it at Desktop\\passport.jpeg"},
            ],
            "Copy it over",
        )
        self.assertIn("[Previous conversation history]", seeded)
        self.assertIn("User: Find my passport", seeded)
        self.assertIn("Assistant: Found it at Desktop\\passport.jpeg", seeded)
        self.assertIn("[Current user message]\nCopy it over", seeded)


if __name__ == "__main__":
    unittest.main()
