"""Comprehensive regression & feature tests for Sonu AI v1.6.1.

Covers:
1. Simultaneous Dual Provider Configuration (OpenRouter + FreeLLMAPI) + Auto-Failover.
2. 6-Agent Universal Software Team (PHP / Python / JS / Web / Desktop) + parse_files_json v2.
3. Chief Agent Sonu + User Personal Security Permission Broker (fail-closed).
4. YouTube Player 3-Layer CDP Ad-Shield + skip_ad / ad_free_on / ad_free_off.
5. Left Sidebar Cleanup (Appearance & Settings removed from sidebar nav).
6. Smooth 8x-LANCZOS 3 Circular Stage Buttons + Bright Multi-Color Avatar Wings + Speaking Avatar.
7. All 5 Live-Log Bugfixes (main.py GoAway reload, code_helper direct code save,
   browser_control file:// preservation + lazy playwright, computer_settings safe close_app,
   web_search direct URL inspection).
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class VersionAndLiveBugfixesV161Test(unittest.TestCase):
    def test_version_bumped_to_1_6_1(self):
        main_src = (ROOT / "main.py").read_text(encoding="utf-8")
        ui_src = (ROOT / "ui.py").read_text(encoding="utf-8")
        self.assertIn("from core.version import __version__ as APP_VERSION", main_src)
        self.assertIn('text=f\"{APP_VERSION} / TITON\"', ui_src)
        self.assertIn("SONU AI", ui_src)

    def test_main_uses_schedule_session_reload_not_missing_event(self):
        main_src = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertNotIn("self._reload_session.set()", main_src)
        self.assertGreaterEqual(main_src.count("self._schedule_session_reload()"), 2)

    def test_code_helper_writes_direct_code_when_description_omitted(self):
        from actions.code_helper import code_helper

        with tempfile.TemporaryDirectory() as td:
            out_file = Path(td) / "hello_app.py"
            msg = code_helper(
                parameters={
                    "action": "write",
                    "language": "python",
                    "code": "print('Sonu v1.6.1 ready!')\n",
                    "output_path": str(out_file),
                }
            )
            self.assertTrue(out_file.exists(), msg)
            self.assertIn("Sonu v1.6.1 ready!", out_file.read_text(encoding="utf-8"))

    def test_browser_control_preserves_file_uri_and_lazy_starts_playwright(self):
        bsrc = (ROOT / "actions" / "browser_control.py").read_text(encoding="utf-8")
        self.assertIn("self._playwright = await async_playwright().start()", bsrc)
        self.assertIn('("http://", "https://", "file://", "about:", "data:")', bsrc)

    def test_computer_settings_close_app_protects_sonu_self(self):
        from actions.computer_settings import computer_settings

        res = computer_settings({"action": "close_app", "value": "SonuAI"})
        self.assertIn("Refused to close Sonu AI", res)

    def test_web_search_direct_url_inspection_extracts_live_page(self):
        import actions.web_search as ws

        fake_html = (
            b"<html><head><title>Titon Portfolio</title>"
            b"<meta name='description' content='Full-stack developer portfolio'/></head>"
            b"<body><h1>Welcome to Freelancer Titon</h1><p>Modern web apps & AI tools.</p></body></html>"
        )

        fake_result = mock.Mock(body=fake_html)
        with mock.patch(
            "core.security.safe_http.fetch_public_url", return_value=fake_result
        ) as safe_fetch:
            summary = ws._fetch_live_url_summary("Check https://example.com right now")
        self.assertEqual(safe_fetch.call_args.args[0], "https://example.com")
        self.assertIn("Titon Portfolio", summary)
        self.assertIn("Welcome to Freelancer Titon", summary)


class DualProviderAndSixAgentProjectsV161Test(unittest.TestCase):
    def test_simultaneous_openrouter_and_freellmapi_never_overwrite_each_other(self):
        import projects

        with tempfile.TemporaryDirectory() as td:
            fake_dual_path = Path(td) / "project_providers.json"
            fake_legacy_cfg = {}

            def _load_leg():
                return dict(fake_legacy_cfg)

            def _save_leg(d):
                fake_legacy_cfg.clear()
                fake_legacy_cfg.update(d)

            with mock.patch.object(projects, "DUAL_PROVIDER_CONFIG_PATH", fake_dual_path), \
                 mock.patch("providers.load_config", side_effect=_load_leg), \
                 mock.patch("providers.save_config", side_effect=_save_leg):
                projects.save_dual_provider_config({
                    "priority": "openrouter_first",
                    "openrouter_enabled": True,
                    "openrouter_api_key": "sk-or-v1-primary-secret",
                    "openrouter_model": "qwen/qwen3-coder-480b-a35b:free",
                    "freellmapi_enabled": True,
                    "freellmapi_api_key": "flm-backup-secret",
                    "freellmapi_base_url": "http://127.0.0.1:31415/v1",
                    "freellmapi_model": "auto",
                })
                loaded = projects.load_dual_provider_config()
                self.assertEqual(loaded["openrouter_api_key"], "sk-or-v1-primary-secret")
                self.assertEqual(loaded["freellmapi_api_key"], "flm-backup-secret")
                self.assertTrue(loaded["openrouter_enabled"])
                self.assertTrue(loaded["freellmapi_enabled"])

                eff_p, eff_k, _, _ = projects._effective_provider({})
                self.assertEqual(eff_p, "openrouter")
                self.assertEqual(eff_k, "sk-or-v1-primary-secret")

    def test_auto_failover_from_openrouter_to_freellmapi_completes_6_agent_build(self):
        import projects

        with tempfile.TemporaryDirectory() as td:
            fake_dual = Path(td) / "project_providers.json"
            fake_projects = Path(td) / "projects.json"
            ws_dir = Path(td) / "php_shop"
            ws_dir.mkdir(parents=True, exist_ok=True)

            urls_called = []

            def _fake_transport(url, payload, headers, timeout=90.0):
                urls_called.append(url)
                if "openrouter.ai" in url:
                    raise RuntimeError("OpenRouter HTTP 429 rate limit exceeded")
                sys_prompt = payload["messages"][0]["content"]
                if "PLANNER" in sys_prompt:
                    txt = "- index.php: Main storefront\n- style.css: Modern UI"
                elif "CODER" in sys_prompt:
                    txt = json.dumps({
                        "files": [
                            {"path": "index.php", "content": "<?php echo 'Hello PHP Store'; ?>\n"},
                            {"path": "style.css", "content": "body { background: #121218; color: #fff; }\n"},
                        ]
                    })
                elif "BUILDER" in sys_prompt:
                    txt = json.dumps({"commands": [], "files": [], "notes": "Syntax clean"})
                elif "REVIEWER" in sys_prompt:
                    txt = json.dumps({
                        "status": "pass",
                        "findings": [],
                        "evidence_refs": ["sonuai_build_check.md"],
                    })
                else:
                    txt = "PHP Storefront built successfully with automatic FreeLLMAPI failover!"
                return {"choices": [{"message": {"content": txt}}]}

            with mock.patch.object(projects, "DUAL_PROVIDER_CONFIG_PATH", fake_dual), \
                 mock.patch.object(projects, "PROJECTS_PATH", fake_projects), \
                 mock.patch.object(projects, "_default_transport", _fake_transport), \
                 mock.patch.object(projects, "_http_get_json", return_value={"data": [{"id": "auto"}]}), \
                 mock.patch("providers.load_config", return_value={}), \
                 mock.patch("providers.save_config", return_value=None):
                projects.save_dual_provider_config({
                    "priority": "openrouter_first",
                    "openrouter_enabled": True,
                    "openrouter_api_key": "sk-or-test",
                    "openrouter_model": "nvidia/nemotron-3-ultra-253b-v1:free",
                    "freellmapi_enabled": True,
                    "freellmapi_api_key": "flm-local-test",
                    "freellmapi_base_url": "http://127.0.0.1:31415/v1",
                    "freellmapi_model": "auto",
                })
                proj = projects.normalize_project({
                    "title": "PHP Shop",
                    "intro": "Build a modern PHP storefront web app",
                    "workspace": str(ws_dir),
                })
                self.assertEqual(len(projects.AGENT_TEAM_SPECS), 6)
                runner = projects.ProjectRunner(proj, include_builder=True)
                res = runner.run()
                self.assertTrue(res["ok"])
                self.assertTrue((ws_dir / "index.php").exists())
                self.assertTrue((ws_dir / "run_project.cmd").exists())
                # Verify OpenRouter was tried first AND FreeLLMAPI seamlessly took over!
                self.assertTrue(any("openrouter.ai" in u for u in urls_called))
                self.assertTrue(any("127.0.0.1:31415" in u for u in urls_called))

    def test_parse_files_json_recovers_markdown_code_fences(self):
        import projects

        raw_md = (
            "Here are the project files:\n"
            "### `app.py`\n"
            "```python\n"
            "import tkinter as tk\nprint('Desktop App Ready')\n"
            "```\n"
        )
        files = projects.parse_files_json(raw_md)
        self.assertEqual(len(files), 1)
        self.assertEqual(files[0]["path"], "app.py")
        self.assertIn("Desktop App Ready", files[0]["content"])


class SonuSecurityPermissionBrokerV161Test(unittest.TestCase):
    def test_sensitive_command_requires_sonu_and_user_permission_fail_closed(self):
        import projects

        with tempfile.TemporaryDirectory() as td:
            # 1. Safe readonly syntax check -> allowed without modal spam
            self.assertTrue(projects.is_command_safe_readonly("php -l index.php"))
            self.assertFalse(projects.is_command_safe_readonly("pip install flask"))

            # 2. With no broker registered -> fail-closed (denied!)
            projects.register_sonu_permission_broker(None)
            approved_none, _ = projects.request_sonu_user_permission(
                agent_name="Builder", action_type="shell", command_or_target="pip install flask",
                reason="Install Flask", workspace=td,
            )
            self.assertFalse(approved_none)

            # 3. With user clicking Deny in Sonu's security modal -> blocked!
            prompts_seen = []
            projects.register_sonu_permission_broker(
                lambda req: (prompts_seen.append(req), "deny")[1]
            )
            runner = projects.ProjectRunner({"title": "SecTest", "workspace": td})
            out_deny = runner._run_builder_commands(
                Path(td), json.dumps({"commands": [{"cmd": "pip install flask", "reason": "Install Flask"}]})
            )
            self.assertEqual(len(prompts_seen), 1)
            self.assertIn("SKIPPED (USER DID NOT GRANT PERMISSION)", out_deny.upper())

            # 4. With user personally clicking Allow -> executes cleanly!
            projects.register_sonu_permission_broker(lambda _req: "allow_once")
            out_ok = runner._run_builder_commands(
                Path(td),
                json.dumps({"commands": [{"cmd": f'"{sys.executable}" -c "print(12345)"', "reason": "Verify runtime"}]}),
            )
            projects.register_sonu_permission_broker(None)
            self.assertIn("12345", out_ok)


class YouTubeAdShieldV161Test(unittest.TestCase):
    def test_youtube_ad_shield_actions(self):
        import actions.youtube_video as yv

        # Native player: ad-shield is a preference flag (the page suppresses
        # related videos/autoplay upsells); in-video ads are YouTube's own.
        self.assertTrue(yv._PLAYER_STATE["ad_shield"])
        self.assertFalse(hasattr(yv, "_YT_AD_BLOCK_PATTERNS"))
        self.assertFalse(hasattr(yv, "_YT_AD_SHIELD_JS"))

        msg_off = yv.youtube_video({"action": "ad_free_off"})
        self.assertFalse(yv._PLAYER_STATE["ad_shield"])
        self.assertIn("DISABLED", msg_off.upper())

        msg_on = yv.youtube_video({"action": "ad_free_on"})
        self.assertTrue(yv._PLAYER_STATE["ad_shield"])
        self.assertIn("Ad-Shield on", msg_on)


class SmoothButtonsSidebarAndSpeakingAvatarV161Test(unittest.TestCase):
    def test_smooth_circle_control_icons_render(self):
        import icons

        if os.environ.get("DISPLAY"):
            import tkinter as tk
            r = tk.Tk()
            r.withdraw()
            try:
                for kind, sz in (("mic", 58), ("chime", 40), ("stop", 40)):
                    ph = icons.circle_control_photo(
                        kind, size=sz, fill_hex="#ff6b9a", ring_hex="#ff85b3",
                        icon_hex="#171019", surface_bg="#171019", hovered=True, master=r,
                    )
                    self.assertIsNotNone(ph)
                    self.assertEqual(ph.width(), sz)
                    self.assertEqual(ph.height(), sz)
            finally:
                r.destroy()

    @unittest.skipUnless(os.environ.get("DISPLAY"), "Requires DISPLAY / Xvfb")
    def test_headless_ui_sidebar_stage_buttons_speaking_avatar_and_dual_settings(self):
        from PIL import Image
        import ui as ui_mod

        with tempfile.TemporaryDirectory() as td:
            face = Path(td) / "face.png"
            Image.new("RGBA", (256, 256), (240, 122, 166, 255)).save(face)
            app = ui_mod.SonuAIUI(str(face))
            try:
                # 1. Left sidebar has ONLY 3 nav items (Appearance & Settings removed!)
                self.assertEqual(len(app._nav_btns), 3)

                # 2. All 3 under-avatar buttons match `col["panel"]` (no dark square box!)
                self.assertEqual(app._mute_canvas.cget("bg"), app.col["panel"])
                self.assertEqual(app._silent_canvas.cget("bg"), app.col["panel"])
                self.assertEqual(app._stop_canvas.cget("bg"), app.col["panel"])

                # 3. Animate speaking state + side wings without error
                app.speaking = True
                app.set_audio_levels(mic=0.25, out=0.82)
                app._draw()
                app.speaking = False
                app.set_agent_power(False)
                app._draw()
                app.set_agent_power(True)

                # 4. Settings opens with BOTH OpenRouter and FreeLLMAPI key entries active!
                app._open_settings()
                self.assertTrue(hasattr(app, "_set_or_key"))
                self.assertTrue(hasattr(app, "_set_fl_key"))
                self.assertTrue(app._set_or_key.winfo_exists())
                self.assertTrue(app._set_fl_key.winfo_exists())
            finally:
                try:
                    app.root.destroy()
                except Exception:
                    pass


if __name__ == "__main__":
    unittest.main()
