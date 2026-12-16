"""core/studio/runtime_verifier.py — Sonu AI v2.2.0 Zero-Token Live Runtime Smoke Verifier
& Seamless Tail-Continuation Stitcher.

Eliminates two major hidden defects in multi-agent code generation at `0` extra LLM cost
on healthy builds:
  1. Cross-File DOM & Symbol Wiring Verifier:
       Ensures `document.getElementById('X')` in `.js` actually matches `id="X"` in `.html`
       (unless dynamically created in JS), and verifies Python intra-workspace imports.
  2. Sandboxed Headless JS VM Smoke Execution (`node` `vm.runInNewContext`, `1.8s` cap):
       Executes generated frontend JS against a realistic browser DOM stub (`window`,
       `document`, `localStorage`, `fetch`, `Canvas`, `requestAnimationFrame`) so top-level
       `ReferenceError` / `TypeError` crashes are caught BEFORE delivery and handed to `Fixer`!
  3. Truncated Code Detector & Tail-Continuation Helper:
       Detects mid-token cutoffs (`finish_reason=length`: missing `</html>`, unclosed braces,
       or unexpected EOF) and builds a minimal 18-line tail-anchor continuation prompt.
"""
from __future__ import annotations

import ast
import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Callable, Optional


def detect_truncated_code_file(rel_path: str, content: str) -> bool:
    """Return True if `content` shows clear structural signs of mid-stream token truncation."""
    txt = (content or "").rstrip()
    if len(txt) < 40:
        return False
    ext = Path(rel_path).suffix.lower()
    if ext in (".html", ".htm"):
        low = txt.lower()
        if "<html" in low and "</html>" not in low:
            return True
        if "<script" in low and low.count("<script") > low.count("</script>"):
            return True
    elif ext in (".js", ".jsx", ".ts", ".tsx", ".css"):
        # Ignore strings roughly and check severe brace imbalance at EOF
        opens = txt.count("{") - txt.count("}")
        if opens >= 2 and not txt.endswith((";", "}", ")", "*/")):
            return True
    elif ext == ".py":
        try:
            ast.parse(txt)
        except SyntaxError as exc:
            msg = str(exc).lower()
            if "unexpected eof" in msg or "was never closed" in msg or "unterminated" in msg:
                return True
    return False


def stitch_truncated_file_if_needed(
    rel_path: str,
    content: str,
    ask_fn: Callable[[str, str], str],
) -> str:
    """If `content` was cut off mid-output, fetch ONLY the missing tail anchored on the
    final 18 lines and stitch cleanly without regenerating the whole file."""
    if not detect_truncated_code_file(rel_path, content):
        return content
    lines = content.splitlines()
    tail_anchor = "\n".join(lines[-18:])
    sys_p = (
        "You are a precision code continuation engine. Return ONLY the exact remaining code "
        "that immediately follows the provided tail anchor to finish the file cleanly. "
        "Do NOT repeat the anchor lines and do NOT wrap in markdown explanations."
    )
    usr_p = (
        f"FILE: {rel_path}\n"
        f"TAIL ANCHOR (LAST 18 LINES ALREADY WRITTEN):\n```\n{tail_anchor}\n```\n"
        "Output ONLY the remaining code after the last line above:"
    )
    try:
        raw_tail = (ask_fn(sys_p, usr_p) or "").strip()
        # Strip markdown fences if present
        raw_tail = re.sub(r"^```[a-zA-Z0-9_-]*\n?", "", raw_tail)
        raw_tail = re.sub(r"\n?```$", "", raw_tail).rstrip()
        if raw_tail:
            # Remove accidental overlap of the very last line
            last_ln = lines[-1].strip() if lines else ""
            tail_lines = raw_tail.splitlines()
            if last_ln and tail_lines and tail_lines[0].strip() == last_ln:
                tail_lines = tail_lines[1:]
            return content.rstrip() + "\n" + "\n".join(tail_lines) + "\n"
    except Exception:
        pass
    return content


def _run_js_headless_vm_smoke(js_code: str, html_ids: list[str], rel_path: str) -> Optional[str]:
    """Execute `js_code` inside an isolated Node.js `vm` browser-DOM mock (`1.8s` timeout)
    to catch top-level `ReferenceError` / `TypeError` crashes at `0` LLM tokens."""
    node_bin = shutil.which("node")
    if not node_bin or not js_code.strip():
        return None
    # Skip ES-module files with `import ... from` since browser ES modules need bundler/module loader
    if re.search(r"^\s*(?:import|export)\s+", js_code, re.M):
        return None

    harness = r"""
const vm = require('vm');
const payload = JSON.parse(process.argv[1]);
const knownIds = new Set(payload.ids || []);
function makeEl(tag) {
  return new Proxy({
    tagName: (tag || 'DIV').toUpperCase(),
    style: {},
    dataset: {},
    classList: { add(){}, remove(){}, toggle(){ return false; }, contains(){ return false; } },
    children: [],
    childNodes: [],
    value: '',
    innerHTML: '',
    textContent: '',
    innerText: '',
    checked: false,
    disabled: false,
    width: 800,
    height: 600,
    addEventListener(){},
    removeEventListener(){},
    appendChild(c){ return c; },
    prepend(){},
    remove(){},
    setAttribute(){},
    getAttribute(){ return ''; },
    querySelector(){ return makeEl('DIV'); },
    querySelectorAll(){ return []; },
    getBoundingClientRect(){ return {left:0,top:0,width:300,height:120,right:300,bottom:120}; },
    getContext(){
      return new Proxy({}, { get: () => (..._a) => ({ addColorStop(){}, width: 50 }) });
    },
    focus(){}, click(){}, reset(){}
  }, {
    get(t, p) { return (p in t) ? t[p] : () => {}; },
    set(t, p, v) { t[p] = v; return true; }
  });
}
const store = {};
const doc = {
  body: makeEl('BODY'),
  documentElement: makeEl('HTML'),
  head: makeEl('HEAD'),
  readyState: 'complete',
  getElementById(id) { return knownIds.size === 0 || knownIds.has(id) ? makeEl('DIV') : null; },
  querySelector(sel) {
    if (typeof sel === 'string' && sel.startsWith('#') && !sel.includes(' ') && knownIds.size > 0) {
      const id = sel.slice(1);
      if (!knownIds.has(id)) return null;
    }
    return makeEl('DIV');
  },
  querySelectorAll() { return []; },
  getElementsByClassName() { return []; },
  getElementsByTagName() { return []; },
  createElement(t) { return makeEl(t); },
  createDocumentFragment() { return makeEl('FRAGMENT'); },
  addEventListener(ev, fn) { if (ev === 'DOMContentLoaded' && typeof fn === 'function') fn(); }
};
const win = {
  document: doc,
  console: { log(){}, warn(){}, error(){}, info(){} },
  localStorage: { getItem(k){ return store[k] || null; }, setItem(k,v){ store[k]=String(v); }, removeItem(k){ delete store[k]; }, clear(){} },
  sessionStorage: { getItem(){ return null; }, setItem(){}, removeItem(){}, clear(){} },
  location: { href: 'http://localhost/', search: '', hash: '', reload(){} },
  navigator: { userAgent: 'SonuSmokeVM', clipboard: { writeText: async ()=>{} } },
  innerWidth: 1280, innerHeight: 800, devicePixelRatio: 1,
  setTimeout: () => 1, clearTimeout(){}, setInterval: () => 1, clearInterval(){},
  requestAnimationFrame: () => 1, cancelAnimationFrame(){},
  fetch: async () => ({ ok: true, status: 200, json: async () => ({}), text: async () => '' }),
  alert(){}, confirm: () => true, prompt: () => '',
  AudioContext: function(){ return { createOscillator:()=>makeEl('OSC'), createGain:()=>makeEl('GAIN'), destination:{} }; },
  Int16Array, Float32Array, Uint8Array, Array, Object, Math, Date, JSON, Promise, Map, Set, RegExp, Error, Number, String, Boolean, parseInt, parseFloat, isNaN, encodeURIComponent, decodeURIComponent
};
win.window = win;
win.globalThis = win;
Object.assign(win, { getElementById: doc.getElementById.bind(doc) });
try {
  const ctx = vm.createContext(win);
  vm.runInContext(payload.code, ctx, { timeout: 900, filename: payload.file });
  process.stdout.write('OK');
} catch (err) {
  process.stdout.write('ERR:' + (err && err.stack ? err.stack.split('\n').slice(0, 2).join(' | ') : String(err)));
}
"""
    try:
        arg_json = json.dumps({"code": js_code, "ids": html_ids[:250], "file": rel_path})
        proc = subprocess.run(
            [node_bin, "-e", harness, arg_json],
            capture_output=True,
            text=True,
            timeout=2.2,
        )
        out = (proc.stdout or "").strip()
        if out.startswith("ERR:"):
            return f"Runtime JS crash in `{rel_path}` during page load: {out[4:220]}"
    except Exception:
        pass
    return None


def verify_live_runtime_and_dom_wiring(
    ws: Path,
    code_files: list[dict[str, Any]],
    p_kind: str = "html_web",
) -> tuple[bool, list[str]]:
    """`0`-Token Live Runtime & Cross-File DOM/Import Verifier for `Builder` & `Reviewer`."""
    issues: list[str] = []
    if not code_files:
        return True, []

    file_map: dict[str, str] = {}
    for cf in code_files:
        rel = str(cf.get("path") or "").replace("\\", "/").lstrip("./")
        if not rel:
            continue
        txt = cf.get("content")
        if not isinstance(txt, str):
            p = ws / rel
            txt = p.read_text(encoding="utf-8", errors="replace") if p.is_file() else ""
        file_map[rel] = txt
        if detect_truncated_code_file(rel, txt):
            issues.append(f"`{rel}` appears truncated mid-block (incomplete closing tags/braces/EOF).")

    # 1. HTML <-> JS DOM ID cross-wiring + Headless Node VM runtime check
    html_files = {k: v for k, v in file_map.items() if k.lower().endswith((".html", ".htm"))}
    js_files = {k: v for k, v in file_map.items() if k.lower().endswith(".js")}
    if html_files and js_files:
        html_ids: set[str] = set()
        for htxt in html_files.values():
            for mid in re.findall(r'\bid\s*=\s*["\']([^"\']+)["\']', htxt, re.I):
                html_ids.add(mid.strip())
            # Also collect inline `<script>` dynamic IDs
            for mid2 in re.findall(r'\bid\s*=\s*[`"\']([^`"\'${}]+)[`"\']', htxt):
                html_ids.add(mid2.strip())
        all_js_concat = "\n".join(js_files.values())
        for dyn_id in re.findall(r'(?:\.id\s*=\s*["\']([^"\']+)["\']|\bid=["\']([^"\']+)["\'])', all_js_concat):
            for g in dyn_id:
                if g:
                    html_ids.add(g.strip())

        for jpath, jtxt in js_files.items():
            # Check unguarded `document.getElementById('x').addEventListener` on missing IDs
            for m in re.finditer(r"document\.getElementById\(\s*['\"]([^'\"]+)['\"]\s*\)\s*\.", jtxt):
                req_id = m.group(1).strip()
                if html_ids and req_id not in html_ids:
                    issues.append(
                        f"`{jpath}` dereferences `document.getElementById('{req_id}').*` directly, "
                        f"but `id=\"{req_id}\"` is missing from HTML (`null` TypeError crash!)."
                    )
            vm_err = _run_js_headless_vm_smoke(jtxt, sorted(html_ids), jpath)
            if vm_err:
                issues.append(vm_err)

    # 2. Python intra-project module import check
    py_files = {k: v for k, v in file_map.items() if k.lower().endswith(".py")}
    if py_files:
        local_py_mods = {Path(k).stem for k in py_files}
        for ppath, ptxt in py_files.items():
            try:
                tree = ast.parse(ptxt, filename=ppath)
                for node in ast.walk(tree):
                    if isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                        root_mod = node.module.split(".")[0]
                        if root_mod in local_py_mods and f"{root_mod}.py" in py_files:
                            target_ast = ast.parse(py_files[f"{root_mod}.py"])
                            defined = {
                                getattr(n, "name", "")
                                for n in target_ast.body
                                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                            }
                            for n in target_ast.body:
                                if isinstance(n, ast.Assign):
                                    for t in n.targets:
                                        if isinstance(t, ast.Name):
                                            defined.add(t.id)
                            for alias in node.names:
                                if alias.name != "*" and alias.name not in defined:
                                    issues.append(
                                        f"`{ppath}` imports `{alias.name}` from `{root_mod}`, "
                                        f"but `{alias.name}` is not defined in `{root_mod}.py`."
                                    )
            except SyntaxError as exc:
                issues.append(f"Python SyntaxError in `{ppath}` line {exc.lineno}: {exc.msg}")
            except Exception:
                pass

    return (len(issues) == 0), issues
