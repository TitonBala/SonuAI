"""Google OAuth2 via Device Flow.

The user pastes `google_client_id` + `google_client_secret` (from a Google
Cloud "Desktop app" OAuth client) into config/api_keys.json. Then:

  auth_start()     -> returns a device-code URL + user code (for the phone)
  auth_poll(code)  -> polls the token endpoint until the user authorizes
  get_credentials()-> cached google.oauth2.credentials.Credentials (auto-refresh)

Access & refresh tokens are saved in config/google_token.json.
"""
from core.storage.paths import get_config_path
import json
import sys
import time
from pathlib import Path

import requests

import google.auth.transport.requests as gtr
from google.oauth2 import credentials as gcreds

SCOPES = [
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/calendar",
    "https://www.googleapis.com/auth/drive",
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/userinfo.email",
]

TOKEN_URI    = "https://oauth2.googleapis.com/token"
DEVICE_URI   = "https://oauth2.googleapis.com/device/code"
USER_URI     = "https://www.googleapis.com/oauth2/v2/userinfo"
AUTH_URI     = "https://accounts.google.com/o/oauth2/v2/auth"


def get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent


CONFIG_PATH = get_config_path('api_keys.json')
TOKEN_PATH  = get_config_path('google_token.json')

_cached = None


def _load_config() -> dict:
    try:
        from core.security import keyring as _kr
        return _kr.load_json(CONFIG_PATH)
    except Exception:
        return {}


def _load_token() -> dict:
    try:
        from core.security import keyring as _kr
        return _kr.load_json(TOKEN_PATH)
    except Exception:
        return {}


def _save_token(tok: dict) -> None:
    from core.security import keyring as _kr
    _kr.save_json(TOKEN_PATH, tok)


def client_ids() -> tuple:
    cfg = _load_config()
    cid = (cfg.get("google_client_id") or "").strip()
    sec = (cfg.get("google_client_secret") or "").strip()
    return cid, sec


def is_configured() -> bool:
    cid, sec = client_ids()
    return bool(cid and sec)


def has_token() -> bool:
    return bool(_load_token().get("refresh_token"))


_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Sonu AI · Google Connected</title>
<style>
  body { margin:0; font-family:'Segoe UI',Arial,sans-serif;
         background:radial-gradient(1200px 600px at 50% -100px,#2d182b,#0d0a10 70%); }
  .card { max-width:440px; margin:12vh auto 0; padding:40px 36px; text-align:center;
          background:#171019; border:1px solid #493044; border-radius:20px;
          box-shadow:0 20px 60px rgba(0,0,0,.55); color:#f2e6ee; }
  .badge { width:84px; height:84px; margin:0 auto 20px; border-radius:50%;
           background:#7fd6a8; color:#0d0a10; font-size:44px; line-height:84px; font-weight:700;
           box-shadow:0 0 0 12px rgba(127,214,168,.15), 0 8px 30px rgba(127,214,168,.35); }
  h1 { font-size:22px; margin:0 0 10px; color:#e9a0c0; }
  p  { color:#c3acbd; font-size:14px; line-height:1.6; margin:6px 0; }
  .mono { color:#b08aa0; font-size:12px; margin-top:14px; }
  .dot { display:inline-block; width:8px; height:8px; border-radius:50%;
         background:#7fd6a8; margin-right:6px; }
</style>
</head>
<body>
  <div class="card">
    <div class="badge">&#10003;</div>
    <h1>%TITLE%</h1>
    <p>%SUBTEXT%</p>
    <p class="mono"><span class="dot"></span>You can safely close this browser tab now.</p>
  </div>
</body>
</html>"""


def _result_page(ok: bool) -> bytes:
    if ok:
        title   = "Sonu AI — Google Connected!"
        subtext = ("Your Google account is now linked for Gmail, YouTube, "
                   "Google Drive, Calendar, Google Home, and Maps.")
    else:
        title   = "Authorization Incomplete"
        subtext = ("Please return to Sonu AI Settings → Apps and try again.")
    return _PAGE.replace("%TITLE%", title).replace("%SUBTEXT%", subtext).encode("utf-8")


def _open_oauth_url(url: str) -> None:
    try:
        import connected_apps as _ca
        res = _ca.open_in_chrome_or_default(url)
        if res.get("ok"):
            return
    except Exception:
        pass
    import webbrowser
    webbrowser.open(url)


def auth_browser(timeout_seconds: int = 240) -> dict:
    """Standard consent flow: opens Chrome first (or Default Browser) on the PC.

    Works for Desktop-app OAuth clients (local redirect). The user authorizes
    in the browser, the flow saves the token and returns the account email.
    """
    return auth_browser_nopkce(port=8787, timeout_seconds=timeout_seconds)


def auth_browser_nopkce(port: int = 8787, timeout_seconds: int = 300) -> dict:
    """Consent flow using localhost callback + Chrome-first browser launch."""
    from urllib.parse import urlencode, parse_qs, urlparse
    import http.server, threading, secrets

    cid, sec = client_ids()
    if not cid or not sec:
        return {"ok": False, "error": "google_client_id/secret not configured."}

    server = None
    for try_port in (port, 8788, 8789, 0):
        try:
            class Handler(http.server.BaseHTTPRequestHandler):
                def log_message(self, *a):
                    pass

                def do_GET(self):
                    qs = parse_qs(urlparse(self.path).query)
                    if qs.get("state") == [result["state"]] and qs.get("code"):
                        result["code"] = qs["code"][0]
                        body = _result_page(ok=True)
                    else:
                        body = _result_page(ok=False)
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)

            server = http.server.HTTPServer(("127.0.0.1", try_port), Handler)
            port = int(server.server_address[1])
            break
        except Exception:
            server = None
            continue
    if server is None:
        return {"ok": False, "error": "Could not bind local callback port."}

    redirect = f"http://localhost:{port}/"
    state = secrets.token_urlsafe(16)
    result = {"code": None, "state": state}
    auth_url = (AUTH_URI + "?" + urlencode({
        "client_id":      cid,
        "redirect_uri":   redirect,
        "response_type":  "code",
        "scope":          " ".join(SCOPES),
        "access_type":    "offline",
        "prompt":         "consent",
        "state":          state,
    }))

    server.timeout = 1
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()

    _open_oauth_url(auth_url)
    deadline = time.time() + timeout_seconds
    while time.time() < deadline and not result["code"]:
        time.sleep(0.5)
    server.shutdown()

    if not result["code"]:
        return {"ok": False, "error": "timed out waiting for authorization."}

    resp = requests.post(TOKEN_URI, data={
        "client_id":     cid,
        "client_secret": sec,
        "code":          result["code"],
        "grant_type":    "authorization_code",
        "redirect_uri":  redirect,
    }, timeout=30)
    data = resp.json()
    if resp.status_code != 200:
        return {"ok": False, "error": f"token exchange failed: {data.get('error', resp.text[:200])}"}
    tok = {
        "client_id":     cid,
        "client_secret": sec,
        "refresh_token": data.get("refresh_token"),
        "token":         data.get("access_token"),
        "scopes":        data.get("scope", " ".join(SCOPES)),
    }
    _save_token(tok)
    em = email_address()
    try:
        import connected_apps as _ca
        _ca.mark_app_connected("google", True, method="oauth", email=em)
    except Exception:
        pass
    return {"ok": True, "email": em}


def auth_start() -> dict:
    """Start device flow; returns URL + user code + device_code + poll info."""
    cid, _ = client_ids()
    if not cid:
        return {"ok": False, "error": "google_client_id is not set in config/api_keys.json."}
    resp = requests.post(DEVICE_URI, data={
        "client_id": cid,
        "scope": " ".join(SCOPES),
    }, timeout=30)
    if resp.status_code != 200:
        return {"ok": False, "error": f"device/code failed: {resp.text[:300]}"}
    data = resp.json()
    data["ok"] = True
    return data


def auth_poll(device_code: str, interval: int = 5, timeout: int = 300) -> dict:
    """Poll the token endpoint until the user authorizes (or timeouts)."""
    cid, sec = client_ids()
    deadline = time.time() + timeout
    while time.time() < deadline:
        resp = requests.post(TOKEN_URI, data={
            "client_id":     cid,
            "client_secret": sec,
            "device_code":   device_code,
            "grant_type":    "urn:ietf:params:oauth:grant-type:device_code",
        }, timeout=30)
        data = resp.json()
        if resp.status_code == 200:
            tok = {
                "client_id":      cid,
                "client_secret":  sec,
                "refresh_token":  data.get("refresh_token"),
                "token":          data.get("access_token"),
                "scopes":         data.get("scope", " ".join(SCOPES)),
            }
            if not tok["refresh_token"]:
                # token endpoint usually omits refresh_token for offline? keep anyway
                pass
            _save_token(tok)
            email = _fetch_email(data.get("access_token"))
            return {"ok": True, "email": email}
        if data.get("error") not in ("authorization_pending", "slow_down"):
            return {"ok": False, "error": f"token error: {data.get('error', resp.text[:200])}"}
        time.sleep(interval)
    return {"ok": False, "error": "timed out waiting for authorization."}


def _fetch_email(access_token: str) -> str | None:
    try:
        r = requests.get(USER_URI, headers={"Authorization": f"Bearer {access_token}"}, timeout=15)
        if r.status_code == 200:
            return r.json().get("email")
    except Exception:
        pass
    return None


def get_credentials(force_refresh: bool = False):
    """Return a working Credentials object, or None if not authorized."""
    global _cached
    tok = _load_token()
    refresh = tok.get("refresh_token")
    cid     = tok.get("client_id")
    sec     = tok.get("client_secret")
    if not refresh or not cid or not sec:
        return None
    if _cached is not None and not force_refresh:
        return _cached
    creds = gcreds.Credentials(
        token=tok.get("token"),
        refresh_token=refresh,
        token_uri=TOKEN_URI,
        client_id=cid,
        client_secret=sec,
        scopes=tok.get("scopes", SCOPES),
    )
    if creds.expired or force_refresh:
        try:
            creds.refresh(gtr.Request())
            tok["token"] = creds.token
            _save_token(tok)
        except Exception:
            return None
    _cached = creds
    return creds


def email_address() -> str:
    tok = _load_token()
    if tok.get("email"):
        return tok["email"]
    creds = get_credentials()
    if not creds:
        return ""
    try:
        r = requests.get(USER_URI, headers={
            "Authorization": f"Bearer {creds.token}"}, timeout=15)
        if r.status_code == 200:
            em = r.json().get("email", "")
            tok["email"] = em
            _save_token(tok)
            return em
    except Exception:
        pass
    return ""


def status() -> str:
    cid, sec = client_ids()
    has_cfg  = bool(cid and sec)
    has_tok  = has_token()
    email    = email_address() if has_tok else ""
    lines = [
        "Google OAuth:",
        f"  client configured: {has_cfg}",
        f"  authorized:        {has_tok}" + (f" ({email})" if email else ""),
    ]
    return "\n".join(lines)
