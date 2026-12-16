"""core/notifications — Persistent Social & App Notification Memory (WhatsApp, Messenger, Calls, etc.)."""
from .social_memory_daemon import (
    SocialNotificationDaemon,
    get_social_daemon,
    ingest_external_notification,
    query_social_notifications,
    pop_due_proactive_social_briefing,
    format_social_memory_for_prompt,
)

__all__ = [
    "SocialNotificationDaemon",
    "get_social_daemon",
    "ingest_external_notification",
    "query_social_notifications",
    "pop_due_proactive_social_briefing",
    "format_social_memory_for_prompt",
]
