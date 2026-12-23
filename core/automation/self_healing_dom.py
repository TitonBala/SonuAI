"""core/automation/self_healing_dom.py — Zero-Bloat Self-Healing Browser DOM & Cloud Vision Fallback.

Why Zero-Bloat?
  Uses ZERO local LLM or local OCR/vision weights (0 KB added to SonuAI.exe!).
  Instead combines:
    1. Learned Domain Selector Cache (`config/healed_selectors_cache.json`)
    2. Multi-Language Semantic DOM Heuristic Scorer (English + বাংলা + हिन्दी ARIA labels,
       placeholders, `role`, `contenteditable`, and button geometry)
    3. Cloud Vision Screenshot Coordinate Fallback (`Page.captureScreenshot` -> existing
       `api_keys.vision_generate` cloud API) ONLY when all CSS & semantic DOM probes miss!
"""
from __future__ import annotations
from core.storage.paths import get_config_path

import base64
import json
import re
import sys
import time
from pathlib import Path
from typing import Any


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent.parent


HEALED_CACHE_PATH = get_config_path('healed_selectors_cache.json')

# Trilingual (English + Bangla + Hindi) semantic intent keywords
SEMANTIC_INTENT_KEYWORDS: dict[str, tuple[str, ...]] = {
    "composer": (
        "message", "type a message", "write a message", "reply", "chat", "what's on your mind",
        "write something", "start a post", "caption",
        "মেসেজ", "বার্তা", "লিখুন", "পোস্ট লিখুন", "কী ভাবছেন", "মন্তব্য",
        "संदेश", "मैसेज", "लिखें", "पोस्ट लिखें", "कुछ लिखें",
    ),
    "send": (
        "send", "submit", "press enter to send", "send message",
        "পাঠান", "প্রেরণ", "সেন্ড",
        "भेजें", "सेंड",
    ),
    "search": (
        "search", "find", "search or start new chat", "filter",
        "খুঁজুন", "সার্চ", "অনুসন্ধান",
        "खोजें", "सर्च",
    ),
    "post": (
        "post", "publish", "share", "tweet",
        "পোস্ট", "পোস্ট করুন", "শেয়ার",
        "पोस्ट", "शेयर", "प्रकाशित",
    ),
}


def load_healed_cache(path: Path | None = None) -> dict[str, dict[str, Any]]:
    p = Path(path or HEALED_CACHE_PATH)
    try:
        if p.exists():
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


def save_healed_selector(domain: str, intent: str, selector_hint: str, path: Path | None = None) -> None:
    if not domain or not intent or not selector_hint:
        return
    p = Path(path or HEALED_CACHE_PATH)
    p.parent.mkdir(parents=True, exist_ok=True)
    cache = load_healed_cache(p)
    dom_map = cache.setdefault(domain.lower().strip(), {})
    dom_map[intent.lower().strip()] = {
        "selector": selector_hint,
    }
    try:
        p.write_text(json.dumps(cache, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def score_dom_candidates(candidates: list[dict[str, Any]], intent: str) -> dict[str, Any] | None:
    """Pure deterministic scorer over extracted DOM candidate descriptors so it can be
    both executed live and unit-tested deterministically."""
    intent_key = (intent or "composer").strip().lower()
    keywords = SEMANTIC_INTENT_KEYWORDS.get(intent_key, SEMANTIC_INTENT_KEYWORDS["composer"])
    want_editable = intent_key in ("composer", "search")

    best_item: dict[str, Any] | None = None
    best_score = 0.0

    for cand in candidates or []:
        if not isinstance(cand, dict):
            continue
        w = float(cand.get("w") or 0)
        h = float(cand.get("h") or 0)
        if w < 12 or h < 10:
            continue

        tag = str(cand.get("tag") or "").upper()
        role = str(cand.get("role") or "").lower()
        is_ce = bool(cand.get("isCE"))
        blob = " ".join(
            str(cand.get(k) or "")
            for k in ("aria", "placeholder", "title", "text", "name", "testid")
        ).lower()

        score = 0.0
        if want_editable:
            if is_ce or tag in ("TEXTAREA", "INPUT") or role in ("textbox", "searchbox", "combobox"):
                score += 35.0
            else:
                continue
        else:
            if tag == "BUTTON" or role == "button" or cand.get("clickable"):
                score += 30.0

        for kw in keywords:
            if kw in blob:
                score += 45.0 if blob == kw else 28.0

        # Geometry bonus: composers sit in main/bottom area and are wide; buttons are compact
        if intent_key == "composer" and w >= 160:
            score += 15.0
        elif intent_key in ("send", "post") and 16 <= w <= 260 and 16 <= h <= 90:
            score += 12.0

        if score > best_score:
            best_score = score
            best_item = dict(cand)
            best_item["score"] = round(score, 2)

    if best_item and best_score >= 45.0:
        return best_item
    return None


def heal_element_in_cdp(cdp: Any, intent: str, domain: str = "") -> dict[str, Any] | None:
    """Attempt Tier-0 (cached selector) -> Tier-1 (Semantic DOM scan) -> Tier-2 (Cloud Vision)."""
    intent_key = (intent or "composer").strip().lower()
    dom_key = (domain or "").strip().lower()

    # Tier 0: Try learned cached selector for this domain
    if dom_key:
        cached = (load_healed_cache().get(dom_key) or {}).get(intent_key)
        sel = str((cached or {}).get("selector") or "").strip()
        if sel:
            try:
                loc = cdp.eval_js(f"""
                (() => {{
                  const el = document.querySelector({json.dumps(sel)});
                  if (!el) return null;
                  const r = el.getBoundingClientRect();
                  if (r.width < 12 || r.height < 10) return null;
                  return {{x: r.left + r.width * 0.5, y: r.top + r.height * 0.5, tag: el.tagName, isCE: Boolean(el.isContentEditable), selector: {json.dumps(sel)}, method: 'healed_cache'}};
                }})()
                """)
                if isinstance(loc, dict) and "x" in loc:
                    return loc
            except Exception:
                pass

    # Tier 1: Lightweight Semantic DOM extraction across English + Bangla + Hindi attributes
    try:
        raw_cands = cdp.eval_js("""
        (() => {
          const q = 'textarea, input:not([type="hidden"]), [contenteditable="true"], [role="textbox"], [role="searchbox"], button, [role="button"]';
          const nodes = Array.from(document.querySelectorAll(q)).slice(0, 90);
          return nodes.map(el => {
            const r = el.getBoundingClientRect();
            const aria = el.getAttribute('aria-label') || '';
            const placeholder = el.getAttribute('placeholder') || '';
            const title = el.getAttribute('title') || '';
            const testid = el.getAttribute('data-testid') || el.getAttribute('data-tab') || '';
            const name = el.getAttribute('name') || '';
            const text = (el.innerText || el.value || '').slice(0, 80).trim();
            let selector = '';
            if (aria) selector = `${el.tagName.toLowerCase()}[aria-label=${JSON.stringify(aria)}]`;
            else if (placeholder) selector = `${el.tagName.toLowerCase()}[placeholder=${JSON.stringify(placeholder)}]`;
            else if (testid) selector = `[data-testid=${JSON.stringify(testid)}]`;
            return {
              x: r.left + r.width * 0.5,
              y: r.top + r.height * 0.5,
              w: r.width,
              h: r.height,
              tag: el.tagName,
              role: el.getAttribute('role') || '',
              isCE: Boolean(el.isContentEditable),
              clickable: el.tagName === 'BUTTON' || el.getAttribute('role') === 'button',
              aria, placeholder, title, testid, name, text, selector
            };
          }).filter(c => c.w >= 12 && c.h >= 10 && c.x >= 0 && c.y >= 0);
        })()
        """)
        if isinstance(raw_cands, list):
            winner = score_dom_candidates(raw_cands, intent_key)
            if winner:
                winner["method"] = "semantic_dom_heal"
                if dom_key and winner.get("selector"):
                    save_healed_selector(dom_key, intent_key, str(winner["selector"]))
                return winner
    except Exception:
        pass

    # Tier 2: Cloud Vision Coordinate Fallback (0 MB local bloat — uses existing cloud vision API)
    return heal_via_cloud_vision(cdp, intent_key)


def heal_via_cloud_vision(cdp: Any, intent: str) -> dict[str, Any] | None:
    """Use a viewport image only with screen-capture and cloud-vision consent."""
    try:
        from core.privacy import is_capability_enabled
        if not is_capability_enabled("screen_process"):
            return None
    except Exception:
        return None
    try:
        import user_profile as _up
        from core.vision.source_selection import selected_source
        if selected_source(_up.get_profile(), "screen") != "desktop":
            return None
    except Exception:
        return None
    try:
        vp = cdp.eval_js("({w: window.innerWidth || 1200, h: window.innerHeight || 800})")
        vw = float((vp or {}).get("w") or 1200)
        vh = float((vp or {}).get("h") or 800)

        snap = cdp.call("Page.captureScreenshot", {"format": "jpeg", "quality": 60})
        b64 = str((snap or {}).get("data") or ((snap or {}).get("result") or {}).get("data") or "")
        if not b64:
            return None
        jpeg_bytes = base64.b64decode(b64)
        captured_at = time.time()

        import api_keys
        if not api_keys.get_all_keys():
            return None

        prompt = (
            f"Locate the primary '{intent}' UI control (button or text input box) on this web app screen. "
            "Return ONLY valid JSON with normalized percentage coordinates from 0 to 100: "
            "{\"found\": true, \"x_pct\": 50.0, \"y_pct\": 90.0} or {\"found\": false}."
        )
        from google.genai import types as gtypes
        part_img = gtypes.Part.from_bytes(data=jpeg_bytes, mime_type="image/jpeg")
        v_resp = api_keys.vision_generate(
            "gemini-3.8-flash",
            [part_img, prompt],
            source="desktop",
            captured_at=captured_at,
            pinned_source="desktop",
        )
        raw = str(getattr(v_resp, "text", "") or v_resp or "").strip()
        m = re.search(r"\{[\s\S]*?\}", raw)
        if not m:
            return None
        obj = json.loads(m.group(0))
        if not isinstance(obj, dict) or not obj.get("found"):
            return None

        x_pct = float(obj.get("x_pct", -1))
        y_pct = float(obj.get("y_pct", -1))
        if not (1.0 <= x_pct <= 99.0 and 1.0 <= y_pct <= 99.0):
            return None

        return {
            "x": round(vw * (x_pct / 100.0), 1),
            "y": round(vh * (y_pct / 100.0), 1),
            "tag": "VISION_TARGET",
            "isCE": intent in ("composer", "search"),
            "method": "cloud_vision_heal",
        }
    except Exception:
        return None


async def heal_element_in_playwright_page(
    page: Any,
    description: str,
    want_editable: bool = False,
) -> dict[str, Any] | None:
    """v2.2.0 Self-Healing DOM Bridge for `actions/browser_control.py` Playwright pages (`0` tokens):
    1. Checks domain-level learned cache (`config/healed_selectors_cache.json`).
    2. Scans live DOM candidates across `aria-label`, `placeholder`, `title`, `name`, `id`,
       `data-testid`, and visible text (English + বাংলা + हिन्दी) with fuzzy token scoring.
    3. Saves healed selector back to cache and returns `{x, y, selector, method}`."""
    desc_clean = (description or "").strip()
    if not desc_clean or page is None:
        return None
    desc_low = desc_clean.lower()
    tokens = [t for t in re.split(r"[\W_]+", desc_low) if len(t) >= 2]

    domain = ""
    try:
        from urllib.parse import urlparse
        domain = (urlparse(str(page.url or "")).netloc or "").lower()
    except Exception:
        domain = ""

    cache_key = f"{'input' if want_editable else 'click'}:{desc_low[:48]}"
    if domain:
        cached = (load_healed_cache().get(domain) or {}).get(cache_key)
        sel = str((cached or {}).get("selector") or "").strip()
        if sel:
            try:
                hit = await page.evaluate(
                    """(sel) => {
                      const el = document.querySelector(sel);
                      if (!el) return null;
                      const r = el.getBoundingClientRect();
                      if (r.width < 8 || r.height < 8) return null;
                      return {x: r.left + r.width * 0.5, y: r.top + r.height * 0.5, selector: sel, method: 'healed_cache'};
                    }""",
                    sel,
                )
                if isinstance(hit, dict) and "x" in hit:
                    return hit
            except Exception:
                pass

    try:
        raw_cands = await page.evaluate(
            """() => {
              const q = 'button, a, input:not([type="hidden"]), textarea, select, [role="button"], [role="link"], [role="textbox"], [role="searchbox"], [contenteditable="true"]';
              return Array.from(document.querySelectorAll(q)).slice(0, 140).map(el => {
                const r = el.getBoundingClientRect();
                const aria = el.getAttribute('aria-label') || '';
                const placeholder = el.getAttribute('placeholder') || '';
                const title = el.getAttribute('title') || '';
                const testid = el.getAttribute('data-testid') || '';
                const id = el.id || '';
                const name = el.getAttribute('name') || '';
                const text = (el.innerText || el.value || '').slice(0, 90).trim();
                let selector = '';
                if (id) selector = `#${CSS.escape(id)}`;
                else if (testid) selector = `[data-testid=${JSON.stringify(testid)}]`;
                else if (aria) selector = `${el.tagName.toLowerCase()}[aria-label=${JSON.stringify(aria)}]`;
                else if (placeholder) selector = `${el.tagName.toLowerCase()}[placeholder=${JSON.stringify(placeholder)}]`;
                else if (name) selector = `${el.tagName.toLowerCase()}[name=${JSON.stringify(name)}]`;
                return {
                  x: r.left + r.width * 0.5,
                  y: r.top + r.height * 0.5,
                  w: r.width,
                  h: r.height,
                  tag: el.tagName,
                  role: el.getAttribute('role') || '',
                  isCE: Boolean(el.isContentEditable),
                  aria, placeholder, title, testid, id, name, text, selector
                };
              }).filter(c => c.w >= 8 && c.h >= 8 && c.x >= 0 && c.y >= 0);
            }"""
        )
    except Exception:
        return None

    if not isinstance(raw_cands, list) or not raw_cands:
        return None

    # First check semantic intent map if description matches composer/send/search/post
    for intent_k, kws in SEMANTIC_INTENT_KEYWORDS.items():
        if any(k in desc_low for k in kws):
            sem_win = score_dom_candidates(raw_cands, intent_k)
            if sem_win:
                sem_win["method"] = "semantic_dom_heal"
                if domain and sem_win.get("selector"):
                    save_healed_selector(domain, cache_key, str(sem_win["selector"]))
                return sem_win

    # General multi-attribute token scorer
    best: dict[str, Any] | None = None
    best_sc = 0.0
    for c in raw_cands:
        tag = str(c.get("tag") or "").upper()
        role = str(c.get("role") or "").lower()
        editable = bool(c.get("isCE")) or tag in ("INPUT", "TEXTAREA", "SELECT") or role in ("textbox", "searchbox", "combobox")
        if want_editable and not editable:
            continue
        blob = " ".join(str(c.get(k) or "") for k in ("aria", "placeholder", "title", "text", "name", "id", "testid")).lower()
        if not blob.strip():
            continue
        sc = 18.0 if editable == want_editable else 5.0
        if desc_low in blob:
            sc += 55.0
        for tok in tokens:
            if tok in blob:
                sc += 18.0
        if sc > best_sc:
            best_sc = sc
            best = dict(c)
            best["method"] = "fuzzy_dom_heal"

    if best and best_sc >= 36.0:
        if domain and best.get("selector"):
            save_healed_selector(domain, cache_key, str(best["selector"]))
        return best
    return None
