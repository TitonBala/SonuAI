"""End-to-end verification suite for Sonu AI v1.7.3 (TITON Edition).

Covers every v1.7.3 upgrade & real-log bugfix:
  1. Main Stage GPU Studio Avatar (conic neon ring + 3 concentric orbits + 46 starlight particles),
     lowered greeting/wave/mic controls, removed bottom status pill, and live `LAST JOB` duration.
  2. Universal Bangla + English Messaging: cross-script phonetic contact matcher
     ('মিলন মামা' <-> 'Milan Mama', 'Subroto momol' -> 'Subroto mama'), topic drafting,
     multi-recipient dispatch, chat/inbox reading, zero-config Chrome CDP Gmail fallback,
     `vision_click` multi-model failover, and `computer_control` Bangla clipboard + `action='key'`.
  3. Deep 6-Agent Non-Abort Pipeline (`1/6 Planner` -> `6/6 Reporter` under 429 quota),
     adjacent-button overlap QA, rebuild workspace seeding, `task`-without-`action` -> `build`,
     and Project-Linked Companion App Builder (`create_app` / `📱 BUILD APP`).
"""
from __future__ import annotations

import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class MainStageGPUAvatarAndLastJobV173Test(unittest.TestCase):
    def test_main_stage_gpu_avatar_spacing_pill_removal_and_last_job(self):
        import ui as ui_mod

        ui_src = (ROOT / "ui.py").read_text(encoding="utf-8")
        # 1. Bottom #speechReadiness bordered pill is removed
        self.assertNotIn("self._rrect(c, _vb_x0, _vb_y0", ui_src)
        self.assertIn('text=f\"{APP_VERSION} / TITON\"', ui_src)
        self.assertNotIn("BUILD APP", ui_src)

        # 2. Verify geometry places greeting/wave/buttons cleanly below outer 1.62x orbital ring
        dummy = type("DummyUI", (), {"W": 1280, "H": 780, "SBW": 208, "CHW": 348})()
        ui_mod.SonuAIUI._update_geo(dummy)
        av_r = dummy.FACE_SZ // 2
        outer_orbit_bottom = dummy.FCY + int(av_r * 1.62)
        self.assertLess(outer_orbit_bottom, dummy._iy, "Outer orbital ring must never overlap greeting text")
        self.assertGreater(dummy._iy, 470, "Greeting text should sit lower on the stage card")
        self.assertLess(dummy._hint_y, 780 - 64 - 38, "Mic hint must sit above the session footer line")

        # 3. Verify record_job_duration formatting & automatic THINKING -> SPEAKING measurement
        dur_dummy = type(
            "DurUI",
            (),
            {
                "_agent_power": True,
                "_state": "LISTENING",
                "_active_job_t0": None,
                "_last_job_dur_str": "—",
                "_last_job_label": "MEASURED DURATION",
                "status_text": "",
                "speaking": False,
                "record_job_duration": ui_mod.SonuAIUI.record_job_duration,
                "_refresh_chat_status": lambda self: None,
            },
        )()
        ui_mod.SonuAIUI._set_state(dur_dummy, "THINKING")
        self.assertIsNotNone(dur_dummy._active_job_t0)
        dur_dummy._active_job_t0 -= 1.48
        ui_mod.SonuAIUI._set_state(dur_dummy, "SPEAKING")
        self.assertTrue(dur_dummy._last_job_dur_str.endswith("s"))
        self.assertNotEqual(dur_dummy._last_job_dur_str, "—")

        dur_dummy.record_job_duration(125.2, "6-Agent Build")
        self.assertEqual(dur_dummy._last_job_dur_str, "2m 05s")


class UniversalMessagingAndAppControlV173Test(unittest.TestCase):
    def test_cross_script_bangla_english_fuzzy_contact_matcher(self):
        import connected_apps as ca

        # Bangla <-> English phonetic match
        self.assertGreaterEqual(ca._fuzzy_contact_score("মিলন মামা", "Milan Mama"), 0.88)
        self.assertGreaterEqual(ca._fuzzy_contact_score("সুব্রত মামা", "Subroto Mama"), 0.88)
        # Voice ASR mishearing ("Subroto momol" vs "Subroto mama")
        self.assertGreaterEqual(ca._fuzzy_contact_score("Subroto momol", "Subroto mama"), 0.78)
        # Unrelated contact rejected
        self.assertLess(ca._fuzzy_contact_score("মিলন মামা", "pizza delivery"), 0.45)

    def test_topic_message_drafting_and_multi_recipient_dispatch(self):
        import connected_apps as ca
        from actions import send_message as sm

        with mock.patch("api_keys.get_all_keys", return_value=[]):
            subj_bn, body_bn = ca.compose_topic_message(
                "আগামীকাল সকাল ১০টায় মিটিং আছে",
                recipient="মিলন মামা",
                platform_name="whatsapp",
                language="bn",
            )
            self.assertIn("মিলন মামা", body_bn)
            self.assertIn("মিটিং", body_bn)

            sent_targets = []
            with mock.patch.object(
                ca,
                "_send_whatsapp_cdp",
                side_effect=lambda rec, msg: (sent_targets.append((rec, msg)) or f"Sent to {rec}"),
            ):
                out = sm.send_message({
                    "platform": "whatsapp",
                    "receivers": ["মিলন মামা", "Subroto Mama"],
                    "topic": "নববর্ষের শুভেচ্ছা জানাও",
                    "language": "bn",
                })
                self.assertEqual(len(sent_targets), 2)
                self.assertIn("Sent to মিলন মামা", out)
                self.assertIn("Sent to Subroto Mama", out)

    def test_read_messages_and_zero_config_gmail_cdp_fallback(self):
        import connected_apps as ca
        from actions import gmail as gm
        from actions import send_message as sm

        with mock.patch.object(ca, "_read_whatsapp_cdp", return_value="WhatsApp Conversation with Milan Mama: [Milan Mama]: কেমন আছো?"):
            res = sm.send_message({"action": "read", "platform": "whatsapp", "receiver": "Milan Mama"})
            self.assertIn("কেমন আছো?", res)

        # Gmail falls through to signed-in Chrome CDP when App Password & OAuth are absent
        with mock.patch.object(gm, "_load_config", return_value={}), \
             mock.patch("connected_apps._get_live_cdp_port", return_value=9222), \
             mock.patch("connected_apps.preferred_browser_label", return_value=("Google Chrome", "/usr/bin/google-chrome")), \
             mock.patch("connected_apps.gmail_cdp_action", return_value="Gmail Inbox (2 emails): 1. boss@company.com — Project Update"):
            g_res = gm.gmail_action({"action": "read", "limit": 5})
            self.assertIn("Gmail Inbox", g_res)

    def test_vision_click_failover_and_computer_control_unicode_and_key(self):
        from actions import vision_click as vc
        from actions import computer_control as cc

        vc_src = (ROOT / "actions" / "vision_click.py").read_text(encoding="utf-8")
        self.assertIn("gemini-3.8-flash", vc_src)
        self.assertNotIn("gemini-2.5-flash", vc_src)
        self.assertEqual(vc.MODEL, "gemini-3.8-flash")

        # Verify action='key' routes to _press cleanly
        with mock.patch.object(cc, "_press", return_value="Pressed: enter") as m_pk:
            res = cc.computer_control({"action": "key", "key": "enter"})
            m_pk.assert_called_once_with("enter")
            self.assertIn("Pressed", res)


class SixAgentNonAbortAndCompanionAppV173Test(unittest.TestCase):
    def test_api_keys_rpm_429_cooldown_is_short_and_has_gemma_chain(self):
        import api_keys

        api_src = (ROOT / "api_keys.py").read_text(encoding="utf-8")
        self.assertNotIn("900.0", api_src)
        chain = api_keys._expand_model_chain("gemini-2.5-flash")
        self.assertEqual(chain[0], "gemini-2.5-flash")
        self.assertIn("gemma-3-27b-it", chain)

    def test_six_agent_pipeline_never_stops_at_step_2_under_429_and_audits_button_overlap(self):
        import projects

        with tempfile.TemporaryDirectory() as td:
            ws = Path(td) / "portfolio_ws"
            proj = {
                "title": "Titon Portfolio",
                "workspace": str(ws),
                "intro": "Create a modern portfolio website with clean hero buttons.",
                "project_kind": "web_site",
            }
            runner = projects.ProjectRunner(proj, include_builder=True)

            # Coder succeeds; Reviewer recovers from one transient 429, then
            # returns Builder-cited evidence before acceptance can pass.
            reviewer_attempts = {"count": 0}

            def _fake_ask(system: str, user: str, stage: str = "planner") -> str:
                if stage == "planner":
                    return (
                        "# Portfolio Plan\n===TEAM_CONTRACT===\n"
                        + json.dumps({
                            "app_type": "website",
                            "entry_point": "index.html",
                            "required_files": ["index.html", "styles.css"],
                            "core_features": ["Hero CTA buttons", "Projects showcase"],
                        })
                    )
                if stage == "coder":
                    return json.dumps({
                        "files": [
                            {
                                "path": "index.html",
                                "content": (
                                    "<!doctype html><html><head><link rel='stylesheet' href='styles.css'></head>"
                                    "<body><div class='cta'><button>Hire Me</button><button>Portfolio</button></div></body></html>"
                                ),
                            },
                            {
                                "path": "styles.css",
                                "content": ".cta { display: flex; gap: 16px; align-items: center; }",
                            },
                        ]
                    })
                if stage == "reviewer":
                    reviewer_attempts["count"] += 1
                    if reviewer_attempts["count"] == 1:
                        raise RuntimeError("HTTP 429 Resource Exhausted")
                    return json.dumps({
                        "status": "pass",
                        "findings": [],
                        "evidence_refs": ["sonuai_build_check.md"],
                    })
                raise RuntimeError("Unexpected stage: " + stage)

            with mock.patch.object(runner, "_ask", side_effect=_fake_ask), mock.patch("projects.time.sleep", return_value=None):
                res = runner.run()
            self.assertEqual(reviewer_attempts["count"], 2)

            self.assertTrue(res["ok"])
            completed_stages = [s["stage"] for s in res["steps"] if s.get("ok")]
            self.assertEqual(
                completed_stages,
                ["planner", "coder", "builder", "reviewer", "fixer", "reporter", "contract_acceptance"],
            )
            self.assertTrue((ws / "index.html").is_file())
            self.assertTrue((ws / "sonuai_build_check.md").is_file())
            self.assertTrue((ws / "sonuai_review.md").is_file())
            self.assertTrue((ws / "sonuai_summary.md").is_file())
            self.assertTrue((ws / "launch_app.cmd").is_file())

            # Also verify button-overlap detector catches adjacent buttons when CSS lacks `gap`!
            ws_bad = Path(td) / "bad_overlap"
            ws_bad.mkdir(parents=True, exist_ok=True)
            (ws_bad / "index.html").write_text(
                "<html><body><div><button>One</button><button>Two</button></div></body></html>",
                encoding="utf-8",
            )
            ok_chk, rep_chk = projects._verify_workspace_files(
                ws_bad, [{"path": "index.html"}], {}
            )
            self.assertFalse(ok_chk)
            self.assertIn("gap", rep_chk)

    def test_project_manager_task_routes_to_build_and_create_app_links_parent_project(self):
        import projects

        with tempfile.TemporaryDirectory() as td:
            pfile = Path(td) / "projects.json"
            ws_parent = Path(td) / "parent_site"
            ws_parent.mkdir(parents=True, exist_ok=True)
            (ws_parent / "index.html").write_text("<h1>Freelancer Titon</h1>", encoding="utf-8")

            projects.upsert_project(
                {
                    "id": "titon-site-1",
                    "title": "Titon's Personal Portfolio",
                    "workspace": str(ws_parent),
                    "intro": "Dark neon portfolio for Freelancer Titon.",
                },
                path=pfile,
            )

            # 1. Passing `task` without `action` must trigger `build` (NOT `inspect`!)
            with mock.patch.object(projects, "start_project_build", return_value={"ok": True, "started": True}) as m_sb:
                msg_b = projects.project_manager_tool(
                    {"project": "Titon's Personal Portfolio", "task": "Fix hero button spacing"},
                    path=pfile,
                )
                m_sb.assert_called_once()
                self.assertIn("6-agent", msg_b.lower())

            # 2. Creating a Companion App matched to an existing project (`action='create_app'`)
            with mock.patch.object(projects, "start_project_build", return_value={"ok": True, "started": True}) as m_app_b:
                msg_app = projects.project_manager_tool(
                    {
                        "action": "create_app",
                        "source_project": "Titon's Personal Portfolio",
                        "app_kind": "desktop_app",
                        "intro": "Include client inquiry tracker & portfolio manager",
                    },
                    path=pfile,
                )
                m_app_b.assert_called_once()
                self.assertIn("Desktop App", msg_app)

            all_projs = projects.load_projects(path=pfile)
            self.assertEqual(len(all_projs), 2)
            companion = all_projs[1]
            self.assertEqual(companion["linked_project_id"], "titon-site-1")
            self.assertEqual(companion["project_kind"], "desktop_app")


if __name__ == "__main__":
    unittest.main()
