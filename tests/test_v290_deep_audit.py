"""v2.9.2 deep-audit regression tests (second full-project pass).

Areas re-verified per user direction: conversation chat, long-term
memory, offline voice, screen vision, camera, project agents — with
special focus on agent mouse/keyboard/shortcut control.

Bugs found & fixed in this pass:
1. computer_control._smart_type sent SHORT Bangla text to pyautogui
   typewrite, which silently drops non-ASCII → garbled typing.
2. computer_control._type_text claimed success for Unicode text when
   pyperclip was unavailable (nothing actually typed).
3. Hotkey/press key names were not normalized — "Ctrl+C", "Win+R",
   "Return" from the model raised in pyautogui. Aliases now map.
4. computer_control click passed LLM string coords through uncast.
5. Executor "hard timeout" used `with ThreadPoolExecutor` whose exit
   shutdown(wait=True) blocked until the hung tool finished anyway.
6. Memory: corrupt long_term.json returned empty memory and the next
   save wiped a lifetime of facts — now the lifelong DB mirror is
   consulted on corruption too (and the JSON file is repaired).
7. Installer workflow uploaded the SAME exe under two artifact names
   (legacy "SonuAI-Setup-offline-voice" + versioned) — now exactly one.
"""

import sys
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class SmartTypeUnicodeTest(unittest.TestCase):
    def _patch_pg(self, cc):
        fake_pg = mock.MagicMock()
        return fake_pg, [
            mock.patch.object(cc, "_ensure_pyautogui", lambda: None),
            mock.patch.object(cc, "_pg", return_value=fake_pg),
        ]

    def test_short_bangla_uses_clipboard_not_typewrite(self):
        import actions.computer_control as cc

        fake_pg, patches = self._patch_pg(cc)
        with patches[0], patches[1], mock.patch.object(cc, "pyperclip") as mclip:
            out = cc._smart_type("কেমন আছো?", clear_first=False)
        self.assertIn("Smart-typed (clipboard)", out)
        mclip.copy.assert_called_once_with("কেমন আছো?")
        fake_pg.typewrite.assert_not_called()

    def test_short_ascii_still_typewrites(self):
        import actions.computer_control as cc

        fake_pg, patches = self._patch_pg(cc)
        with patches[0], patches[1]:
            out = cc._smart_type("hello", clear_first=False)
        self.assertIn("Smart-typed:", out)
        fake_pg.typewrite.assert_called_once()

    def test_unicode_without_pyperclip_is_honest(self):
        import actions.computer_control as cc

        fake_pg, patches = self._patch_pg(cc)
        with patches[0], patches[1], mock.patch.object(cc, "_PYPERCLIP", False):
            out = cc._type_text("সালাম বন্ধু")
        self.assertIn("Nothing was typed", out)
        fake_pg.typewrite.assert_not_called()


class KeyNormalizationTest(unittest.TestCase):
    def _run(self, fn):
        import actions.computer_control as cc

        fake_pg = mock.MagicMock()
        with mock.patch.object(cc, "_ensure_pyautogui", lambda: None), \
             mock.patch.object(cc, "_pg", return_value=fake_pg):
            out = fn(cc)
        return out, fake_pg

    def test_ctrl_shift_t_normalized(self):
        out, pg = self._run(lambda cc: cc._hotkey("Ctrl", "Shift", "T"))
        self.assertEqual(pg.hotkey.call_args.args, ("ctrl", "shift", "t"))
        self.assertIn("ctrl+shift+t", out)

    def test_win_key_alias(self):
        out, pg = self._run(lambda cc: cc._hotkey("Win", "R"))
        self.assertEqual(pg.hotkey.call_args.args, ("winleft", "r"))

    def test_press_combo_string_delegates_to_hotkey(self):
        out, pg = self._run(lambda cc: cc._press("ctrl+c"))
        self.assertEqual(pg.hotkey.call_args.args, ("ctrl", "c"))

    def test_press_return_alias(self):
        out, pg = self._run(lambda cc: cc._press("Return"))
        self.assertEqual(pg.press.call_args.args, ("enter",))

    def test_click_string_coords_cast(self):
        out, pg = self._run(lambda cc: cc._click(x="800", y="450"))
        pg.click.assert_called_once_with(800, 450, button="left", clicks=1)
        self.assertIn("800", out)


class ExecutorHardTimeoutTest(unittest.TestCase):
    def test_timeout_returns_promptly_not_after_tool(self):
        import agent.executor as ex

        def _slow(tool, params, speak):
            time.sleep(1.5)
            return "late"

        with mock.patch.object(ex, "_call_tool", _slow), \
             mock.patch.object(ex, "TOOL_TIMEOUT_S", 0.3):
            t0 = time.monotonic()
            out = ex._call_tool_with_timeout("slow_tool", {}, None)
            elapsed = time.monotonic() - t0
        self.assertIn("timed out", out)
        self.assertLess(elapsed, 1.0, "must not wait for the hung tool to finish")


class CorruptMemoryRestoreTest(unittest.TestCase):
    def test_corrupt_json_restored_from_lifelong_db(self):
        import json
        import tempfile

        from memory import memory_manager as mm

        facts = mm._empty_memory()
        facts["notes"]["user_name"] = {"value": "Titon", "updated": "2026-12-31"}
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            mp = td / "long_term.json"
            mp.write_text("{corrupt json!!", encoding="utf-8")
            with mock.patch.object(mm, "MEMORY_PATH", mp), \
                 mock.patch.object(mm, "_lifelong_paths", return_value=(td / "db.db", td / "bak")), \
                 mock.patch("memory.lifelong_engine.load_active_dict_from_db", return_value=facts):
                out = mm.load_memory()
            self.assertEqual(out["notes"]["user_name"]["value"], "Titon")
            repaired = json.loads(mp.read_text(encoding="utf-8"))
            self.assertEqual(repaired["notes"]["user_name"]["value"], "Titon")


class SingleInstallerArtifactTest(unittest.TestCase):
    def test_workflow_uploads_exactly_one_artifact(self):
        src = (ROOT / ".github" / "workflows" / "windows-installer.yml").read_text(encoding="utf-8")
        self.assertEqual(src.count("uses: actions/upload-artifact"), 1)
        self.assertNotIn("name: SonuAI-Setup-offline-voice", src)
        self.assertIn("SonuAI-v${{ steps.source_version.outputs.version }}-Windows-Installer", src)


if __name__ == "__main__":
    unittest.main()
