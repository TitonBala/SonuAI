from core.storage.paths import get_config_path
import subprocess
from winhidden import run_hidden, popen_hidden
import sys
import re
from pathlib import Path


def get_base_dir():
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent

BASE_DIR        = get_base_dir()
API_CONFIG_PATH = get_config_path('api_keys.json')


def _get_api_key() -> str:
    from api_keys import next_key
    return next_key()


def _get_platform() -> str:
    if sys.platform == "win32":  return "windows"
    if sys.platform == "darwin": return "macos"
    return "linux"

WIN_COMMAND_MAP = [
    (["disk space", "disk usage", "storage", "free space", "c drive space"],
     "wmic logicaldisk get caption,freespace,size /format:list", False),
    (["running processes", "list processes", "show processes", "active processes", "tasklist"],
     "tasklist /fo table", False),
    (["ip address", "my ip", "network info", "ipconfig"],
     "ipconfig /all", False),
    (["ping", "internet connection", "connected to internet"],
     "ping -n 4 google.com", False),
    (["open ports", "listening ports", "netstat"],
     "netstat -an | findstr LISTENING", False),
    (["wifi networks", "available wifi", "wireless networks"],
     "netsh wlan show networks", False),
    (["system info", "computer info", "hardware info", "pc info", "specs"],
     "systeminfo", False),
    (["cpu usage", "processor usage"],
     "wmic cpu get loadpercentage", False),
    (["memory usage", "ram usage"],
     "wmic OS get FreePhysicalMemory,TotalVisibleMemorySize /Value", False),
    (["windows version", "os version"],
     "ver", False),
    (["installed programs", "installed software", "installed apps"],
     "wmic product get name,version /format:table", False),
    (["battery", "battery level", "power status"],
     "powershell (Get-WmiObject -Class Win32_Battery).EstimatedChargeRemaining", False),
    (["current time", "what time", "system time"],
     "time /t", False),
    (["current date", "what date", "system date"],
     "date /t", False),
    (["desktop files", "files on desktop"],
     f'dir "{Path.home() / "Desktop"}"', False),
    (["downloads", "files in downloads"],
     f'dir "{Path.home() / "Downloads"}"', False),
    (["large files", "biggest files", "largest files"],
     'powershell "Get-ChildItem C:\\ -Recurse -ErrorAction SilentlyContinue | Sort-Object Length -Descending | Select-Object -First 10 FullName,Length | Format-Table"', False),
]

def _find_hardcoded(task: str) -> str | None:
    task_lower = task.lower()

    if "notepad" in task_lower or any(ext in task_lower for ext in [".txt", ".log", ".md", ".csv"]):
        file_match = re.search(r'[\"\']?([\S]+\.(?:txt|log|md|csv|json|xml))[\"\']?', task, re.IGNORECASE)
        if file_match:
            filename = file_match.group(1)
            desktop  = Path.home() / "Desktop"
            filepath = Path(filename) if Path(filename).is_absolute() else desktop / filename
            return f'notepad "{filepath}"'
        if "notepad" in task_lower:
            return "notepad"
    pip_match = re.search(r"install\s+([\w\-]+)", task_lower)
    if pip_match:
        package = pip_match.group(1)
        return f"pip install {package}"

    for keywords, command, _ in WIN_COMMAND_MAP:
        if command and any(kw in task_lower for kw in keywords):
            return command

    return None

BLOCKED_PATTERNS = [
    r"\brm\s+-rf\b", r"\brmdir\s+/s\b", r"\bdel\s+/[fqs]",
    r"\bformat\b", r"\bdiskpart\b", r"\bfdisk\b",
    r"\breg\s+(delete|add)\b", r"\bbcdedit\b",
    r"\bnet\s+(localgroup|user)\b",
    r"\bshutdown\b", r"\brestart-computer\b",
    r"\bstop-process\b", r"\bkill\s+-9\b", r"\btaskkill\b",
    r"\beval\b", r"\b__import__\b",
    r"\b-enc(odedcommand)?\b",
    r"\bcertutil(\.exe)?\s+-(urlcache|decode)",
    r"\bbitsadmin(\.exe)?\b",
    r"\bdownloadstring\b",
    r"\bvssadmin(\.exe)?\b",
]
_BLOCKED_RE = re.compile("|".join(BLOCKED_PATTERNS), re.IGNORECASE)


def _is_safe(command: str) -> tuple[bool, str]:
    match = _BLOCKED_RE.search(command)
    if match:
        return False, f"Blocked pattern: '{match.group()}'"
    try:
        from core.security.sandbox import is_command_catastrophic
        cat, cat_reason = is_command_catastrophic(command)
        if cat:
            return False, cat_reason
    except Exception:
        pass
    return True, "OK"

def _ask_gemini(task: str) -> str:
    try:
        import api_keys
        prompt = (
            f"Convert this request to a single Windows CMD command.\n"
            f"Output ONLY the command. No explanation, no markdown, no backticks.\n"
            f"If unsafe or impossible, output: UNSAFE\n\n"
            f"Request: {task}\n\nCommand:"
        )
        response = api_keys.generate_with_retry(
            model="gemini-3.8-flash",
            contents=prompt,
        )
        command  = response.text.strip().strip("`").strip()
        if command.startswith("```"):
            lines   = command.split("\n")
            command = "\n".join(lines[1:-1]).strip()
        return command
    except Exception as e:
        return f"ERROR: {e}"

def _run_silent(command: str, timeout: int = 20) -> str:
    try:
        from core.security.sandbox import run_sandboxed_command
        sb = run_sandboxed_command(command, workspace=Path.home(), timeout_sec=float(timeout))
        if sb.blocked_reason:
            return f"Blocked for safety: {sb.blocked_reason}"
        if sb.timed_out:
            return f"Command timed out after {timeout}s."
        output = (sb.stdout or "").strip()
        error  = (sb.stderr or "").strip()
        if output:  return output[:2000]
        if error:   return f"[stderr]: {error[:500]}"
        return "Command executed with no output."
    except Exception as e:
        return f"Execution error: {e}"


def _run_visible(command: str) -> None:
    try:
        from core.security.sandbox import build_sanitized_env
        clean_env = build_sanitized_env(Path.home())
        platform = _get_platform()
        if platform == "windows":
            subprocess.Popen(
                ["cmd.exe", "/k", command],
                env=clean_env,
                cwd=str(Path.home()),
                creationflags=subprocess.CREATE_NEW_CONSOLE,
            )
        elif platform == "macos":
            escaped = command.replace("\\", "\\\\").replace('"', '\\"')
            subprocess.Popen(
                ["osascript", "-e", f'tell application "Terminal" to do script "{escaped}"'],
                env=clean_env,
            )
        else:
            for term in ["gnome-terminal", "xterm", "konsole"]:
                try:
                    subprocess.Popen(
                        [term, "--", "bash", "-c", f"{command}; exec bash"],
                        env=clean_env,
                    )
                    break
                except FileNotFoundError:
                    continue
    except Exception as e:
        print(f"[CMD] ⚠️ Terminal open failed: {e}")


def cmd_control(
    parameters: dict,
    response=None,
    player=None,
    session_memory=None
) -> str:
    task    = (parameters or {}).get("task", "").strip()
    command = (parameters or {}).get("command", "").strip()
    visible = (parameters or {}).get("visible", True)

    if not task and not command:
        return "Please describe what you want to do, sir."

    hardcoded = False
    if not command:
        command = _find_hardcoded(task)
        if command:
            hardcoded = True
            print(f"[CMD] ⚡ Hardcoded: {command[:80]}")
        else:
            # Safety-first default: do not generate arbitrary shell commands from the model.
            # Users can still run commands by explicitly supplying `command`,
            # or by using one of the hardcoded safe intents above.
            return (
                "For safety, I won't generate terminal commands automatically. "
                "Either rephrase the request into a supported system-info task "
                "(disk space, processes, ipconfig, etc.), or provide an explicit `command`."
            )

    safe, reason = _is_safe(command)
    if not safe:
        return f"Blocked for safety: {reason}"

    # Model-supplied explicit commands must not contain shell chaining / redirect
    # metacharacters or embedded newlines (cmd /c and cmd /k both interpret them).
    if not hardcoded:
        if re.search(r'[&|<>^()%;!\r\n]', command):
            return "Blocked for safety: command contains shell metacharacters."

    if player:
        player.write_log(f"[CMD] {command[:60]}")

    if any(x in command.lower() for x in ["notepad", "explorer", "start "]):
        # Parse into explicit args to avoid shell=True injection. `start` is a
        # cmd builtin so it still needs cmd /c, but we pass it as a list and
        # reject shell metacharacters in the command string.
        if re.search(r'[&|<>^()%;!\r\n]', command):
            return "Blocked for safety: command contains shell metacharacters."
        try:
            from core.security.sandbox import build_sanitized_env
            popen_hidden(["cmd", "/c", command],
                         env=build_sanitized_env(Path.home()),
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return f"Opened: {command}"
        except Exception as e:
            return f"Could not open: {e}"

    if visible:
        _run_visible(command)
        return f"Terminal opened with command: {command[:80]}"
    else:
        return _run_silent(command)