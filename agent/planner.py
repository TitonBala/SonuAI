from core.storage.paths import get_config_path
import json
import re
import sys
from pathlib import Path


def get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


BASE_DIR        = get_base_dir()
API_CONFIG_PATH = get_config_path('api_keys.json')


PLANNER_PROMPT = """You are the planning module of SonuAI, a personal AI assistant.
Your job: break any user goal into a sequence of steps using ONLY the tools listed below.

ABSOLUTE RULES:
- NEVER use generated_code or write Python scripts. It does not exist.
- EXCLUSIVE 6-AGENT PROJECT RULE: For ANY software project, website, portfolio, dashboard, desktop app, mobile/PWA app, API, or game, you MUST use `project_manager` with `action: "create_and_build"` (single step!). NEVER use `file_controller` or `code_helper` to create projects!
- NEVER reference previous step results in parameters. Every step is independent.
- Use web_search for ANY information retrieval, research, or current data.
- Use file_controller to save ordinary notes/files (NOT software projects) to disk.
- Use open_app or file_controller to open apps/folders/files. NEVER use cmd_control or PowerShell scripts in background plans (cmd_control is blocked for safety in background mode!).
- Max 5 steps. Use the minimum steps needed.

AVAILABLE TOOLS AND THEIR PARAMETERS:

open_app
  app_name: string (required)

web_search
  query: string (required) — write a clear, focused search query
  mode: "search" or "compare" (optional, default: search)
  items: list of strings (optional, for compare mode)
  aspect: string (optional, for compare mode)

game_updater
  action: "update" | "install" | "list" | "download_status" | "schedule" (required)
  platform: "steam" | "epic" | "both" (optional, default: both)
  game_name: string (optional)
  app_id: string (optional)
  shutdown_when_done: boolean (optional)

browser_control
  action: "go_to" | "search" | "click" | "type" | "scroll" | "get_text" | "press" | "close" (required)
  url: string (for go_to)
  query: string (for search)
  text: string (for click/type)
  direction: "up" | "down" (for scroll)

file_controller
  action: "write" | "create_file" | "read" | "list" | "delete" | "move" | "copy" | "find" | "disk_usage" | "zip" | "unzip" (required)
  path: string — use "desktop" for Desktop folder
  name: string — filename
  content: string — file content (for write/create_file)
  destination: string — target for move/copy/zip/unzip

notify
  message: string (required) — notification text
  title: string (optional)

daily_briefing
  city: string (optional) — weather defaults to saved memory

wake_word
  action: "start" | "stop" | "status" (required) — hands-free 'Hey SonuAI' listener

cmd_control
  task: string (required) — natural language description of what to do
  visible: boolean (optional)

computer_settings
  action: string (required)
  description: string — natural language description
  value: string (optional)

computer_control
  action: "type" | "click" | "hotkey" | "press" | "scroll" | "screenshot" | "screen_find" | "screen_click" | "list_windows" | "focus_window" (required)
  text: string (for type)
  x, y: int (for click)
  keys: string (for hotkey, e.g. "ctrl+c")
  key: string (for press)
  direction: "up" | "down" (for scroll)
  description: string (for screen_find/screen_click)
  title: string (for focus_window)

system_status
  focus: "overview" | "battery" | "cpu" | "memory" | "disk" | "network" | "processes" | "uptime" (optional, default: overview)

task_manager
  action: "status" | "list" | "cancel" (required)
  task_id: string (for status/cancel)

clipboard
  action: "get" | "set" | "paste" | "clear" | "history" | "copy_last" (required)
  text: string (for set)

recall_memory
  query: string (required)
  category: "identity" | "preferences" | "projects" | "relationships" | "wishes" | "notes" (optional)

vision_gesture
  action: "start" | "stop" | "face_count" | "qr" | "snapshot" | "status" (required)
  mode: "gesture" | "air_mouse" | "volume" | "motion" | "posture" | "focus" (for start)

screen_process
  text: string (required) — what to analyze or ask about the screen
  angle: "screen" | "camera" (optional)

send_message
  receiver: string (required)
  message_text: string (required)
  platform: string (required)

reminder
  date: string YYYY-MM-DD (required)
  time: string HH:MM (required)
  message: string (required)

desktop_control
  action: "wallpaper" | "organize" | "clean" | "list" | "task" (required)
  path: string (optional)
  task: string (optional)

youtube_video
  action: "play" | "summarize" | "trending" (required)
  query: string (for play)

weather_report
  city: string (required)

flight_finder
  origin: string (required)
  destination: string (required)
  date: string (required)

code_helper
  action: "write" | "edit" | "run" | "explain" (required)
  description: string (required)
  language: string (optional)
  output_path: string (optional)
  file_path: string (optional)

dev_agent
  description: string (required)
  language: string (optional)

project_manager
  action: "create_and_build" | "build" | "run_app" | "stop" | "inspect" | "list" | "create" | "select" | "delete" | "rename" | "set_intro" | "add_reference" | "status" (required)
  title: string (project name)
  name: string (project name or id)
  new_name: string (for rename)
  workspace: string (folder path — optional; NEVER pass a URL here!)
  intro: string (complete project/app specification, requirements, or reference URL)
  task: string (build/edit instruction for the 6-agent team)
  mode: "production" | "fast" (optional, default: production)
  reference_path: string (path to PDF/file or live URL to attach)

voice_identity
  action: "enroll" | "identify" | "verify" | "list" | "delete" | "status" (required)
  name: string (speaker name for enroll/verify/delete)

connected_app
  action: "open" | "send" | "status" (required)
  app: "whatsapp" | "messenger" | "facebook" | "instagram" | "gmail" | "youtube" | "drive" | "calendar" | "maps" (required)
  to: string (contact name or phone number for send)
  message: string (message text for send)
  query: string (optional search query)
EXAMPLES:

Goal: "research mechanical engineering and save it to a notepad file"
Steps:

web_search | query: "mechanical engineering overview definition history"
web_search | query: "mechanical engineering applications and future trends"
file_controller | action: write, path: desktop, name: mechanical_engineering.txt, content: "MECHANICAL ENGINEERING RESEARCH\n\nThis file will be filled with web research results."
cmd_control | task: "open mechanical_engineering.txt on desktop with notepad"

Goal: "What is the price of Bitcoin"
Steps:

web_search | query: "Bitcoin price today USD"

Goal: "List the files on the desktop and find the largest 5 files"
Steps:

file_controller | action: list, path: desktop
file_controller | action: largest, path: desktop, count: 5

Goal: "Install PUBG from Steam"
Steps:

game_updater | action: install, platform: steam, game_name: "PUBG"

Goal: "Update all my Steam games"
Steps:

game_updater | action: update, platform: steam

Goal: "Send John a message on WhatsApp saying there is a meeting tomorrow"
Steps:

send_message | receiver: John, message_text: "There is a meeting tomorrow", platform: WhatsApp

Goal: "Open the clock and set a reminder for 30 minutes later"
Steps:

reminder | date: [today], time: [now+30min], message: "Reminder"

OUTPUT — return ONLY valid JSON, no markdown, no explanation, no code blocks:
{
  "goal": "...",
  "steps": [
    {
      "step": 1,
      "tool": "tool_name",
      "description": "what this step does",
      "parameters": {},
      "critical": true
    }
  ]
}
"""


def _get_api_key() -> str:
    from api_keys import next_key
    return next_key()


def _escape_raw_backslashes_in_json_strings(src: str) -> str:
    """Walk JSON string literals character-by-character so raw Windows paths
    anywhere inside a string (e.g. `"Read 'C:\\Users\\Titon\\Desktop\\Plan.txt'"`)
    never crash `json.loads` with `Invalid \\escape` or corrupt `\\t`/`\\n`."""
    # First normalize obvious drive-letter segments like C:\foo\bar anywhere in text
    def _norm_drive_seg(m: re.Match) -> str:
        seg = m.group(0)
        return re.sub(r"(?<!\\)\\(?!\\)", r"\\\\", seg)

    s = re.sub(r"[A-Za-z]:\\[^\"'\r\n]*", _norm_drive_seg, src)

    out: list[str] = []
    in_str = False
    i = 0
    n = len(s)
    valid_esc = {'"', "\\", "/", "b", "f", "n", "r", "t"}
    while i < n:
        ch = s[i]
        if not in_str:
            if ch == '"':
                in_str = True
            out.append(ch)
            i += 1
            continue
        if ch == '"':
            in_str = False
            out.append(ch)
            i += 1
            continue
        if ch == "\\":
            if i + 1 < n:
                nxt = s[i + 1]
                if nxt in valid_esc:
                    out.append("\\")
                    out.append(nxt)
                    i += 2
                    continue
                if nxt == "u" and i + 5 < n and all(c in "0123456789abcdefABCDEF" for c in s[i + 2 : i + 6]):
                    out.append(s[i : i + 6])
                    i += 6
                    continue
            out.append("\\\\")
            i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _parse_plan_json(raw_text: str) -> dict:
    """Parse planner JSON safely even when LLMs emit raw Windows backslashes
    like `'C:\\Users\\Titon Bala\\Desktop\\note.txt'` (`Invalid \\escape` fix)."""
    txt = re.sub(r"```(?:json)?", "", raw_text or "").strip().rstrip("`").strip()
    s = txt.find("{")
    e = txt.rfind("}")
    if s != -1 and e != -1 and e > s:
        txt = txt[s : e + 1]

    try:
        return json.loads(txt)
    except json.JSONDecodeError:
        repaired = _escape_raw_backslashes_in_json_strings(txt)
        return json.loads(repaired)


def _extract_local_path_from_goal(goal: str) -> str:
    """Extract a Windows/POSIX or desktop-relative file path from `goal` if present."""
    g = (goal or "").strip()
    m_win = re.search(r"([A-Za-z]:[\\/][^'\"\r\n]+?\.[A-Za-z0-9]{2,5})", g)
    if m_win:
        return m_win.group(1).strip()
    m_rel = re.search(r"\b((?:desktop|documents|downloads)[\\/][^'\"\r\n]+?\.[A-Za-z0-9]{2,5})", g, re.I)
    if m_rel:
        return m_rel.group(1).strip()
    return ""


def create_plan(goal: str, context: str = "") -> dict:
    from providers import brain_generate

    user_input = f"Goal: {goal}"
    if context:
        user_input += f"\n\nContext: {context}"

    try:
        response = brain_generate(
            "plan", "gemini-2.5-flash", user_input,
            system_instruction=PLANNER_PROMPT)
        plan = _parse_plan_json(response.text)

        if "steps" not in plan or not isinstance(plan["steps"], list):
            raise ValueError("Invalid plan structure")

        for step in plan["steps"]:
            if step.get("tool") in ("generated_code",):
                print(f"[Planner] ⚠️ generated_code detected in step {step.get('step')} — replacing safely")
                desc = step.get("description", goal)
                loc_p = _extract_local_path_from_goal(desc) or _extract_local_path_from_goal(goal)
                if loc_p:
                    step["tool"] = "file_controller"
                    step["parameters"] = {"action": "read", "path": loc_p}
                else:
                    step["tool"] = "web_search"
                    step["parameters"] = {"query": desc[:200]}

        print(f"[Planner] ✅ Plan: {len(plan['steps'])} steps")
        for s in plan["steps"]:
            print(f"  Step {s['step']}: [{s['tool']}] {s['description']}")

        return plan

    except json.JSONDecodeError as e:
        print(f"[Planner] ⚠️ JSON parse failed: {e}")
        return _fallback_plan(goal)
    except Exception as e:
        print(f"[Planner] ⚠️ Planning failed: {e}")
        return _fallback_plan(goal)


def _fallback_plan(goal: str) -> dict:
    print("[Planner] 🔄 Fallback plan")
    # PRIVACY & LOGIC FIX (BUG-07): NEVER send local file paths (`C:\Users\...`, `.docx`, etc.) to internet `web_search`!
    loc_path = _extract_local_path_from_goal(goal)
    if loc_path or re.search(r"([A-Za-z]:[\\/]|/home/|\bdesktop[\\/])", goal or "", re.I):
        target_p = loc_path or "desktop"
        return {
            "goal": goal,
            "steps": [
                {
                    "step": 1,
                    "tool": "file_controller",
                    "description": f"Inspect local path safely: {target_p}",
                    "parameters": {"action": "read", "path": target_p},
                    "critical": True,
                }
            ],
        }
    return {
        "goal": goal,
        "steps": [
            {
                "step": 1,
                "tool": "web_search",
                "description": f"Search for: {goal}",
                "parameters": {"query": goal[:220]},
                "critical": True
            }
        ]
    }


def replan(goal: str, completed_steps: list, failed_step: dict, error: str) -> dict:
    from providers import brain_generate

    completed_summary = "\n".join(
        f"  - Step {s['step']} ({s['tool']}): DONE" for s in completed_steps
    )

    prompt = f"""Goal: {goal}

Already completed:
{completed_summary if completed_summary else '  (none)'}

Failed step: [{failed_step.get('tool')}] {failed_step.get('description')}
Error: {error}

CRITICAL REPLAN RULE: NEVER use `cmd_control` or `generated_code` (they are blocked in background mode). Choose safe direct tools (`browser_control`, `computer_control`, `open_app`, `file_controller`, `web_search`, `screen_process`).
Create a REVISED plan for the remaining work only. Do not repeat completed steps."""

    try:
        response = brain_generate(
            "plan", "gemini-2.5-flash", prompt,
            system_instruction=PLANNER_PROMPT)
        plan     = _parse_plan_json(response.text)

        if "steps" not in plan or not isinstance(plan["steps"], list):
            raise ValueError("Invalid revised plan structure")

        for step in plan["steps"]:
            if step.get("tool") == "generated_code":
                step["tool"] = "web_search"
                step["parameters"] = {"query": step.get("description", goal)[:200]}

        print(f"[Planner] 🔄 Revised plan: {len(plan['steps'])} steps")
        return plan
    except Exception as e:
        print(f"[Planner] ⚠️ Replan failed: {e}")
        return _fallback_plan(goal)