# actions/task_manager.py
# SonuAI — Unified Agent Task & Persistent Task Supervisor Control (v2.5.1)

from agent.task_queue import get_queue
from core.automation.task_supervisor import get_task_supervisor


def task_manager(
    parameters: dict,
    response=None,
    player=None,
    session_memory=None,
) -> str:
    """Query or control background agent tasks AND recurring/scheduled supervised commitments.
    actions: status | list | cancel"""
    params = parameters or {}
    action = str(params.get("action", "list")).lower().strip()
    queue  = get_queue()
    sup    = get_task_supervisor()

    if action in ("status", "check"):
        task_id = str(params.get("task_id", "")).strip()
        if not task_id:
            parts: list[str] = []
            sup_active = sup.get_active_tasks()
            if sup_active:
                parts.append(
                    "Active Supervised Commitments: "
                    + " | ".join(
                        f"{s['task_id']} (active · every {s['interval_str']} · {s['cycles_completed']} cycles · next in {s['next_in_s']}s): {s['goal'][:70]}"
                        for s in sup_active
                    )
                )
            tasks = queue.get_all_statuses()
            if tasks:
                parts.append(
                    "Background One-Shot Tasks: "
                    + " | ".join(f"{t['task_id']} ({t['status']}): {t['goal']}" for t in tasks[-5:])
                )
            elif not sup_active:
                parts.append("Background Agent Tasks: 0 active.")
            try:
                import projects as _pj
                running_projs = [s for s in _pj.get_all_project_statuses() if s.get("is_running")]
                if running_projs:
                    parts.append(
                        "Active Studio Agent Builds: "
                        + " | ".join(f"{s['title']} ({s['how_working']})" for s in running_projs)
                    )
                else:
                    parts.append("Active Studio Agent Builds: idle.")
            except Exception:
                pass
            return " · ".join(parts)

        for s in sup.get_all_summaries(limit=20):
            if s["task_id"].lower() == task_id.lower():
                nxt = f", next run in {s['next_in_s']}s" if s.get("next_in_s") is not None else ""
                return (
                    f"Supervised task {s['task_id']} is {s['status']} "
                    f"({s['cycles']} verified cycles{nxt}). Last check: {s['last_verified']}"
                )

        info = queue.get_status(task_id)
        if not info:
            return f"No task found with ID {task_id}."
        status = info["status"]
        if status == "completed" and info.get("result"):
            return f"Task {task_id} completed. Result: {info['result']}"
        if status == "failed":
            return f"Task {task_id} failed. {info.get('error', '')}"
        if status == "cancelled":
            return f"Task {task_id} was cancelled."
        return f"Task {task_id} is {status}. Goal: {info['goal']}"

    if action in ("cancel", "stop", "abort"):
        task_id = str(params.get("task_id", "")).strip()
        selector = task_id or "latest"
        cancelled_sup = sup.cancel(selector)
        cancelled_q = False
        if task_id and task_id.lower() not in ("all", "*", "latest", "last", "scroll", "refresh"):
            cancelled_q = queue.cancel(task_id)
        elif selector in ("all", "*"):
            for t in queue.get_all_statuses():
                if t["status"] in ("pending", "running"):
                    if queue.cancel(t["task_id"]):
                        cancelled_q = True

        if cancelled_sup or cancelled_q:
            ids_str = ", ".join(c.task_id for c in cancelled_sup)
            if ids_str and cancelled_q:
                return f"Cancelled supervised task(s) [{ids_str}] and background queue task."
            if ids_str:
                return f"Stopped active supervised task(s): {ids_str}."
            return f"Task {task_id} cancelled."
        if task_id:
            for s in sup.get_all_summaries(limit=30):
                if s["task_id"].lower() == task_id.lower() and s["status"] != "active":
                    return f"Supervised task '{task_id}' is already stopped ({s['status']})."
        return (
            f"Could not cancel '{task_id or 'latest'}' — no matching active task is currently running."
        )

    if action in ("list", "all", "tasks"):
        lines = []
        for s in sup.get_all_summaries(limit=6):
            nxt = f" · next in {s['next_in_s']}s" if s.get("next_in_s") is not None else ""
            lines.append(
                f"{s['task_id']} [supervised:{s['status']} · {s['cycles']} cycles{nxt}] — {s['goal']}"
            )
        for t in queue.get_all_statuses()[-6:]:
            lines.append(f"{t['task_id']} [{t['status']}] — {t['goal']}")
        if not lines:
            return "No active or recent background tasks."
        return "Tasks: " + " | ".join(lines)

    return f"Unknown task action: {action}. Use status | list | cancel."
