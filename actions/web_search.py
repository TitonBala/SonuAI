from core.storage.paths import get_config_path
# actions/web_search.py
# SonuAI — Web Search
# Primary: Gemini google_search (yeni google.genai SDK)
# Fallback: DuckDuckGo (ddgs)

import sys
import time
from pathlib import Path


def get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent

BASE_DIR        = get_base_dir()
API_CONFIG_PATH = get_config_path('api_keys.json')

# 180s fast-skip cooldown when ALL Gemini search keys hit 429 quota (`01-05-51.log` fix)
_GEMINI_SEARCH_COOLDOWN_UNTIL: float = 0.0


def _localize_near_me_query(query: str) -> str:
    """Enrich 'near me' / 'আশেপাশে' / 'কাছে' queries with the user's saved city/country
    so DuckDuckGo/Gemini returns local places instead of US DoorDash results!"""
    q = (query or "").strip()
    low = q.lower()
    if not any(p in low for p in ("near me", "nearby", "কাছে", "আশেপাশে", "आसपास", "मेरे पास")):
        return q
    loc_hint = ""
    try:
        from memory.memory_manager import load_memory
        ident = (load_memory() or {}).get("identity") or {}
        for k in ("city", "location", "hometown", "address", "country"):
            entry = ident.get(k)
            val = entry.get("value") if isinstance(entry, dict) else entry
            if val and str(val).strip():
                loc_hint = str(val).strip()
                break
    except Exception:
        pass
    if not loc_hint:
        try:
            tz_off = -time.timezone // 60
            if tz_off == 360:
                loc_hint = "Bangladesh"
            elif tz_off == 330:
                loc_hint = "India"
        except Exception:
            pass
    if loc_hint and loc_hint.lower() not in low:
        return f"{q} ({loc_hint})"
    return q

def _get_api_key() -> str:
    from api_keys import next_key
    return next_key()


def _fetch_live_url_summary(url: str, max_chars: int = 5000) -> str:
    """Fetch and summarize a public webpage using the shared SSRF-safe client."""
    import re as _re
    from core.security.safe_http import fetch_public_url

    match = _re.search(r"""https?://[^\s"'<>]+""", str(url or ""), _re.I)
    if not match:
        raise ValueError("A public HTTP or HTTPS URL is required")
    target_url = match.group(0).rstrip(".,;:!?)]}")
    response = fetch_public_url(
        target_url,
        timeout=12,
        max_bytes=250_000,
        headers={"User-Agent": "SonuAI/secure-web-search"},
    )
    html = response.body.decode("utf-8", errors="replace")
    title_m = _re.search(r"<title[^>]*>(.*?)</title>", html, _re.I | _re.S)
    title = _re.sub(r"\s+", " ", title_m.group(1)).strip() if title_m else ""
    headings = [
        _re.sub(r"<[^>]+>", "", h).strip()
        for h in _re.findall(r"<h[1-3][^>]*>(.*?)</h[1-3]>", html, _re.I | _re.S)[:15]
    ]
    headings = [h for h in headings if h]
    cleaned = _re.sub(r"<(script|style|noscript)[^>]*>.*?</\1>", " ", html, flags=_re.I | _re.S)
    text = _re.sub(r"<[^>]+>", " ", cleaned)
    text = _re.sub(r"\s+", " ", text).strip()[:max_chars]
    out = [f"Live Website Inspection: {target_url}"]
    if title:
        out.append(f"Title: {title}")
    if headings:
        out.append("Main Sections / Headings: " + " | ".join(headings))
    if text:
        out.append(f"Visible Content:\n{text}")
    return "\n".join(out)


def _gemini_search(query: str) -> str:
    global _GEMINI_SEARCH_COOLDOWN_UNTIL
    if time.monotonic() < _GEMINI_SEARCH_COOLDOWN_UNTIL:
        raise RuntimeError("Gemini search in 429 cooldown — fast-routing to DDG")

    from google import genai
    import api_keys as _ak

    try:
        all_keys = _ak.get_all_keys()
    except Exception:
        all_keys = []

    last_err = None
    saw_429 = False
    for mdl in ("gemini-2.5-flash-lite", "gemini-2.5-flash", "gemini-3.5-flash-lite"):
        tried_keys: set[str] = set()
        max_attempts = max(1, min(len(all_keys), 3)) if all_keys else 1
        for _ in range(max_attempts):
            # Key rotation is global in api_keys.py; do not pass unsupported
            # model parameters or silently fall back after a signature error.
            key = _ak.next_key()
            if not key or key in tried_keys:
                for cand_k in all_keys:
                    if cand_k not in tried_keys:
                        key = cand_k
                        break
            if not key or key in tried_keys:
                break
            tried_keys.add(key)
            try:
                client = genai.Client(api_key=key)
                response = client.models.generate_content(
                    model=mdl,
                    contents=query,
                    config={"tools": [{"google_search": {}}]},
                )
                text = ""
                cands = getattr(response, "candidates", None) or []
                if cands and getattr(cands[0], "content", None):
                    for part in (cands[0].content.parts or []):
                        if hasattr(part, "text") and part.text:
                            text += part.text
                if text.strip():
                    _GEMINI_SEARCH_COOLDOWN_UNTIL = 0.0
                    return text.strip()
            except Exception as e:
                last_err = e
                err_s = str(e)
                if "429" in err_s or "RESOURCE_EXHAUSTED" in err_s:
                    saw_429 = True
                    try:
                        _ak.mark_exhausted(key)
                    except Exception:
                        pass
                continue
    if saw_429:
        _GEMINI_SEARCH_COOLDOWN_UNTIL = time.monotonic() + 180.0
    raise last_err or ValueError("Empty Gemini search response")


def _ddg_html_fallback(query: str, max_results: int = 6) -> list:
    """Pure-HTTP DuckDuckGo HTML fallback when `ddgs` package returns empty or is missing."""
    import html as _html
    import re as _re
    import urllib.parse as _up
    import urllib.request as _ureq

    url = "https://html.duckduckgo.com/html/"
    form_body = _up.urlencode({"q": query, "kl": "wt-wt"}).encode("utf-8")
    req = _ureq.Request(
        url,
        data=form_body,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            ),
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept-Language": "en-US,en;q=0.9",
            "Origin": "https://html.duckduckgo.com",
            "Referer": "https://html.duckduckgo.com/",
        },
        method="POST",
    )
    with _ureq.urlopen(req, timeout=10) as resp:
        page = resp.read(300_000).decode("utf-8", errors="replace")

    out = []
    blocks = _re.findall(
        r'<a[^>]*class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>(?:.*?<a[^>]*class="result__snippet"[^>]*>(.*?)</a>)?',
        page,
        flags=_re.I | _re.S,
    )
    for raw_href, raw_title, raw_snip in blocks[:max_results]:
        href = _html.unescape(raw_href)
        uddg_m = _re.search(r"[?&]uddg=([^&]+)", href)
        if uddg_m:
            href = _up.unquote(uddg_m.group(1))
        title = _html.unescape(_re.sub(r"<[^>]+>", "", raw_title)).strip()
        snip = _html.unescape(_re.sub(r"<[^>]+>", "", raw_snip or "")).strip()
        if title:
            out.append({"title": title, "snippet": snip, "url": href})
    return out


def _ddg_search(query: str, max_results: int = 6) -> list:
    import warnings
    results = []
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        try:
            try:
                from ddgs import DDGS
            except ImportError:
                from duckduckgo_search import DDGS
            with DDGS() as ddgs:
                for r in ddgs.text(query, max_results=max_results):
                    results.append({
                        "title":   r.get("title", ""),
                        "snippet": r.get("body", ""),
                        "url":     r.get("href", ""),
                    })
        except Exception as e:
            print(f"[WebSearch] ℹ️ ddgs package fallback ({type(e).__name__})")
    if not results:
        try:
            results = _ddg_html_fallback(query, max_results=max_results)
        except Exception as e2:
            print(f"[WebSearch] ⚠️ DDG HTML fallback failed ({type(e2).__name__})")
    return results

def _format_ddg(query: str, results: list) -> str:
    if not results:
        return f"No results found for: {query}"
    lines = [f"Search results for: {query}\n"]
    for i, r in enumerate(results, 1):
        if r.get("title"):   lines.append(f"{i}. {r['title']}")
        if r.get("snippet"): lines.append(f"   {r['snippet']}")
        if r.get("url"):     lines.append(f"   {r['url']}")
        lines.append("")
    return "\n".join(lines).strip()


def _compare(items: list, aspect: str) -> str:
    query = f"Compare {', '.join(items)} in terms of {aspect}. Give specific facts and data."
    try:
        return _gemini_search(query)
    except Exception as e:
        print(f"[WebSearch] Gemini compare failed ({type(e).__name__})")
        all_results = {}
        for item in items:
            try:
                all_results[item] = _ddg_search(f"{item} {aspect}", max_results=3)
            except Exception:
                all_results[item] = []
        if not any(all_results.get(item) for item in items):
            return "Comparison could not be completed: no source results were available."
        lines = [
            f"Comparison research — {aspect.upper()}",
            "Search snippets are unverified; review the cited sources before relying on claims.",
        ]
        for item in items:
            lines.append(f"\n▸ {item}")
            item_results = [r for r in all_results.get(item, [])[:3] if r.get("url") or r.get("snippet")]
            if not item_results:
                lines.append("  No source results found for this item.")
                continue
            for r in item_results:
                title = str(r.get("title") or "Untitled source").strip()
                snippet = str(r.get("snippet") or "").strip()
                source_url = str(r.get("url") or "").strip()
                lines.append(f"  • {title}")
                if snippet:
                    lines.append(f"    {snippet}")
                if source_url:
                    lines.append(f"    Source: {source_url}")
        return "\n".join(lines)


def web_search(
    parameters:     dict,
    response=None,
    player=None,
    session_memory=None,
) -> str:
    params = parameters or {}
    query  = params.get("query", "").strip()
    mode   = params.get("mode", "search").lower()
    items  = params.get("items", [])
    aspect = params.get("aspect", "general")

    if not query and not items:
        return "Please provide a search query, sir."

    if items and mode != "compare":
        mode = "compare"

    if player:
        player.write_log(f"[Search] {query or ', '.join(items)}")

    # Never persist or echo the raw user query in diagnostic logs.
    print(f"[WebSearch] Request received (mode={mode})")

    try:
        if mode == "compare" and items:
            print(f"[WebSearch] Comparing {len(items)} item(s)")
            result = _compare(items, aspect)
            print("[WebSearch] Comparison research response prepared")
            return result

        import re as _re
        url_match = _re.search(r"https?://[^\s\"'<>]+", query)
        if url_match:
            target_url = url_match.group(0).rstrip(".,;)")
            try:
                live_info = _fetch_live_url_summary(target_url)
                if live_info:
                    print("[WebSearch] Direct public URL fetch completed")
                    return live_info
            except Exception as ue:
                print(f"[WebSearch] Direct URL fetch skipped ({type(ue).__name__})")

        effective_q = _localize_near_me_query(query)
        print("[WebSearch] 🌐 Gemini search...")
        try:
            result = _gemini_search(effective_q)
            print("[WebSearch] ✅ Gemini OK.")
            return result
        except Exception as e:
            print(f"[WebSearch] ⚠️ Gemini failed ({type(e).__name__}), trying DDG...")
            results = _ddg_search(effective_q)
            result  = _format_ddg(effective_q, results)
            print(f"[WebSearch] ✅ DDG: {len(results)} results.")
            return result

    except Exception as e:
        print(f"[WebSearch] ❌ Failed ({type(e).__name__})")
        return f"Search failed, sir: {e}"
