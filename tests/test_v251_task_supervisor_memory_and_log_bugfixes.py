"""Comprehensive v2.5.1 regression tests verifying every bug & root cause found in
`sonuai-2026-12-12_18-58-57.log` and the full codebase memory/task audit:

1. Persistent Recurring Task Supervisor (`every 30 to 40 seconds scroll down`, Bangla/Hindi/English):
   - Executes across multiple timed cycles without forgetting during voice silence
   - Supersedes prior conflicting loops (e.g. `"scroll + refresh"` -> `"scroll ONLY, do NOT refresh"`)
   - Persists to `active_tasks.json` and injects `[ACTIVE SUPERVISED TASKS & ONGOING COMMITMENTS]`
     across Gemini Live `GoAway` WebSocket rotations & restarts
2. Ground-Truth Verification & Human-Like Self-Correction:
   - Retries automatically when a split-pane viewport fails to shift on attempt 1
   - Proactively notifies the user and stops cleanly when true bottom-of-page is hit twice in a row
3. Zero Fake-Success Lie in `AgentExecutor` (`Blocked for safety` triggers `replan`, never marked `done`)
4. Smart `safety.py` classification for safe recurring scroll/watch goals + unmasked keyboard `key` in `sanitize`
5. `vision_gesture(action='start_camera' | 'stop_camera')`, `computer_control` Win32 `WHEEL_DELTA`,
   frozen-safe `reminder.py` (`powershell.exe`), and instant natural-language stop (`"স্ক্রল বন্ধ করো"`).
"""
from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent


def test_v251_trilingual_recurring_parser_and_conflict_supersede(tmp_path):
    from core.automation.task_supervisor import TaskSupervisor, parse_recurring_spec

    # 1. Exact log prompt #1 (with refresh)
    sp1 = parse_recurring_spec(
        "Titon wants me to periodically scroll down and refresh the active browser tab. "
        "Specifically, roughly every 30 to 40 seconds, execute a scroll down action, followed by a page refresh."
    )
    assert sp1 is not None
    assert sp1["domain"] == "scroll"
    assert sp1["min_interval_s"] == 30.0 and sp1["max_interval_s"] == 40.0
    assert sp1["forbid_refresh"] is False
    assert len(sp1["extra_steps"]) == 1

    # 2. Exact log prompt #2 ("Do NOT refresh")
    sp2 = parse_recurring_spec(
        "Every 30 to 40 seconds, I should execute a scroll down action. "
        "Continue this loop until instructed otherwise. Do not refresh the page."
    )
    assert sp2 is not None
    assert sp2["domain"] == "scroll"
    assert sp2["min_interval_s"] == 30.0 and sp2["max_interval_s"] == 40.0
    assert sp2["forbid_refresh"] is True
    assert sp2["extra_steps"] == []

    # 3. Bangla & Hindi recurring expressions
    sp_bn = parse_recurring_spec("৩০ থেকে ৪০ সেকেন্ড পরপর ব্রাউজারে নিচে স্ক্রোল করতে থাকো, রিফ্রেশ করো না")
    assert sp_bn is not None and sp_bn["domain"] == "scroll"
    assert sp_bn["min_interval_s"] == 30.0 and sp_bn["max_interval_s"] == 40.0
    assert sp_bn["forbid_refresh"] is True

    sp_hi = parse_recurring_spec("हर 30 से 40 सेकंड में पेज नीचे स्क्रॉल करते रहो, रिफ्रेश मत करना")
    assert sp_hi is not None and sp_hi["domain"] == "scroll"
    assert sp_hi["min_interval_s"] == 30.0 and sp_hi["max_interval_s"] == 40.0

    # 4. Ordinary one-shot or studio project prompts MUST return None
    assert parse_recurring_spec("Open WhatsApp and check unread messages") is None
    assert parse_recurring_spec("Create a modern React portfolio website") is None

    # 5. Conflict replacement: registering sp2 supersedes sp1 on the same 'scroll' domain!
    store = tmp_path / "active_tasks.json"
    invalidations = []
    sup = TaskSupervisor(storage_path=store)
    sup.configure_callbacks(on_state_change_cb=lambda: invalidations.append(1))
    try:
        t1 = sup.register_recurring_from_goal("Every 30 to 40 seconds scroll and refresh", spec=sp1, run_first_cycle_now=False)
        t2 = sup.register_recurring_from_goal("Every 30 to 40 seconds scroll down, do NOT refresh", spec=sp2, run_first_cycle_now=False)
        active = sup.get_active_tasks()
        assert len(active) == 1
        assert active[0]["task_id"] == t2.task_id
        assert t1.status == "cancelled"
        assert len(invalidations) >= 2

        # Persistence across GoAway / process reload
        sup_reloaded = TaskSupervisor(storage_path=store)
        active_reloaded = sup_reloaded.get_active_tasks()
        assert len(active_reloaded) == 1
        assert active_reloaded[0]["task_id"] == t2.task_id
        prompt_blk = sup_reloaded.format_active_commitments_for_prompt()
        assert "[ACTIVE SUPERVISED TASKS & ONGOING COMMITMENTS" in prompt_blk
        assert t2.task_id in prompt_blk
        assert "30-40s" in prompt_blk
    finally:
        sup.stop()


def test_v251_supervisor_multi_cycle_verification_self_correction_and_page_end(tmp_path):
    from core.automation.task_supervisor import TaskSupervisor

    spoken: list[str] = []
    sup = TaskSupervisor(storage_path=tmp_path / "sup_cycles.json")
    sup.stop()  # Drive deterministic manual ticks without background sleep races
    sup.configure_callbacks(speak_cb=lambda s: spoken.append(s))

    tc = sup.register_recurring_from_goal(
        "Every 30 to 40 seconds scroll down on the active browser tab. Do NOT refresh.",
        run_first_cycle_now=False,
    )
    sup.stop()
    assert tc is not None

    # Cycle 1: Direct verified scroll succeeds
    with patch.object(
        sup,
        "_execute_single_tool",
        return_value="Screen-Verified: Scrolled down on 'Arena - Google Chrome' (viewport moved cleanly, visual delta=64.2).",
    ):
        sup._execute_and_verify_cycle(tc)
    assert tc.cycles_completed == 1
    assert tc.status == "active"
    assert tc.next_run_at > tc.last_run_at + 29.0

    # Cycle 2: Attempt 1 reports unchanged pixels, Self-Correction Retry recovers & moves viewport!
    with patch.object(
        sup,
        "_execute_single_tool",
        return_value="Screen-Checked: Sent scroll down to 'Arena', but viewport pixels stayed unchanged (page is already at top/bottom scroll limit).",
    ), patch.object(
        sup,
        "_self_correct_and_retry",
        return_value=(True, "Screen-Verified: Scrolled down on 'Arena' (viewport moved cleanly, visual delta=41.5)."),
    ) as mock_retry:
        sup._execute_and_verify_cycle(tc)
    assert mock_retry.call_count == 1
    assert tc.cycles_completed == 2
    assert tc.consecutive_unchanged == 0
    assert tc.status == "active"

    # Cycle 3 & 4: True bottom-of-page reached twice in a row -> stops cleanly & proactively informs user!
    unchanged_msg = "Screen-Checked: Sent scroll down to 'Arena', but viewport pixels stayed unchanged."
    with patch.object(sup, "_execute_single_tool", return_value=unchanged_msg), patch.object(
        sup, "_self_correct_and_retry", return_value=(False, unchanged_msg)
    ):
        sup._execute_and_verify_cycle(tc)
        assert tc.consecutive_unchanged == 1
        assert tc.status == "active"

        sup._execute_and_verify_cycle(tc)
        assert tc.consecutive_unchanged == 2
        assert tc.status == "completed"
        assert any("SUPERVISED SCROLL REACHED PAGE END" in s for s in spoken)


def test_v251_executor_never_lies_about_safety_blocked_steps():
    from agent.executor import AgentExecutor

    plan_1 = {
        "goal": "Read local notes and open folder",
        "steps": [
            {
                "step": 1,
                "tool": "cmd_control",
                "description": "Run PowerShell script",
                "parameters": {"task": "powershell loop"},
                "critical": True,
            }
        ],
    }
    plan_2 = {
        "goal": "Read local notes and open folder",
        "steps": [
            {
                "step": 1,
                "tool": "browser_control",
                "description": "Scroll active browser cleanly",
                "parameters": {"action": "scroll", "direction": "down"},
                "critical": True,
            }
        ],
    }

    with patch("agent.executor.create_plan", return_value=plan_1), patch(
        "agent.executor.replan", return_value=plan_2
    ) as mock_replan, patch(
        "actions.browser_control.browser_control",
        return_value="Screen-Verified: Scrolled down on 'Chrome' (visual delta=52.0).",
    ):
        out = AgentExecutor().execute("Summarize and scroll current article")
    # Must have caught `Blocked for safety` on `cmd_control` and replanned to `browser_control`!
    assert mock_replan.call_count == 1
    assert "Blocked for safety" in mock_replan.call_args[0][3]
    assert out


def test_v251_safety_smart_recurring_risk_key_sanitize_vision_stop_and_reminder(tmp_path):
    import safety
    from actions.task_manager import task_manager
    from actions.vision_gesture import _service, vision_gesture
    from core.automation.task_supervisor import detect_natural_stop_command, get_task_supervisor
    from memory import memory_manager as mm

    # 1. Safe recurring scroll goal -> Risk.MEDIUM; generic/destructive goal -> Risk.HIGH
    assert (
        safety.classify(
            "agent_task",
            {"goal": "Every 30 to 40 seconds scroll down on the active browser tab. Do NOT refresh."},
        )
        == safety.Risk.MEDIUM
    )
    assert safety.classify("agent_task", {"goal": "x"}) == safety.Risk.HIGH
    assert (
        safety.classify("agent_task", {"goal": "Every 30 seconds delete files from Downloads"})
        == safety.Risk.HIGH
    )

    # 2. Keyboard `key` is NOT redacted as `***` on `browser_control`, while `api_add_key` STILL masks `key`!
    assert safety.sanitize("browser_control", {"action": "press", "key": "space"})["key"] == "space"
    assert safety.sanitize("api_add_key", {"key": "AIzaSecret123456789012345"})["key"] == "***"

    # 3. `vision_gesture` accepts `start_camera` and `stop_camera` (fixing `18-58-57.log` 19:08:11 bug!)
    with patch.object(_service, "start", return_value="Vision active (preview)") as m_st, patch.object(
        _service, "stop", return_value="Vision stopped"
    ) as m_sp:
        assert vision_gesture({"action": "start_camera"}) == "Vision active (preview)"
        assert vision_gesture({"action": "stop_camera"}) == "Vision stopped"
        assert m_st.call_count == 1 and m_sp.call_count == 1

    # 4. Natural-language stop detection (Bangla / English / Hindi) + unified `task_manager` cancel
    assert detect_natural_stop_command("এবার স্ক্রল করা বন্ধ করো", True) == "scroll"
    assert detect_natural_stop_command("please stop scrolling now", True) == "scroll"
    assert detect_natural_stop_command("अब स्क्रॉल बंद करो", True) == "scroll"
    assert detect_natural_stop_command("এবার স্ক্রল করা বন্ধ করো", False) is None

    sup = get_task_supervisor()
    tc = sup.register_recurring_from_goal("Every 35 seconds scroll down", run_first_cycle_now=False)
    assert tc is not None and sup.has_active_tasks()
    res_status = task_manager({"action": "status"})
    assert tc.task_id in res_status
    res_cancel = task_manager({"action": "cancel", "task_id": "scroll"})
    assert tc.task_id in res_cancel
    sup.stop()

    # 5. Reminder never uses `sys.executable` (`SonuAI.exe`) to run `.pyw` scripts!
    rem_src = (ROOT / "actions" / "reminder.py").read_text(encoding="utf-8")
    assert "Command>powershell.exe</Command>" in rem_src
    assert "{python_exe}" not in rem_src

    # 6. Rolling session context preserves >1000 chars without truncating at 400 chars
    long_ctx = "User asked to monitor browser tabs and scroll. " * 26  # ~1222 chars
    assert mm._truncate_value(long_ctx, "latest_session_context") == long_ctx
