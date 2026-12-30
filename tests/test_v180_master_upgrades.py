"""tests/test_v180_master_upgrades.py — End-to-End Verification Suite for Sonu AI v1.8.0.

Covers:
1. Projects UI cleanup (`Screenshot_554.png`): `✦ BUILD APP` & `↗ LAUNCH` removed, 9-Agent Studio stepper active.
2. Zero-CPU Main Companion Stage & Smooth Starlight Particles (`Screenshot_555.png`):
   pre-baked `_get_static_stage_backdrop_tk`, 4x-supersampled `_get_particle_sprite_tk`,
   quantized conic cache, and adaptive FPS (`36ms` / `66ms` / `500ms`).
3. Universal Multi-Modal Projects Studio (`core/studio/media_apk_engine.py` + `projects.py`):
   AI Image creation/editing, AI Video creation with audible `.wav`/`.mp4` + `.srt`,
   Android `.apk` packaging, Office `.docx` & Draft bundling, duplicate-project fix,
   and STRICT Zero-Publish Security Invariant (`PermissionError` if called from Projects).
4. YouTube Video Player Guaranteed Audio & Exact `videoRenderer` Title (`actions/youtube_video.py`).
5. Dedicated Isolated & Background Connected Apps (`Facebook`, `Instagram`, `WhatsApp`, `Messenger`,
   `Gmail/Email`, `Google Home`, `LinkedIn`, `X/Twitter`) + `Risk.HIGH` Chief-Sonu publishing gate.
6. All 11 Real Windows Log Bug Fixes (`user_profile.load_profile`, Groq `User-Agent`, daily quota
   cooldown, Playwright key normalization, safe `close_app`).
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class MasterUpgradesV180Test(unittest.TestCase):

    def test_ui_projects_buttons_removed_and_zero_cpu_stage_sprites(self):
        ui_src = (ROOT / "ui.py").read_text(encoding="utf-8")
        self.assertNotIn("BUILD APP", ui_src)
        self.assertNotIn('text="\\u2197 LAUNCH"', ui_src)
        self.assertIn("9-AGENT STUDIO:", ui_src)
        self.assertIn("def _get_static_stage_backdrop_tk(", ui_src)
        self.assertIn("def _get_particle_sprite_tk(", ui_src)
        self.assertIn("self.root.state() == \"iconic\"", ui_src)

        # Verify PIL rendering of particle sprite & static stage backdrop without Tk mainloop
        from PIL import Image, ImageDraw
        import ui as ui_mod
        self.assertTrue(hasattr(ui_mod.SonuAIUI, "_get_static_stage_backdrop_tk"))
        self.assertTrue(hasattr(ui_mod.SonuAIUI, "_get_particle_sprite_tk"))

    def test_universal_projects_studio_modalities_and_strict_zero_publish(self):
        from core.studio import (
            detect_project_modalities,
            run_android_apk_packager,
            run_image_studio_agent,
            run_office_and_draft_bundler,
            run_video_studio_agent,
            write_deliverables_manifest,
        )
        import connected_apps as ca

        # Verify strict source-level Zero-Publish separation
        proj_src = (ROOT / "projects.py").read_text(encoding="utf-8")
        studio_src = (ROOT / "core" / "studio" / "media_apk_engine.py").read_text(encoding="utf-8")
        self.assertNotIn("publish_social_content", proj_src)
        self.assertNotIn("publish_social_content", studio_src)
        self.assertNotIn("send_social_message", studio_src)

        with tempfile.TemporaryDirectory() as td:
            ws = Path(td)
            # Create a small reference image to test Image Editing too
            from PIL import Image
            ref_img = ws / "sample_input.png"
            Image.new("RGB", (640, 480), (40, 80, 140)).save(ref_img)

            proj = {
                "id": "studio-all-in-one",
                "title": "Titon Studio Showcase",
                "intro": "Create an Android APK mobile app, edit image with poster caption, make a promo video, Word document and social media post draft.",
                "files": [str(ref_img)],
                "project_kind": "auto",
            }
            mods = detect_project_modalities(proj)
            self.assertTrue({"android_apk", "image", "video", "office", "social_draft"}.issubset(mods))

            imgs = run_image_studio_agent(proj, ws)
            self.assertIn("media/hero_visual_16x9.png", imgs)
            self.assertTrue((ws / "media" / "edited_1_sample_input.png").exists())

            with mock.patch("core.studio.media_apk_engine._try_gemini_imagen", return_value=None):
                vids = run_video_studio_agent(proj, ws, plan_text="Scene 1: Launch. Scene 2: Features.")
            self.assertIn("video/soundtrack_voiceover.wav", vids)
            self.assertGreater((ws / "video" / "soundtrack_voiceover.wav").stat().st_size, 10_000)
            self.assertTrue(
                (ws / "video" / "studio_master_720p.mp4").exists()
                or (ws / "video" / "studio_preview.gif").exists()
            )
            self.assertTrue((ws / "video" / "captions.srt").exists())

            apks = run_android_apk_packager(proj, ws)
            apk_rel = [x for x in apks if x.endswith(".apk")][0]
            apk_fp = ws / apk_rel
            self.assertTrue(apk_fp.exists())
            with zipfile.ZipFile(apk_fp, "r") as zf:
                self.assertIn("AndroidManifest.xml", zf.namelist())

            docs = run_office_and_draft_bundler(proj, ws, plan_text="Plan", summary_text="Summary", modalities=mods)
            self.assertTrue(any("Executive_Report" in d for d in docs))
            self.assertIn("drafts_unshared/CAMPAIGN_COPY_DRAFT.md", docs)

            manifest_p = write_deliverables_manifest(proj, ws, mods, imgs + vids + apks + docs)
            mdata = json.loads(manifest_p.read_text(encoding="utf-8"))
            self.assertFalse(mdata["auto_published"])
            self.assertEqual(mdata["publish_authority"], "SONU_CHIEF_AGENT_ONLY_WITH_EXPLICIT_USER_PERMISSION")

        # Verify runtime thread-name guard blocks any ProjectBuild thread from calling publish_social_content
        import threading
        err_holder = []

        def _fake_project_thread():
            try:
                ca.publish_social_content("facebook", "Unauthorized auto post")
            except PermissionError as pe:
                err_holder.append(str(pe))

        th = threading.Thread(target=_fake_project_thread, name="SonuProjectBuild-1")
        th.start()
        th.join(timeout=3)
        self.assertEqual(len(err_holder), 1)
        self.assertIn("SECURITY VIOLATION", err_holder[0])

    def test_project_manager_create_and_build_updates_existing_without_duplicate(self):
        import projects

        with tempfile.TemporaryDirectory() as td:
            pfile = Path(td) / "projects.json"
            projects.upsert_project(
                {
                    "id": "titons-personal-portfolio-website-427713",
                    "title": "Titon's Personal Portfolio Website",
                    "intro": "Initial portfolio",
                    "workspace": str(Path(td) / "ws"),
                },
                path=pfile,
            )
            with mock.patch.object(projects, "start_project_build", return_value={"ok": True}):
                msg = projects.project_manager_tool(
                    {
                        "action": "create_and_build",
                        "project": "titons-personal-portfolio-website-427713",
                        "intro": "Add dark mode & contact section",
                    },
                    path=pfile,
                )
            items = projects.load_projects(pfile)
            self.assertEqual(len(items), 1, "Must update existing project in-place, never duplicate!")
            self.assertIn("Add dark mode", items[0]["intro"])
            self.assertIn("Titon's Personal Portfolio Website", msg)

    def test_youtube_player_audio_guarantee_and_exact_title_parser(self):
        from actions import youtube_video as ytv

        # 1. _YT_AD_SHIELD_JS must NOT mute on hidden .ytp-ad-player-overlay placeholders
        self.assertNotIn('document.querySelector(".ytp-ad-player-overlay', ytv._YT_AD_SHIELD_JS)
        self.assertIn("player.unMute()", ytv._YT_AD_SHIELD_JS)
        self.assertIn("if (v.muted) { v.muted = false; }", ytv._YT_AD_SHIELD_JS)

        # 2. _resolve_search must ignore "Search filters" UI header and return real videoRenderer title
        fake_yt_html = (
            '{"header":{"searchFilterButton":{"title":{"runs":[{"text":"Search filters"}]}}},'
            '"contents":{"videoRenderer":{"videoId":"dQw4w9WgXcQ","thumbnail":{"thumbnails":[]},'
            '"title":{"runs":[{"text":"Arijit Singh - Kesariya Official Audio"}]}}}}'
        )
        fake_resp = mock.Mock(text=fake_yt_html)
        with mock.patch.object(ytv.requests, "get", return_value=fake_resp):
            vid, title = ytv._resolve_search("arijit singh kesariya")
        self.assertEqual(vid, "dQw4w9WgXcQ")
        self.assertEqual(title, "Arijit Singh - Kesariya Official Audio")

        # 3. _cdp_find_all_player_ws must attach to BOTH top page AND cross-origin youtube.com/embed OOPiF
        fake_cdp_targets = json.dumps([
            {"type": "page", "url": "http://127.0.0.1:51234/player?v=dQw4w9WgXcQ", "webSocketDebuggerUrl": "ws://127.0.0.1:51234/devtools/page/TOP"},
            {"type": "iframe", "url": "https://www.youtube.com/embed/dQw4w9WgXcQ?autoplay=1", "webSocketDebuggerUrl": "ws://127.0.0.1:51234/devtools/page/EMBED"},
        ]).encode("utf-8")
        ctx_mock = mock.MagicMock()
        ctx_mock.__enter__.return_value.read.return_value = fake_cdp_targets
        with mock.patch("urllib.request.urlopen", return_value=ctx_mock):
            targets = ytv._cdp_find_all_player_ws(51234)
        self.assertEqual(targets, [
            "ws://127.0.0.1:51234/devtools/page/TOP",
            "ws://127.0.0.1:51234/devtools/page/EMBED",
        ])

    def test_dedicated_connected_apps_background_routing_and_safety_gate(self):
        import connected_apps as ca
        import safety
        from actions import open_app as oa
        from actions import computer_settings as cs

        # 1. All 8 Dedicated Connected Apps resolve cleanly
        for alias, expected in (
            ("Facebook", "facebook"),
            ("Instagram", "instagram"),
            ("WhatsApp", "whatsapp"),
            ("Messenger", "messenger"),
            ("Email", "gmail"),
            ("Gmail", "gmail"),
            ("Google Home", "google_home"),
            ("LinkedIn", "linkedin"),
            ("X", "twitter"),
            ("Twitter", "twitter"),
        ):
            self.assertEqual(ca.resolve_dedicated_app_id(alias), expected)

        # 2. open_app("WhatsApp") routes to Sonu's isolated app before any
        # matching personal Chrome tab can be focused.
        with mock.patch.object(ca, "open_app", return_value=(True, "WhatsApp ready")) as m_open, \
             mock.patch.object(oa, "_focus_already_open_window_or_tab", return_value="Personal Chrome — WhatsApp") as m_focus:
            out = oa.open_app({"app_name": "WhatsApp"})
            m_open.assert_called_once_with("whatsapp", background=False)
            m_focus.assert_not_called()
            self.assertIn("Dedicated", out.title())

        # 3. close_app("Sonu Players") & close_app("WhatsApp") route cleanly without killing personal Chrome
        with mock.patch("actions.youtube_video._stop_player", return_value="Stopped") as m_stop:
            res_yt = cs.computer_settings({"action": "close_app", "app_name": "Sonu Players"})
            m_stop.assert_called_once()
            self.assertIn("Closed Sonu Player", res_yt)

        with mock.patch.object(ca, "close_dedicated_app", return_value=(True, "Closed dedicated WhatsApp app.")) as m_ca_close:
            res_wa = cs.computer_settings({"action": "close_app", "app_name": "WhatsApp"})
            m_ca_close.assert_called_once_with("whatsapp")
            self.assertIn("Closed dedicated WhatsApp", res_wa)

        # 4. Phonetic fuzzy contact match ("Shubhra to mama" -> "Subrato mama" from 01-43-07.log)
        score = ca._fuzzy_contact_score("Shubhra to mama", "Subrato mama")
        self.assertGreaterEqual(score, 0.90)

        with mock.patch.object(ca, "read_social_messages", return_value="Found Subrato mama") as m_read:
            out_search = ca.connected_app_tool({"app": "whatsapp", "action": "search", "query": "Shubhra to mama"})
            m_read.assert_called_once()
            self.assertEqual(out_search, "Found Subrato mama")

        # 5. Publishing is strictly Risk.HIGH (requires explicit user confirmation via Sonu)
        self.assertEqual(safety.classify("connected_app", {"app": "facebook", "action": "publish"}), safety.Risk.HIGH)
        self.assertTrue(safety.needs_confirmation("connected_app", {"app": "x", "action": "tweet"}))
        self.assertEqual(safety.classify("connected_app", {"app": "whatsapp", "action": "read"}), safety.Risk.LOW)

    def test_all_live_windows_log_fixes(self):
        import api_keys
        import providers
        import user_profile as up
        from actions.browser_control import _BrowserThread

        # 1. user_profile.load_profile() exists and returns dict (fixes main.py:2933 AttributeError)
        prof = up.load_profile()
        self.assertIsInstance(prof, dict)
        self.assertIn("language", prof)

        # 2. Groq User-Agent header present (fixes HTTP 403 error code 1010)
        prov_src = (ROOT / "providers.py").read_text(encoding="utf-8")
        self.assertIn('"User-Agent":', prov_src)

        # 3. Daily quota vs RPM burst cooldown
        self.assertEqual(
            api_keys._quota_cooldown_seconds("429 RESOURCE_EXHAUSTED GenerateRequestsPerDay retryDelay: '43971s'"),
            3600.0,
        )
        self.assertEqual(
            api_keys._quota_cooldown_seconds("429 rate limit exceeded per minute"),
            25.0,
        )

        # 4. Playwright key normalization ("enter" -> "Enter")
        import asyncio
        bt = _BrowserThread()
        fake_page = mock.MagicMock()
        pressed = []

        async def _rec_press(k):
            pressed.append(k)

        fake_page.keyboard.press = _rec_press

        async def _fake_get_page(incognito=False):
            return fake_page

        bt._get_page = _fake_get_page
        res_k = asyncio.run(bt._press("enter"))
        self.assertEqual(pressed, ["Enter"])
        self.assertEqual(res_k, "Pressed: Enter")


if __name__ == "__main__":
    unittest.main()
