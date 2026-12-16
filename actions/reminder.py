# actions/reminder.py
# Persistent Dual-Layer Reminder (In-App Voice Supervisor + Standalone Windows Task Scheduler)

from winhidden import run_hidden
import os
from datetime import datetime
from xml.sax.saxutils import escape as xml_escape


def reminder(
    parameters: dict,
    response: str | None = None,
    player=None,
    session_memory=None
) -> str:
    """
    Sets a timed reminder with:
      1. Persistent in-app `TaskSupervisor` registration (speaks out loud + toast while SonuAI is running,
         surviving Gemini Live reconnects and app restarts!).
      2. Standalone Windows Task Scheduler (`powershell.exe` — NEVER `sys.executable` when frozen as `SonuAI.exe`!)
         so the reminder still fires even if SonuAI is completely closed.
    """
    date_str = str((parameters or {}).get("date") or "").strip()
    time_str = str((parameters or {}).get("time") or "").strip()
    message  = str((parameters or {}).get("message") or "Reminder").strip() or "Reminder"

    if not date_str or not time_str:
        return "I need both a date (YYYY-MM-DD) and a time (HH:MM) to set a reminder."

    try:
        target_dt = datetime.strptime(f"{date_str} {time_str}", "%Y-%m-%d %H:%M")
        now_dt = datetime.now()
        delta_s = (target_dt - now_dt).total_seconds()

        if delta_s <= 0:
            return "That time is already in the past."

        # 1. Always register inside persistent TaskSupervisor for live voice + toast delivery!
        sup_id = ""
        try:
            from core.automation.task_supervisor import get_task_supervisor
            tc = get_task_supervisor().register_timed_reminder(seconds=delta_s, message=message)
            sup_id = tc.task_id
        except Exception as _sup_e:
            print(f"[Reminder] ⚠️ Supervisor registration note: {_sup_e}")

        # 2. Register standalone OS fallback via `powershell.exe` (safe even when `sys.frozen` == True!)
        if os.name == "nt":
            task_name    = f"SonuAIReminder_{target_dt.strftime('%Y%m%d_%H%M')}"
            safe_message = message.replace('"', "").replace("'", "").replace("`", "").strip()[:180]
            xml_message  = xml_escape(safe_message)
            ps_args      = (
                "-NoProfile -WindowStyle Hidden -Command "
                f"\"[console]::beep(900,220); [console]::beep(1150,260); "
                f"(New-Object -ComObject WScript.Shell).Popup('{xml_message}', 25, 'Sonu AI Reminder', 64)\""
            )

            xml_content = f'''<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>SonuAI Reminder: {xml_message}</Description>
  </RegistrationInfo>
  <Triggers>
    <TimeTrigger>
      <StartBoundary>{target_dt.strftime("%Y-%m-%dT%H:%M:%S")}</StartBoundary>
      <Enabled>true</Enabled>
    </TimeTrigger>
  </Triggers>
  <Actions>
    <Exec>
      <Command>powershell.exe</Command>
      <Arguments>{xml_escape(ps_args)}</Arguments>
    </Exec>
  </Actions>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
    <WakeToRun>true</WakeToRun>
    <ExecutionTimeLimit>PT2M</ExecutionTimeLimit>
    <Enabled>true</Enabled>
  </Settings>
  <Principals>
    <Principal>
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
</Task>'''

            temp_dir = os.environ.get("TEMP", "C:\\Temp")
            os.makedirs(temp_dir, exist_ok=True)
            xml_path = os.path.join(temp_dir, f"{task_name}.xml")
            with open(xml_path, "w", encoding="utf-16") as f:
                f.write(xml_content)

            result = run_hidden(
                ["schtasks", "/Create", "/TN", task_name, "/XML", xml_path, "/F"],
                capture_output=True, text=True
            )
            try:
                os.remove(xml_path)
            except Exception:
                pass
            if result.returncode != 0 and not sup_id:
                err = result.stderr.strip() or result.stdout.strip()
                print(f"[Reminder] ❌ schtasks failed: {err}")
                return "I couldn't schedule the reminder due to a system error."

        if player:
            player.write_log(f"[reminder] set for {date_str} {time_str}")

        return f"Reminder set for {target_dt.strftime('%B %d at %I:%M %p')} ({message})."

    except ValueError:
        return "I couldn't understand that date or time format. Use YYYY-MM-DD and HH:MM."
    except Exception as e:
        return f"Something went wrong while scheduling the reminder: {str(e)[:80]}"
