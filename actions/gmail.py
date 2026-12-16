from core.storage.paths import get_config_path
# actions/gmail.py
# SonuAI — Gmail (send + read recent mail via SMTP/IMAP app password)

import json
import re
import smtplib
import imaplib
import email
import sys
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.header import decode_header
from pathlib import Path

SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 465
IMAP_HOST = "imap.gmail.com"
IMAP_PORT = 993


def get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


CONFIG_PATH = get_config_path('api_keys.json')


def _load_config() -> dict:
    try:
        from core.security import keyring as _kr
        return _kr.load_json(CONFIG_PATH)
    except Exception:
        return {}


def _creds_error(cfg: dict) -> str | None:
    try:
        import google_oauth
        if google_oauth.has_token():
            return None  # full Gmail API via OAuth — no app password needed
    except Exception:
        pass
    user = (cfg.get("gmail_user") or "").strip()
    pwd  = (cfg.get("gmail_app_password") or "").strip()
    if not user:
        return ("Gmail is not configured yet, sir. I need your Gmail address "
                "saved as 'gmail_user' in config/api_keys.json.")
    if not pwd:
        return ("Your Gmail app password is missing, sir. Save it as "
                "'gmail_app_password' in config/api_keys.json "
                "(create it at myaccount.google.com → Security → App passwords). "
                "Or authorize Google OAuth (google_auth tool) — then no "
                "app password is needed.")
    return None


def _decode(s: str) -> str:
    if not s:
        return ""
    try:
        parts = decode_header(s)
    except Exception:
        return str(s)
    out = []
    for text, enc in parts:
        try:
            if isinstance(text, bytes):
                text = text.decode(enc or "utf-8", errors="replace")
        except Exception:
            pass
        out.append(str(text))
    return "".join(out)


def _body_snippet(msg) -> str:
    for part in msg.walk():
        if part.get_content_type() == "text/plain":
            try:
                payload = part.get_payload(decode=True)
                charset = part.get_content_charset() or "utf-8"
                text = payload.decode(charset, errors="replace")
            except Exception:
                continue
            text = re.sub(r"\s+", " ", text).strip()
            return text[:400]
    return "(no text body)"


def _send_gmail(cfg: dict, to: str, subject: str, body: str) -> str:
    user = (cfg.get("gmail_user") or "").strip()
    pwd  = (cfg.get("gmail_app_password") or "").strip()

    msg = MIMEMultipart("alternative")
    msg["From"]    = user
    msg["To"]      = to
    msg["Subject"] = subject
    msg.attach(MIMEText(body, "plain", "utf-8"))

    with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=30) as server:
        server.login(user, pwd)
        server.sendmail(user, [to], msg.as_string())
    return f"Email sent to {to} with subject '{subject}'."


def _read_gmail(cfg: dict, limit: int) -> str:
    user = (cfg.get("gmail_user") or "").strip()
    pwd  = (cfg.get("gmail_app_password") or "").strip()
    limit = max(1, min(int(limit or 5), 20))

    with imaplib.IMAP4_SSL(IMAP_HOST, IMAP_PORT, timeout=30) as conn:
        conn.login(user, pwd)
        conn.select("INBOX")
        typ, data = conn.search(None, "ALL")
        if typ != "OK" or not data or not data[0]:
            return "No emails in the inbox, sir."
        ids = data[0].split()[-limit:]
        lines = []
        for num in reversed(ids):
            typ, msg_data = conn.fetch(num, "(RFC822)")
            if typ != "OK" or not msg_data:
                continue
            raw = msg_data[0][1]
            msg = email.message_from_bytes(raw)
            frm = _decode(msg.get("From", "?"))
            subj = _decode(msg.get("Subject", "(no subject)"))
            lines.append(f"• {frm} — {subj}\n   {_body_snippet(msg)}")
    return "Recent emails:\n" + "\n".join(lines)


# ── Gmail API (used when Google OAuth is authorized) ────────────────────────

def _gmail_service():
    from googleapiclient.discovery import build
    import google_oauth
    creds = google_oauth.get_credentials()
    if not creds:
        return None
    return build("gmail", "v1", credentials=creds)


def _send_gmail_api(creds, to: str, subject: str, body: str) -> str:
    import base64
    from email.mime.text import MIMEText
    svc = _gmail_service()
    msg = MIMEText(body, "plain", "utf-8")
    msg["To"]      = to
    msg["Subject"] = subject
    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii")
    svc.users().messages().send(
        userId="me", body={"raw": raw}).execute()
    return f"Email sent to {to} with subject '{subject}'."


def _read_gmail_api(creds, limit: int) -> str:
    svc = _gmail_service()
    res = svc.users().messages().list(
        userId="me", maxResults=min(int(limit or 5), 20),
        labelIds=["INBOX"], q="in:inbox").execute()
    items = res.get("messages", [])
    if not items:
        return "No emails in the inbox, sir."
    lines = ["Recent emails:"]
    for it in items:
        full = svc.users().messages().get(
            userId="me", id=it["id"],
            format="metadata",
            metadataHeaders=["From", "Subject"]).execute()
        hdrs = {h["name"]: h["value"] for h in full.get("payload", {}).get("headers", [])}
        frm = hdrs.get("From", "?")
        subj = hdrs.get("Subject", "(no subject)")
        lines.append(f"• {frm} — {subj}")
    return "\n".join(lines)


def gmail_action(
    parameters: dict,
    response=None,
    player=None,
    session_memory=None,
) -> str:
    """Gmail operations: send | read | unread | search (supports OAuth, IMAP/SMTP, AND zero-config Chrome CDP!)"""
    params = parameters or {}
    action = str(params.get("action", "send")).lower().strip()
    to = str(params.get("to") or params.get("receiver") or params.get("recipient") or "").strip()
    subject = str(params.get("subject") or "").strip()
    body = str(params.get("body") or params.get("message") or params.get("text") or "").strip()
    topic = str(params.get("topic") or "").strip()
    language = str(params.get("language") or "").strip()
    query = str(params.get("query") or params.get("contact") or "").strip()
    limit = int(params.get("limit") or 5)

    if action in ("send", "compose") and not body and topic:
        try:
            from connected_apps import compose_topic_message
            subj_gen, body = compose_topic_message(topic, recipient=to, platform_name="gmail", language=language)
            if not subject:
                subject = subj_gen
        except Exception:
            body = topic
    elif action in ("send", "compose") and body:
        try:
            from core.studio.social_agent import optimize_social_message_text
            body = optimize_social_message_text(body, platform="gmail", recipient=to, topic=topic)
        except Exception:
            pass

    if action in ("send", "compose") and to and body:
        try:
            from core.studio.social_agent import OUTBOUND_DEDUPLICATOR, user_explicitly_requested_repeat
            ok_dedup, dedup_reason = OUTBOUND_DEDUPLICATOR.check_and_record(
                platform="gmail",
                recipient=to,
                message=body,
                allow_repeat=bool(params.get("allow_repeat")) or user_explicitly_requested_repeat(f"{topic} {body}"),
            )
            if not ok_dedup:
                return dedup_reason
        except Exception:
            pass

    if not subject:
        subject = "From SonuAI"

    # 1. Prefer Gmail API when OAuth token is authorized
    try:
        import google_oauth
        if google_oauth.has_token():
            try:
                if action in ("send", "compose"):
                    if not to:
                        return "I need the recipient's email address, sir."
                    if not body:
                        return "I need the message body, sir."
                    return _send_gmail_api(google_oauth.get_credentials(), to, subject, body)
                if action in ("read", "check", "inbox", "latest", "unread", "search"):
                    return _read_gmail_api(google_oauth.get_credentials(), limit)
            except Exception as e:
                print(f"[gmail] OAuth API notice, checking next engine: {e}")
    except Exception:
        pass

    # 2. IMAP/SMTP when App Password is configured
    cfg = _load_config()
    err = _creds_error(cfg)
    if not err:
        try:
            if action in ("send", "compose"):
                if not to:
                    return "I need the recipient's email address, sir."
                if not body:
                    return "I need the message body, sir."
                return _send_gmail(cfg, to, subject, body)

            if action in ("read", "check", "inbox", "latest", "unread"):
                return _read_gmail(cfg, limit)
        except smtplib.SMTPAuthenticationError:
            pass
        except Exception as e:
            print(f"[gmail] IMAP/SMTP notice, trying Chrome CDP Gmail: {e}")

    # 3. Zero-config Signed-In Google Chrome CDP Gmail Engine!
    try:
        from connected_apps import gmail_cdp_action, _get_live_cdp_port, preferred_browser_label
        b_lbl, b_exe = preferred_browser_label()
        if _get_live_cdp_port() > 0 or b_exe:
            cdp_res = gmail_cdp_action(
                action=action,
                to=to,
                subject=subject,
                body=body,
                query=query or (to if action == "search" else ""),
                limit=limit,
            )
            if cdp_res and not cdp_res.startswith("Could not connect to Chrome/Edge"):
                return cdp_res
    except Exception as _cdp_err:
        print(f"[gmail] CDP Gmail notice: {_cdp_err}")

    if err:
        return err
    return f"Unknown Gmail action: {action}. Use 'send', 'read', 'unread', or 'search', sir."
