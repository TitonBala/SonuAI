"""Character / profile / language-lock system tests.

Run: python -m pytest tests/test_character_system.py -q
     (or python -m unittest tests.test_character_system -v)

Everything runs against TEMP directories — the real config/ and memory/
folders are never touched.
"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import user_profile as up
import memory.memory_manager as mm


class _PatchMixin:
    """Redirect user_profile + memory_manager paths into a temp dir."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="sonuai_prof_"))
        self._saved = {
            "CONFIG_DIR": up.CONFIG_DIR,
            "PROFILE_PATH": up.PROFILE_PATH,
            "CHARACTERS_PATH": up.CHARACTERS_PATH,
            "BASE_DIR": up.BASE_DIR,
            "MM_BASE_DIR": mm.BASE_DIR,
            "MM_PATH": mm.MEMORY_PATH,
            "MM_SCOPE": mm.get_character_scope(),
        }
        up.BASE_DIR = self.tmp
        up.CONFIG_DIR = self.tmp / "config"
        up.PROFILE_PATH = up.CONFIG_DIR / "profile.json"
        up.CHARACTERS_PATH = up.CONFIG_DIR / "characters.json"
        mm.BASE_DIR = self.tmp
        mm.set_character_scope(None)

    def tearDown(self):
        up.BASE_DIR = self._saved["BASE_DIR"]
        up.CONFIG_DIR = self._saved["CONFIG_DIR"]
        up.PROFILE_PATH = self._saved["PROFILE_PATH"]
        up.CHARACTERS_PATH = self._saved["CHARACTERS_PATH"]
        mm.BASE_DIR = self._saved["MM_BASE_DIR"]
        mm.set_character_scope(self._saved["MM_SCOPE"])
        mm.MEMORY_PATH = self._saved["MM_PATH"]
        try:
            import shutil
            shutil.rmtree(self.tmp, ignore_errors=True)
        except Exception:
            pass


class LanguagePolicyTest(_PatchMixin, unittest.TestCase):

    def test_default_language_is_hindi(self):
        self.assertEqual(up.DEFAULT_LANG, "hi")
        self.assertEqual(up.get_profile()["language"], "hi")

    def test_normalize_accepts_only_three(self):
        for ok in ("hi", "hindi", "HINDI", "हिन्दी", "en", "English",
                   "bn", "Bengali", "বাংলা", "Bangla"):
            self.assertNotEqual(up.normalize_lang(ok), "",
                                msg=f"should accept {ok!r}")
        for bad in ("fr", "french", "urdu", "اردو", "chinese", "中文",
                    "turkish", "turk", "", None, "  ", "de"):
            self.assertEqual(up.normalize_lang(bad), "",
                             msg=f"should reject {bad!r}")

    def test_normalize_canonical(self):
        self.assertEqual(up.normalize_lang("hi"), "hi")
        self.assertEqual(up.normalize_lang("en"), "en")
        self.assertEqual(up.normalize_lang("bn"), "bn")

    def test_language_lock_mentions_only_three(self):
        txt = up.language_lock_text("hi")
        self.assertIn("हिन्दी", txt)
        self.assertIn("English", txt)
        self.assertIn("বাংলা", txt)
        self.assertIn("hi", txt)                      # active language injected
        for forbidden in ("French", "Turkish", "Urdu", "Chinese", "German"):
            self.assertNotIn(forbidden, txt)

    def test_prompt_extras_contains_lock_and_character(self):
        prof = up.save_profile({"wizard_completed": True, "language": "bn",
                                "active_character": "girlfriend",
                                "user": {"name": "Rahul", "age": "24"}})
        extras = up.prompt_extras(prof)
        self.assertIn("LANGUAGE LOCK", extras)
        self.assertIn("বাংলা (bn)", extras)
        self.assertIn("girlfriend", extras)
        self.assertIn("Rahul", extras)
        self.assertIn("age: 24", extras.lower().replace("age :", "age:"))


class CharacterRegistryTest(_PatchMixin, unittest.TestCase):

    def test_four_characters_present(self):
        chars = up.ensure_characters()
        self.assertEqual(set(chars), {"bestfriend", "girlfriend",
                                      "daughter", "sister"})
        for cid, ch in chars.items():
            self.assertTrue(ch.get("voice"), f"{cid} needs a voice")
            self.assertTrue(ch.get("mode"), f"{cid} needs a mode")
            self.assertTrue(ch.get("theme"), f"{cid} needs a theme")
            self.assertTrue(ch.get("overlay"), f"{cid} needs an overlay")

    def test_daughter_age_guard(self):
        chars = up.load_characters()
        self.assertEqual(chars["daughter"].get("min_age_guard"), 13)

    def test_overlay_files_exist_on_disk(self):
        root = Path(__file__).resolve().parent.parent
        for rel in ("core/persona/LANGUAGE_LOCK.txt", "core/persona/bestfriend.txt",
                    "core/persona/girlfriend.txt", "core/persona/daughter.txt",
                    "core/persona/sister.txt"):
            self.assertTrue((root / rel).exists(), f"missing {rel}")
        daughter = (root / "core/persona/daughter.txt").read_text(encoding="utf-8")
        self.assertIn("AGE GUARD", daughter)
        self.assertIn("under 13", daughter)

    def test_character_of_fallback(self):
        ch = up.character_of({"active_character": "nope"})
        self.assertEqual(ch.get("voice"), "Zephyr")   # defaults to bestfriend


class WizardFinalizeTest(_PatchMixin, unittest.TestCase):

    def test_finalize_writes_profile_and_flags(self):
        import wizard
        prof = wizard.finalize_setup("en", "sister", "Ayesha", "21")
        self.assertTrue(prof["wizard_completed"])
        self.assertEqual(prof["language"], "en")
        self.assertEqual(prof["active_character"], "sister")
        self.assertEqual(prof["user"]["name"], "Ayesha")
        self.assertEqual(prof["user"]["age"], "21")
        self.assertTrue(up.is_setup_complete())

    def test_finalize_rejects_bad_language_falls_back_to_hindi(self):
        import wizard
        prof = wizard.finalize_setup("klingon", "girlfriend", "X", "30")
        self.assertEqual(prof["language"], "hi")

    def test_finalize_rejects_bad_character(self):
        import wizard
        prof = wizard.finalize_setup("hi", "dragon", "X", "30")
        self.assertEqual(prof["active_character"], "bestfriend")

    def test_finalize_seeds_all_four_memories(self):
        import wizard
        wizard.finalize_setup("hi", "bestfriend", "Rahul", "24")
        for cid in up.CHARACTER_IDS:
            mm.set_character_scope(cid)
            mem = mm.load_memory()
            self.assertEqual(mem["identity"]["name"]["value"], "Rahul",
                             f"{cid} should know the name")
            self.assertEqual(mem["identity"]["age"]["value"], "24",
                             f"{cid} should know the age")
            self.assertEqual(mem["identity"]["language"]["value"], "hi",
                             f"{cid} should know the language")
        mm.set_character_scope(None)


class MemoryIsolationTest(_PatchMixin, unittest.TestCase):

    def test_memories_do_not_leak_between_characters(self):
        mm.set_character_scope("bestfriend")
        mm.update_memory({"notes": {"favorite_food": {"value": "loves pizza"}}})

        mm.set_character_scope("girlfriend")
        mem = mm.load_memory()
        self.assertNotIn("favorite_food", mem.get("notes", {}),
                         "girlfriend must NOT see bestfriend's memory")
        found = mm.search_memory("pizza")
        self.assertIn("don't have anything", found)

        mm.set_character_scope("bestfriend")
        found = mm.search_memory("pizza")
        self.assertIn("loves pizza", found)

    def test_scope_paths_are_separate_files(self):
        mm.set_character_scope("sister")
        p1 = mm.MEMORY_PATH
        mm.set_character_scope("daughter")
        p2 = mm.MEMORY_PATH
        self.assertNotEqual(p1, p2)
        self.assertIn(os.path.join("characters", "sister"), str(p1))
        self.assertIn(os.path.join("characters", "daughter"), str(p2))

    def test_default_scope_is_legacy_file(self):
        mm.set_character_scope(None)
        self.assertEqual(mm.MEMORY_PATH.name, "long_term.json")
        self.assertNotIn("characters", str(mm.MEMORY_PATH))

    def test_switch_persists_style_per_character(self):
        # voice chosen inside bestfriend must not follow to girlfriend
        mm.set_character_scope("bestfriend")
        mm.update_memory({"preferences": {"assistant_voice": {"value": "Zephyr"}}})
        mm.set_character_scope("girlfriend")
        mem = mm.load_memory()
        self.assertNotIn("assistant_voice", mem.get("preferences", {}))


if __name__ == "__main__":
    unittest.main(verbosity=2)
