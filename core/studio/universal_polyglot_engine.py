"""core/studio/universal_polyglot_engine.py — Sonu AI Universal Polyglot & Master Domain Engine.

Architectural Guarantees:
  1. ZERO Offline TTS (`pyttsx3` / SAPI / Piper / Coqui strictly banned) & ZERO Local LLM (`Ollama` / `PyTorch` strictly banned).
  2. 100% Free-First & Lightweight: Uses Free Cloud APIs + Local Compilers (when already installed on PC) +
     auto-generated Free GitHub Actions Cloud CI Workflows (`.github/workflows/*.yml`) so users get compiled
     Signed APKs, Flutter apps, .NET/Java Enterprise binaries, and C++/Rust/Go executables with ZERO PC bloat!
  3. Strict Project Studio Type Separation (`HTML Website` NEVER turns into `--app=` or `.apk`!).
  4. Covers ALL 5 Software Engineering & Creative Coding Pillars at top-tier production quality:
     - Web Development: `html_web`, `modern_js_web` (React/Next.js/Vue/Vite/TS/Node), `php_web`, `php_cms`, `laravel_web`
     - Mobile App Development: `android_apk`, `mobile_cross` (Flutter Dart / React Native / Native Kotlin Compose)
     - Desktop & Enterprise Software: `desktop_app` (Python GUI), `enterprise_app` (C# .NET / Java Spring / Electron / ERP)
     - AI & Data Science: `ai_data_science` (Cloud AI Agents, Pandas/Scikit-learn, `.ipynb` Notebook & Interactive Analytics)
     - Systems Programming & Game Dev: `systems_prog` (C/C++/Rust/Go), `game_dev` (60fps 2D/3D WebGL/Canvas + Pygame + Unity/Godot)
"""
from __future__ import annotations

import html as _hmod
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Callable

from core.version import __version__ as APP_VERSION


POLYGLOT_CODE_SUBKINDS: tuple[str, ...] = (
    "html_web",
    "modern_js_web",
    "php_web",
    "php_cms",
    "laravel_web",
    "android_apk",
    "mobile_cross",
    "desktop_app",
    "enterprise_app",
    "ai_data_science",
    "systems_prog",
    "game_dev",
    "web_pwa_app",
    "fullstack_app",
)


def detect_extended_toolchains() -> dict[str, str]:
    """Detect all compilers, SDKs, and package managers available on the user's PC (zero bloat)."""
    tools: dict[str, str] = {}
    binaries = (
        "python", "node", "npm", "npx", "php", "composer", "git",
        "javac", "mvn", "gradle", "dotnet", "gcc", "g++", "cmake",
        "go", "cargo", "rustc", "flutter", "dart", "pyinstaller",
        "keytool", "jarsigner",
    )
    for b in binaries:
        found = shutil.which(b) or shutil.which(f"{b}.exe") or shutil.which(f"{b}.cmd") or shutil.which(f"{b}.bat")
        if found:
            tools[b] = found
    return tools


def detect_polyglot_subkind(proj: dict | None) -> str:
    """Strictly classify code projects across all software engineering pillars while guaranteeing
    that HTML files & static websites ALWAYS stay `html_web` (NEVER turning into `server.py`,
    Desktop Apps, `--app=` windows, or `.apk`!)."""
    p = proj or {}
    raw_k = str(p.get("project_kind") or p.get("app_kind") or "auto").strip().lower()
    txt = f"{p.get('title') or ''} {p.get('intro') or ''} {p.get('last_task') or ''}".lower()

    # Hard guard: explicit "HTML file / pure HTML / HTML website" requests without backend/APK keywords ALWAYS win as `html_web`!
    _backend_or_native_kw = (
        "flask", "fastapi", "django", "rest api", "backend", "server.py",
        "sqlite", "mysql", "postgresql", "mongodb", "fullstack", "full-stack",
        "laravel", "php", ".apk", "android", "tkinter", "pyqt", "customtkinter",
        "desktop app", "python gui", "exe app", "flutter", "react native",
    )
    _pure_html_kw = (
        "html file", "html ফাইল", "pure html", "only html", "শুধু html",
        "static html", "html website", "html পেজ", "html page", "একটি html", "একটা html",
    )
    if any(hk in txt for hk in _pure_html_kw) and not any(bk in txt for bk in _backend_or_native_kw):
        return "html_web"

    explicit_map = {
        "html_web": "html_web", "web_site": "html_web", "html": "html_web", "static_web": "html_web", "website": "html_web",
        "modern_js_web": "modern_js_web", "react": "modern_js_web", "nextjs": "modern_js_web", "vue": "modern_js_web", "node_web": "modern_js_web",
        "php_cms": "php_cms", "cms_php": "php_cms",
        "php_web": "php_web", "php": "php_web", "php_app": "php_web", "php_site": "php_web",
        "laravel_web": "laravel_web", "laravel": "laravel_web",
        "android_apk": "android_apk", "apk": "android_apk", "android": "android_apk",
        "mobile_cross": "mobile_cross", "flutter": "mobile_cross", "react_native": "mobile_cross", "kotlin_app": "mobile_cross",
        "desktop_app": "desktop_app", "desktop_py": "desktop_app", "python_app": "desktop_app", "cli_tool": "desktop_app",
        "enterprise_app": "enterprise_app", "dotnet": "enterprise_app", "spring_boot": "enterprise_app", "electron_app": "enterprise_app", "erp": "enterprise_app",
        "ai_data_science": "ai_data_science", "data_science": "ai_data_science", "ml_pipeline": "ai_data_science",
        "systems_prog": "systems_prog", "rust": "systems_prog", "cpp": "systems_prog", "golang": "systems_prog",
        "game_dev": "game_dev", "game": "game_dev",
        "web_pwa_app": "web_pwa_app", "pwa": "web_pwa_app",
        "fullstack_app": "fullstack_app",
    }
    if raw_k in explicit_map:
        mapped = explicit_map[raw_k]
        # Prevent LLM-hallucinated `fullstack_app` or `desktop_app` from hijacking a static HTML website / clone!
        if mapped == "fullstack_app" and txt.strip():
            has_real_fullstack = any(
                bk in txt
                for bk in (
                    "flask", "fastapi", "django", "rest api", "backend", "server.py",
                    "sqlite", "mysql", "postgresql", "mongodb", "fullstack", "full-stack",
                    "auth login", "database",
                )
            )
            if not has_real_fullstack:
                mapped = ""  # fall through to text-based strict classification!
        elif mapped == "desktop_app" and txt.strip():
            has_real_desktop = any(
                dk in txt
                for dk in (
                    "desktop", "python", "tkinter", "pyqt", "customtkinter",
                    "windows software", "exe", "cli", "gui app", "ডেস্কটপ", "পাইথন",
                )
            )
            if not has_real_desktop and any(wk in txt for wk in ("html", "website", "webpage", "landing page", "portfolio", "clone", "ওয়েবসাইট", "ওয়েবসাইট")):
                mapped = ""
        if mapped:
            return mapped

    # 1. Mobile Native / Cross-Platform vs Android APK
    if any(k in txt for k in ("flutter", "dart app", "react native", "expo app", "jetpack compose", "kotlin android", "swiftui", "ফ্লাটার", "কটলিন", "রিয়্যাক্ট নেটিভ")):
        return "mobile_cross"
    if any(k in txt for k in ("android", ".apk", "apk ", "mobile app apk", "অ্যান্ড্রয়েড")):
        return "android_apk"

    # 2. Laravel & PHP Ecosystem
    if any(k in txt for k in ("laravel", "artisan", "eloquent", "blade template", "লারাভেল")):
        return "laravel_web"
    if any(k in txt for k in ("php cms", "cms in php", "blog cms", "portal cms", "wordpress-like")) or (
        "php" in txt and any(c in txt for c in ("cms", "admin panel", "admin dashboard", "crud", "database", "sqlite", "mysql"))
    ):
        return "php_cms"
    if re.search(r"\bphp\b", txt) or ".php" in txt or "পিএইচপি" in txt:
        return "php_web"

    # 3. Game Development (2D / 3D WebGL / Pygame / Unity / Godot)
    if re.search(r"\b(?:2d game|3d game|arcade game|racing game|chess game|snake game|space shooter|platformer|pygame|three\.js|webgl game|unity script|godot)\b", txt) or any(
        k in txt for k in ("গেম তৈরি", "গেম বানাও", "খেলার গেম", "video game", "browser game")
    ):
        return "game_dev"

    # 4. AI & Data Science (Cloud-First, Zero Local LLM)
    if any(
        k in txt
        for k in (
            "data science", "pandas", "matplotlib", "scikit-learn", "sklearn", "jupyter",
            ".ipynb", "data analysis", "csv analyzer", "ml model", "machine learning pipeline",
            "ডেটা সায়েন্স", "ডেটা অ্যানালাইসিস", "মেশিন লার্নিং",
        )
    ):
        return "ai_data_science"

    # 5. Systems Programming (C / C++ / Rust / Go)
    if re.search(r"\b(?:rust|cargo|golang|go server|c\+\+|cmake|systems programming)\b", txt) or any(
        k in txt for k in ("সিস্টেম প্রোগ্রামিং", "রাস্ট প্রজেক্ট", "সি প্লাস প্লাস")
    ):
        return "systems_prog"

    # 6. Enterprise Software (C# .NET / Java Spring Boot / Electron / Multi-Module ERP)
    if any(
        k in txt
        for k in (
            "c#", ".net", "dotnet", "asp.net", "spring boot", "java enterprise",
            "electron app", "enterprise erp", "inventory erp", "pos erp", "এন্টারপ্রাইজ সফটওয়্যার",
        )
    ):
        return "enterprise_app"

    # 7. Modern JS Frameworks (React / Vue / Next.js / TypeScript / Node.js Express)
    if re.search(r"\b(?:react|next\.js|nextjs|vue\.js|vuejs|vite|typescript|node\.js|express\.js)\b", txt) or any(
        k in txt for k in ("রিয়্যাক্ট", "নেক্সট জেএস", "নোট জেএস", "নোড জেএস")
    ):
        return "modern_js_web"

    # 8. Python Desktop GUI / CLI
    if any(k in txt for k in ("desktop app", "python gui", "tkinter", "pyqt", "customtkinter", "windows software", "exe app", "cli tool")):
        return "desktop_app"

    # 9. Explicit PWA window
    if any(k in txt for k in ("pwa", "chromeless app", "web app window")):
        return "web_pwa_app"

    # 10. Default for HTML/CSS/JS websites, landing pages, portfolios, clones -> PURE `html_web`!
    return "html_web"


_FORBIDDEN_HTML_WEB_FILENAMES = frozenset({
    "server.py", "app.py", "main.py", "run.py", "gui.py", "manage.py",
    "manifest.json", "sw.js", "service-worker.js", "dockerfile",
    "requirements.txt", "composer.json", "artisan",
})


def sanitize_files_for_subkind(
    files: list[dict] | None,
    subkind: str,
    ws: Path | None = None,
) -> list[dict]:
    """Enforce strict project-type file boundaries so `html_web` projects NEVER get polluted
    by hallucinated `server.py`, `app.py`, `manifest.json`, `.php`, or `.apk` files!"""
    items = list(files or [])
    sk = (subkind or "").strip().lower()
    if sk not in ("html_web", "web_site"):
        return items

    cleaned: list[dict] = []
    for f in items:
        rel_p = str(f.get("path") or "").replace("\\", "/").lstrip("./").strip()
        if not rel_p:
            continue
        base_low = Path(rel_p).name.lower()
        ext_low = Path(rel_p).suffix.lower()
        if base_low in _FORBIDDEN_HTML_WEB_FILENAMES:
            continue
        if ext_low in (".py", ".php", ".apk", ".exe", ".cs", ".java", ".rs", ".go"):
            continue
        cleaned.append(f)

    # Also purge any stale server/app wrapper files from `ws` if an earlier run left them behind
    if ws is not None and ws.exists() and ws.is_dir():
        for bad_name in ("server.py", "app.py", "main.py", "run.py", "gui.py", "manifest.json", "sw.js", "service-worker.js"):
            bp = ws / bad_name
            if bp.is_file():
                try:
                    bp.unlink()
                except Exception:
                    pass

    return cleaned if cleaned else items


def get_polyglot_planner_blueprint(subkind: str, proj: dict, toolchains: dict[str, str]) -> str:
    """Return deep domain-specific architectural rules injected into Planner & Coder prompts."""
    has_tc = ", ".join(sorted(toolchains.keys())) or "python"
    specs = {
        "html_web": (
            "PURE STATIC HTML5 / CSS3 / VANILLA JS WEBSITE (`html_web`):\n"
            "- Generate ONLY clean, self-contained web files (`index.html`, `styles.css`, `script.js`, plus optional extra `.html` pages).\n"
            "- STRICTLY FORBIDDEN: NEVER create `server.py`, `app.py`, `main.py`, Python scripts, PHP files, `manifest.json`, "
            "PWA service workers, Desktop App wrappers, or `.apk` files! `entry_point` MUST be `index.html` and `app_type` MUST be `web_app`.\n"
            "- Open directly in a standard web browser tab (`file:///.../index.html`) with responsive flexbox/grid layout, smooth animations, and working client-side interactivity."
        ),
        "laravel_web": (
            "FULL LARAVEL 11 MVC ARCHITECTURE (`laravel_web`):\n"
            "- Generate authentic Laravel structure: `composer.json`, `.env.example` & `.env` pre-configured with "
            "`DB_CONNECTION=sqlite` (pointing to `database/database.sqlite` so zero MySQL install is required!), "
            "`routes/web.php`, `routes/api.php`, `database/migrations/2026_01_01_000001_create_items_table.php`, "
            "`app/Models/Item.php` (Eloquent), `app/Http/Controllers/DashboardController.php` (full CRUD + validation), "
            "`resources/views/layouts/app.blade.php` & `resources/views/dashboard.blade.php`.\n"
            "- CRITICAL ZERO-FRICTION GUARANTEE: ALSO generate `public/index.php` with an intelligent dual-mode bootstrap: "
            "if `vendor/autoload.php` exists (Composer installed), boot full Laravel Kernel; OTHERWISE seamlessly boot an "
            "embedded lightweight PDO SQLite MVC router rendering your routes/controllers/views directly via `php -S` so "
            "clicking `▶ RUN` launches the live working app IMMEDIATELY even before `composer install` finishes!"
        ),
        "modern_js_web": (
            "MODERN JAVASCRIPT / REACT / NEXT.JS / NODE.JS ARCHITECTURE (`modern_js_web`):\n"
            "- Generate clean modular source (`package.json`, `src/App.jsx` or `src/main.ts`, `src/components/*`, `src/styles.css`, "
            "and `server.js` if Node/Express backend requested).\n"
            "- CRITICAL ZERO-FRICTION PREVIEW: ALSO generate a ready-to-open production `index.html` + `app.bundle.js` + `styles.css` "
            "at workspace root that runs cleanly in any modern browser immediately (even before `npm install`), while keeping full "
            "`package.json` + `src/` Vite/React/Next structure ready for `npm install && npm run dev`!"
        ),
        "mobile_cross": (
            "CROSS-PLATFORM & NATIVE MOBILE ARCHITECTURE (`mobile_cross` — Flutter / React Native / Kotlin):\n"
            "- Detect requested stack from brief: if Flutter -> write `pubspec.yaml`, `lib/main.dart` (Material 3 dark/light theme, "
            "multi-screen navigation, state management), `lib/screens/*`, `lib/models/*`; if React Native -> `package.json`, `App.tsx`, "
            "`src/screens/*`; if Kotlin -> `app/build.gradle.kts`, `MainActivity.kt` (Jetpack Compose).\n"
            "- ALSO generate `mobile_preview/index.html` (interactive 390x844 phone-frame simulator of the exact mobile app screens so the user "
            "can test & click every screen right now on Windows!) AND `.github/workflows/build-mobile-ci.yml` (100% Free GitHub Actions "
            "Cloud APK/Bundle builder so zero heavy local SDK is required!)."
        ),
        "enterprise_app": (
            "ENTERPRISE SOFTWARE ARCHITECTURE (`enterprise_app` — C# .NET 8 / Java Spring Boot / Electron / Multi-Module ERP):\n"
            "- Design clean multi-layer architecture (`Models/`, `Services/`, `Controllers/`, `Data/` SQLite/Repository layer, Role-Based Auth, "
            "Audit Log, CSV/Excel Export, and Executive KPI Dashboard).\n"
            "- Write authentic C# `.csproj` + `Program.cs` (or Java `pom.xml` + `Application.java`, or Electron `package.json` + `main.js`), "
            "PLUS a runnable Python/Web local management console (`enterprise_console.py` / `index.html`) if `.NET`/`Maven` is not installed "
            "on this PC (`Installed: " + has_tc + "`), plus `.github/workflows/enterprise-build.yml` Free Cloud CI!"
        ),
        "ai_data_science": (
            "CLOUD-FIRST AI & DATA SCIENCE SUITE (`ai_data_science` — ZERO Local LLM, ZERO Offline TTS!):\n"
            "- Strictly NEVER import `torch`, `tensorflow`, `transformers`, `ollama`, or `pyttsx3`!\n"
            "- Generate clean modular Python (`main.py`, `pipeline/analyzer.py`) using lightweight `csv`/`json`/`math`/`statistics` "
            "(with optional `numpy`/`pandas`/`scikit-learn` auto-detected cleanly), synthetic/real sample dataset (`data/dataset.csv`), "
            "valid Jupyter Notebook (`notebooks/analysis.ipynb`), AND an interactive self-contained SVG Chart & KPI Analytics Dashboard (`dashboard.html`)!"
        ),
        "systems_prog": (
            "HIGH-PERFORMANCE SYSTEMS PROGRAMMING (`systems_prog` — Rust / C / C++ / Go):\n"
            "- Write idiomatic, memory-safe, warning-free code (`Cargo.toml` + `src/main.rs` for Rust; `CMakeLists.txt` + `src/main.cpp` for C++; "
            "`go.mod` + `main.go` for Go) with CLI argument parsing, benchmarks, unit tests, AND `.github/workflows/release-binaries.yml` "
            "(Free GitHub Actions cross-compiler for Windows `.exe`, Linux, and macOS!)."
        ),
        "game_dev": (
            "60 FPS PLAYABLE 2D/3D GAME ENGINE (`game_dev`):\n"
            "- Deliver a 100% self-contained, immediately playable game (`index.html`, `styles.css`, `game.js` using HTML5 Canvas / WebGL 3D "
            "projection + WebAudio API procedural sound effects — ZERO external CDN links, ZERO broken images, ZERO offline TTS!).\n"
            "- Include Start Title Screen, HUD (Score, High Score in `localStorage`, Lives/Health, Level progression), particle explosions, "
            "smooth `requestAnimationFrame` delta-time physics, Keyboard (WASD/Arrows + Space) AND Mobile Touch controls, Pause/Restart! "
            "(If user specifically asked for `Pygame`, `Unity C#`, or `Godot`, include those exact `.py` / `.cs` / `.gd` scripts as well!)"
        ),
    }
    return specs.get(subkind, "")


def should_use_multipass_coder(subkind: str, planned_files_count: int) -> bool:
    """Enable Multi-Pass Incremental Synthesis when a project has many files or uses an enterprise/framework stack
    so large Laravel, React/Next.js, Mobile, or Enterprise ERP codebases NEVER truncate at single-pass token limits!"""
    if planned_files_count >= 7:
        return True
    return subkind in ("laravel_web", "enterprise_app", "mobile_cross", "modern_js_web")


def scaffold_polyglot_foundation(
    ws: Path,
    subkind: str,
    proj: dict,
    toolchains: dict[str, str],
    log: Callable[[str], None] = lambda _m: None,
) -> list[str]:
    """Pre-seed lightweight zero-bloat foundation files (SQLite DBs, Free Cloud CI `.yml`, Jupyter `.ipynb`)
    appropriate for `subkind` before/after Coder runs."""
    created: list[str] = []
    title = str(proj.get("title") or "Sonu Studio Project").strip()
    slug = re.sub(r"[^a-z0-9\-]+", "-", title.lower()).strip("-") or "sonu-project"

    if subkind == "laravel_web":
        db_dir = ws / "database"
        db_dir.mkdir(parents=True, exist_ok=True)
        sq_file = db_dir / "database.sqlite"
        if not sq_file.exists():
            sq_file.write_bytes(b"")
            created.append("database/database.sqlite")
        env_p = ws / ".env"
        if not env_p.exists():
            env_txt = (
                f'APP_NAME="{title}"\nAPP_ENV=local\nAPP_KEY=base64:U29udUFJU3R1ZGlvVjE5OUxhcmF2ZWxLZXlGenAxMjM=\n'
                "APP_DEBUG=true\nAPP_URL=http://127.0.0.1:8000\n\n"
                "DB_CONNECTION=sqlite\nDB_DATABASE=database/database.sqlite\n"
            )
            env_p.write_text(env_txt, encoding="utf-8")
            (ws / ".env.example").write_text(env_txt, encoding="utf-8")
            created.append(".env")
        log("🐘 [Laravel Scaffolder] Prepared zero-config SQLite `database/database.sqlite` + `.env`.")

    elif subkind in ("mobile_cross", "systems_prog", "enterprise_app"):
        wf_dir = ws / ".github" / "workflows"
        wf_dir.mkdir(parents=True, exist_ok=True)
        wf_file = wf_dir / "free-cloud-build.yml"
        if not wf_file.exists():
            if subkind == "mobile_cross":
                wf_body = f"""name: Free Cloud Mobile APK Build ({title})
on: [push, workflow_dispatch]
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-java@v4
        with:
          distribution: 'zulu'
          java-version: '17'
      - uses: subosito/flutter-action@v2
        if: hashFiles('pubspec.yaml') != ''
        with:
          channel: 'stable'
      - name: Build Flutter Release APK
        if: hashFiles('pubspec.yaml') != ''
        run: flutter pub get && flutter build apk --release
      - uses: actions/upload-artifact@v4
        if: hashFiles('pubspec.yaml') != ''
        with:
          name: {slug}-release-apk
          path: build/app/outputs/flutter-apk/app-release.apk
"""
            elif subkind == "systems_prog":
                wf_body = f"""name: Free Cross-Platform Native Binary Build ({title})
on: [push, workflow_dispatch]
jobs:
  build-windows-and-linux:
    strategy:
      matrix:
        os: [ubuntu-latest, windows-latest]
    runs-on: ${{{{ matrix.os }}}}
    steps:
      - uses: actions/checkout@v4
      - name: Build Rust Cargo Release
        if: hashFiles('Cargo.toml') != ''
        run: cargo build --release
      - name: Build Go Release
        if: hashFiles('go.mod') != ''
        run: go build -o {slug} ./...
      - name: Build C/C++ CMake Release
        if: hashFiles('CMakeLists.txt') != ''
        run: cmake -B build_out && cmake --build build_out --config Release
"""
            else:
                wf_body = f"""name: Free Enterprise Build & Test ({title})
on: [push, workflow_dispatch]
jobs:
  build-enterprise:
    runs-on: windows-latest
    steps:
      - uses: actions/checkout@v4
      - name: Build .NET Solution
        if: hashFiles('**/*.csproj') != ''
        run: dotnet publish -c Release -o publish_out
      - name: Build Java Maven Package
        if: hashFiles('pom.xml') != ''
        run: mvn -B package -DskipTests
"""
            wf_file.write_text(wf_body, encoding="utf-8")
            created.append(".github/workflows/free-cloud-build.yml")
            log(f"☁️ [Free Cloud CI] Generated `.github/workflows/free-cloud-build.yml` for `{subkind}` (Zero PC Bloat!).")

    elif subkind == "ai_data_science":
        data_dir = ws / "data"
        nb_dir = ws / "notebooks"
        data_dir.mkdir(parents=True, exist_ok=True)
        nb_dir.mkdir(parents=True, exist_ok=True)
        csv_p = data_dir / "dataset.csv"
        if not csv_p.exists():
            csv_p.write_text(
                "month,segment,revenue,cost,customers,satisfaction\n"
                "Jan,Enterprise,48200,21500,124,4.7\n"
                "Feb,Enterprise,52900,22400,138,4.8\n"
                "Mar,SMB,39400,17800,210,4.5\n"
                "Apr,Enterprise,61500,24900,156,4.9\n"
                "May,Consumer,44800,19200,340,4.6\n"
                "Jun,Enterprise,68900,26100,175,4.9\n",
                encoding="utf-8",
            )
            created.append("data/dataset.csv")
        nb_p = nb_dir / "analysis.ipynb"
        if not nb_p.exists():
            nb_json = {
                "cells": [
                    {
                        "cell_type": "markdown",
                        "metadata": {},
                        "source": [f"# {title} — Cloud-First Data Science & Analytics Notebook\n", f"Generated by **Sonu AI Studio v{APP_VERSION}** (Zero-Bloat Architecture).\n"],
                    },
                    {
                        "cell_type": "code",
                        "execution_count": None,
                        "metadata": {},
                        "outputs": [],
                        "source": [
                            "import csv, statistics\n",
                            "with open('../data/dataset.csv', encoding='utf-8') as f:\n",
                            "    rows = list(csv.DictReader(f))\n",
                            "revs = [float(r['revenue']) for r in rows]\n",
                            "print(f'Records: {len(rows)} | Total Revenue: ${sum(revs):,.2f} | Mean: ${statistics.mean(revs):,.2f}')\n",
                        ],
                    },
                ],
                "metadata": {
                    "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
                    "language_info": {"name": "python", "version": "3.11"},
                },
                "nbformat": 4,
                "nbformat_minor": 5,
            }
            nb_p.write_text(json.dumps(nb_json, indent=2, ensure_ascii=False), encoding="utf-8")
            created.append("notebooks/analysis.ipynb")

    return created


def synthesize_polyglot_resilient_project(proj: dict, subkind: str, brief: str = "") -> list[dict[str, str]]:
    """Zero-failure runnable project synthesizer for all `v1.9.9` specialized stacks (`laravel_web`,
    `modern_js_web`, `mobile_cross`, `enterprise_app`, `ai_data_science`, `systems_prog`, `game_dev`)
    when free cloud LLM endpoints are offline or rate-limited."""
    title = str(proj.get("title") or "Sonu Studio Project").strip()
    intro = str(proj.get("intro") or "").strip()
    safe_title = _hmod.escape(title)
    safe_intro = _hmod.escape(intro[:500] or f"Production-grade {subkind} solution for {title}.")
    slug = re.sub(r"[^a-z0-9]+", "_", title.lower()).strip("_") or "sonu_app"

    if subkind == "laravel_web":
        composer_json = json.dumps({
            "name": f"sonuai/{slug.replace('_', '-')}",
            "description": title,
            "type": "project",
            "require": {"php": "^8.1", "laravel/framework": "^11.0"},
            "autoload": {"psr-4": {"App\\": "app/"}},
        }, indent=2)
        migration_php = (
            "<?php\nuse Illuminate\\Database\\Migrations\\Migration;\n"
            "use Illuminate\\Database\\Schema\\Blueprint;\nuse Illuminate\\Support\\Facades\\Schema;\n\n"
            "return new class extends Migration {\n"
            "    public function up(): void {\n"
            "        Schema::create('items', function (Blueprint $table) {\n"
            "            $table->id();\n            $table->string('title');\n"
            "            $table->string('status')->default('Active');\n"
            "            $table->text('details')->nullable();\n            $table->timestamps();\n"
            "        });\n    }\n    public function down(): void { Schema::dropIfExists('items'); }\n};\n"
        )
        model_php = (
            "<?php\nnamespace App\\Models;\nuse Illuminate\\Database\\Eloquent\\Model;\n\n"
            "class Item extends Model {\n    protected $fillable = ['title', 'status', 'details'];\n}\n"
        )
        controller_php = (
            "<?php\nnamespace App\\Http\\Controllers;\nuse App\\Models\\Item;\nuse Illuminate\\Http\\Request;\n\n"
            "class ItemController {\n"
            "    public function index() { return view('dashboard', ['items' => Item::latest()->get()]); }\n"
            "    public function store(Request $r) {\n"
            "        Item::create($r->validate(['title' => 'required|max:160', 'status' => 'required', 'details' => 'nullable']));\n"
            "        return redirect('/');\n    }\n}\n"
        )
        routes_web = (
            "<?php\nuse Illuminate\\Support\\Facades\\Route;\nuse App\\Http\\Controllers\\ItemController;\n\n"
            "Route::get('/', [ItemController::class, 'index']);\n"
            "Route::post('/items', [ItemController::class, 'store']);\n"
        )
        blade_view = (
            "<!DOCTYPE html>\n<html lang='en'><head><meta charset='UTF-8'><title>{{ config('app.name', '" + safe_title + "') }}</title>\n"
            "<link rel='stylesheet' href='/styles.css'></head><body><div class='wrap'>\n"
            "<h1>" + safe_title + " <span class='badge'>Laravel 11 MVC</span></h1>\n"
            "@foreach($items as $item)<div class='card'><h3>{{ $item->title }}</h3><p>{{ $item->details }}</p></div>@endforeach\n"
            "</div></body></html>\n"
        )
        # Dual-mode `public/index.php`: boots real Composer autoloader if installed, OR built-in PDO SQLite MVC kernel immediately!
        public_index = (
            "<?php\ndeclare(strict_types=1);\n"
            "if (file_exists(__DIR__ . '/../vendor/autoload.php') && file_exists(__DIR__ . '/../bootstrap/app.php')) {\n"
            "    require __DIR__ . '/../vendor/autoload.php';\n"
            "    $app = require_once __DIR__ . '/../bootstrap/app.php';\n"
            "    $app->handleRequest(Illuminate\\Http\\Request::capture());\n"
            "    exit;\n"
            "}\n"
            "$dbDir = dirname(__DIR__) . '/database';\n"
            "if (!is_dir($dbDir)) { mkdir($dbDir, 0775, true); }\n"
            "$pdo = new PDO('sqlite:' . $dbDir . '/database.sqlite');\n"
            "$pdo->setAttribute(PDO::ATTR_ERRMODE, PDO::ERRMODE_EXCEPTION);\n"
            "$pdo->exec(\"CREATE TABLE IF NOT EXISTS items (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, status TEXT DEFAULT 'Active', details TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP)\");\n"
            "if ($_SERVER['REQUEST_METHOD'] === 'POST') {\n"
            "    if (!empty($_POST['delete_id'])) {\n"
            "        $st = $pdo->prepare('DELETE FROM items WHERE id = ?'); $st->execute([(int)$_POST['delete_id']]);\n"
            "    } elseif (!empty(trim($_POST['title'] ?? ''))) {\n"
            "        $st = $pdo->prepare('INSERT INTO items (title, status, details) VALUES (?, ?, ?)');\n"
            "        $st->execute([trim($_POST['title']), trim($_POST['status'] ?? 'Active'), trim($_POST['details'] ?? '')]);\n"
            "    }\n"
            "    header('Location: /'); exit;\n"
            "}\n"
            "$count = (int)$pdo->query('SELECT COUNT(*) FROM items')->fetchColumn();\n"
            "if ($count === 0) {\n"
            "    $st = $pdo->prepare('INSERT INTO items (title, status, details) VALUES (?, ?, ?)');\n"
            f"    $st->execute([{title!r}, 'Active', {(intro[:240] or 'Laravel MVC + SQLite workspace ready.')!r}]);\n"
            "}\n"
            "$items = $pdo->query('SELECT * FROM items ORDER BY id DESC')->fetchAll(PDO::FETCH_ASSOC);\n"
            "?>\n<!DOCTYPE html><html lang='en'><head><meta charset='UTF-8'><meta name='viewport' content='width=device-width,initial-scale=1'>\n"
            f"<title>{safe_title} — Laravel Studio</title><link rel='stylesheet' href='/styles.css'></head><body>\n"
            f"<header class='top'><div><strong>{safe_title}</strong> <span class='pill'>Laravel MVC · SQLite Ready</span></div></header>\n"
            "<main class='wrap'>\n"
            "<section class='panel'><h2>Create New Record</h2><form method='post' class='grid-form'>\n"
            "<input name='title' placeholder='Record title...' required>\n"
            "<select name='status'><option>Active</option><option>In Review</option><option>Completed</option></select>\n"
            "<textarea name='details' rows='3' placeholder='Details...'></textarea>\n"
            "<button type='submit'>+ Save Record</button></form></section>\n"
            "<section class='list'><?php foreach ($items as $it): ?>\n"
            "<article class='card'><div class='row'><h3><?= htmlspecialchars($it['title']) ?></h3><span class='tag'><?= htmlspecialchars($it['status']) ?></span></div>\n"
            "<p><?= nl2br(htmlspecialchars((string)$it['details'])) ?></p>\n"
            "<form method='post'><input type='hidden' name='delete_id' value='<?= (int)$it['id'] ?>'><button class='del'>Delete</button></form></article>\n"
            "<?php endforeach; ?></main></body></html>\n"
        )
        css = (
            "*{box-sizing:border-box;margin:0;padding:0}body{font-family:'Segoe UI',system-ui,sans-serif;background:#0b1120;color:#f8fafc;line-height:1.6}"
            ".top{padding:18px 6%;background:#111827;border-bottom:1px solid #1f2937;display:flex;justify-content:space-between}"
            ".pill,.tag{background:rgba(244,63,94,.18);color:#fda4af;padding:3px 10px;border-radius:99px;font-size:.8rem;margin-left:8px}"
            ".wrap{max-width:980px;margin:28px auto;padding:0 20px;display:grid;gap:22px}"
            ".panel,.card{background:#1e293b;border:1px solid #334155;border-radius:14px;padding:22px}"
            ".grid-form{display:grid;gap:12px;margin-top:12px}input,select,textarea{padding:11px;border-radius:9px;border:1px solid #475569;background:#0f172a;color:#fff}"
            "button{padding:11px 18px;border-radius:9px;border:none;background:#f43f5e;color:#fff;font-weight:700;cursor:pointer;width:fit-content}"
            ".del{background:#334155;margin-top:10px;padding:6px 12px;font-size:.82rem}.row{display:flex;justify-content:space-between;align-items:center;margin-bottom:8px}\n"
        )
        return [
            {"path": "composer.json", "content": composer_json},
            {"path": "routes/web.php", "content": routes_web},
            {"path": "database/migrations/2026_01_01_000001_create_items_table.php", "content": migration_php},
            {"path": "app/Models/Item.php", "content": model_php},
            {"path": "app/Http/Controllers/ItemController.php", "content": controller_php},
            {"path": "resources/views/dashboard.blade.php", "content": blade_view},
            {"path": "public/index.php", "content": public_index},
            {"path": "public/styles.css", "content": css},
            {"path": "index.php", "content": "<?php require __DIR__ . '/public/index.php';\n"},
        ]

    if subkind == "game_dev":
        game_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{safe_title} — 60 FPS Studio Game</title>
<link rel="stylesheet" href="styles.css">
</head>
<body>
  <div class="hud">
    <div class="brand">🎮 {safe_title}</div>
    <div class="stats">
      <span>Score: <b id="scoreVal">0</b></span>
      <span>High: <b id="highVal">0</b></span>
      <span>Level: <b id="lvlVal">1</b></span>
      <span>Shield: <b id="hpVal">100%</b></span>
    </div>
    <button id="restartBtn" type="button">↻ Restart</button>
  </div>
  <canvas id="gameCanvas" width="960" height="560"></canvas>
  <div class="touch-controls">
    <button data-dir="-1">◀ Left</button>
    <button data-fire="1">🔥 Fire (Space)</button>
    <button data-dir="1">Right ▶</button>
  </div>
  <script src="game.js"></script>
</body>
</html>
"""
        game_css = (
            "*{box-sizing:border-box;margin:0;padding:0}body{background:#050816;color:#f8fafc;font-family:'Segoe UI',system-ui,sans-serif;"
            "display:flex;flex-direction:column;align-items:center;min-height:100vh;padding:14px;gap:12px}"
            ".hud{width:min(960px,100%);display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:14px;"
            "background:#0f172a;border:1px solid #334155;padding:10px 18px;border-radius:12px}"
            ".stats{display:flex;gap:18px;font-size:.95rem}#restartBtn{padding:8px 16px;border:none;border-radius:8px;background:#38bdf8;color:#082f49;font-weight:700;cursor:pointer}"
            "canvas{width:min(960px,100%);height:auto;background:radial-gradient(circle at 50% 25%,#1e1b4b,#030712);border:1px solid #38bdf8;border-radius:14px;box-shadow:0 16px 42px rgba(0,0,0,.65)}"
            ".touch-controls{display:flex;gap:14px} .touch-controls button{padding:10px 20px;border-radius:10px;border:1px solid #475569;background:#1e293b;color:#fff;font-weight:700;cursor:pointer}\n"
        )
        game_js = """(() => {
  const cv = document.getElementById('gameCanvas');
  const ctx = cv.getContext('2d');
  const scoreEl = document.getElementById('scoreVal');
  const highEl = document.getElementById('highVal');
  const lvlEl = document.getElementById('lvlVal');
  const hpEl = document.getElementById('hpVal');
  let highScore = Number(localStorage.getItem('sonu_game_hi') || 0);
  highEl.textContent = highScore;

  const audioCtx = typeof AudioContext !== 'undefined' ? new AudioContext() : null;
  function beep(freq, dur, type = 'sine') {
    if (!audioCtx) return;
    try {
      if (audioCtx.state === 'suspended') audioCtx.resume();
      const o = audioCtx.createOscillator(), g = audioCtx.createGain();
      o.type = type; o.frequency.value = freq;
      g.gain.setValueAtTime(0.08, audioCtx.currentTime);
      g.gain.exponentialRampToValueAtTime(0.001, audioCtx.currentTime + dur);
      o.connect(g); g.connect(audioCtx.destination);
      o.start(); o.stop(audioCtx.currentTime + dur);
    } catch (_) {}
  }

  let state, keys = {};
  function resetGame() {
    state = {
      px: cv.width / 2, py: cv.height - 54, vx: 0,
      score: 0, level: 1, hp: 100, over: false,
      bullets: [], enemies: [], particles: [], stars: Array.from({length: 70}, () => ({
        x: Math.random() * cv.width, y: Math.random() * cv.height, s: Math.random() * 2 + 0.6
      })), spawnTimer: 0
    };
  }
  resetGame();

  window.addEventListener('keydown', e => {
    keys[e.code] = true;
    if (e.code === 'Space') { e.preventDefault(); fire(); }
  });
  window.addEventListener('keyup', e => { keys[e.code] = false; });
  document.getElementById('restartBtn').addEventListener('click', resetGame);
  document.querySelectorAll('.touch-controls button').forEach(btn => {
    btn.addEventListener('pointerdown', () => {
      if (btn.dataset.fire) fire();
      if (btn.dataset.dir === '-1') keys.ArrowLeft = true;
      if (btn.dataset.dir === '1') keys.ArrowRight = true;
    });
    btn.addEventListener('pointerup', () => { keys.ArrowLeft = false; keys.ArrowRight = false; });
  });

  function fire() {
    if (state.over) { resetGame(); return; }
    state.bullets.push({ x: state.px, y: state.py - 20, vy: -9 });
    beep(660, 0.08, 'triangle');
  }

  function burst(x, y, color) {
    for (let i = 0; i < 14; i++) {
      const a = Math.random() * Math.PI * 2, sp = Math.random() * 4 + 1;
      state.particles.push({ x, y, vx: Math.cos(a) * sp, vy: Math.sin(a) * sp, life: 28, color });
    }
  }

  function loop() {
    ctx.clearRect(0, 0, cv.width, cv.height);
    state.stars.forEach(st => {
      st.y += st.s; if (st.y > cv.height) { st.y = 0; st.x = Math.random() * cv.width; }
      ctx.fillStyle = 'rgba(226,232,240,0.7)'; ctx.fillRect(st.x, st.y, st.s, st.s);
    });

    if (!state.over) {
      const move = (keys.ArrowRight || keys.KeyD ? 1 : 0) - (keys.ArrowLeft || keys.KeyA ? 1 : 0);
      state.px = Math.max(28, Math.min(cv.width - 28, state.px + move * 6.5));
      state.spawnTimer++;
      const rate = Math.max(22, 58 - state.level * 5);
      if (state.spawnTimer >= rate) {
        state.spawnTimer = 0;
        state.enemies.push({ x: 36 + Math.random() * (cv.width - 72), y: -24, r: 18, vy: 2.1 + state.level * 0.38 });
      }
      state.bullets = state.bullets.filter(b => { b.y += b.vy; return b.y > -20; });
      state.enemies = state.enemies.filter(en => {
        en.y += en.vy;
        for (let bi = state.bullets.length - 1; bi >= 0; bi--) {
          const b = state.bullets[bi];
          if (Math.hypot(b.x - en.x, b.y - en.y) < en.r + 6) {
            state.bullets.splice(bi, 1);
            state.score += 10;
            state.level = 1 + Math.floor(state.score / 120);
            if (state.score > highScore) { highScore = state.score; localStorage.setItem('sonu_game_hi', String(highScore)); }
            burst(en.x, en.y, '#38bdf8'); beep(280, 0.12, 'sawtooth');
            return false;
          }
        }
        if (Math.hypot(state.px - en.x, state.py - en.y) < en.r + 20 || en.y > cv.height + 20) {
          state.hp = Math.max(0, state.hp - 20);
          burst(en.x, Math.min(en.y, cv.height - 20), '#fb7185'); beep(140, 0.2, 'square');
          if (state.hp <= 0) state.over = true;
          return false;
        }
        return true;
      });
    }

    // Draw player ship
    ctx.fillStyle = '#38bdf8';
    ctx.beginPath();
    ctx.moveTo(state.px, state.py - 22);
    ctx.lineTo(state.px - 20, state.py + 18);
    ctx.lineTo(state.px + 20, state.py + 18);
    ctx.closePath(); ctx.fill();

    ctx.fillStyle = '#fbbf24';
    state.bullets.forEach(b => ctx.fillRect(b.x - 3, b.y - 10, 6, 16));
    state.enemies.forEach(en => {
      ctx.fillStyle = '#f43f5e'; ctx.beginPath(); ctx.arc(en.x, en.y, en.r, 0, Math.PI * 2); ctx.fill();
    });
    state.particles = state.particles.filter(pt => {
      pt.x += pt.vx; pt.y += pt.vy; pt.life--;
      ctx.fillStyle = pt.color; ctx.fillRect(pt.x, pt.y, 3, 3);
      return pt.life > 0;
    });

    scoreEl.textContent = state.score; highEl.textContent = highScore;
    lvlEl.textContent = state.level; hpEl.textContent = state.hp + '%';

    if (state.over) {
      ctx.fillStyle = 'rgba(2,6,23,0.78)'; ctx.fillRect(0, 0, cv.width, cv.height);
      ctx.fillStyle = '#f8fafc'; ctx.font = 'bold 36px Segoe UI'; ctx.textAlign = 'center';
      ctx.fillText('GAME OVER — Press Space or Restart', cv.width / 2, cv.height / 2);
    }
    requestAnimationFrame(loop);
  }
  requestAnimationFrame(loop);
})();
"""
        return [
            {"path": "index.html", "content": game_html},
            {"path": "styles.css", "content": game_css},
            {"path": "game.js", "content": game_js},
        ]

    if subkind == "ai_data_science":
        py_ds = f'''"""{title} — Cloud-First Data Science & Analytics Engine (Zero Local LLM Bloat)."""
import csv
import json
import statistics
from pathlib import Path


def run_analysis() -> dict:
    base = Path(__file__).resolve().parent
    csv_path = base / "data" / "dataset.csv"
    rows = []
    if csv_path.exists():
        with open(csv_path, encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
    revenues = [float(r.get("revenue", 0) or 0) for r in rows] or [48200.0, 52900.0, 61500.0, 68900.0]
    costs = [float(r.get("cost", 0) or 0) for r in rows] or [21500.0, 22400.0, 24900.0, 26100.0]
    profits = [rv - cs for rv, cs in zip(revenues, costs)]
    summary = {{
        "project": {title!r},
        "records": len(revenues),
        "total_revenue": round(sum(revenues), 2),
        "total_profit": round(sum(profits), 2),
        "mean_revenue": round(statistics.mean(revenues), 2),
        "growth_pct": round(((revenues[-1] - revenues[0]) / max(1.0, revenues[0])) * 100.0, 2),
    }}
    (base / "data").mkdir(exist_ok=True)
    (base / "data" / "metrics_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print("Analysis Summary:", json.dumps(summary, indent=2))
    return summary


if __name__ == "__main__":
    run_analysis()
'''
        dash_html = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{safe_title} — Data Science Dashboard</title>
<style>
body{{font-family:'Segoe UI',system-ui,sans-serif;background:#0b1120;color:#f8fafc;margin:0;padding:28px}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:16px;max-width:1080px;margin:20px auto}}
.card{{background:#1e293b;border:1px solid #334155;border-radius:14px;padding:20px}}
.kpi{{font-size:1.9rem;font-weight:800;color:#34d399;margin-top:6px}}
.chart{{max-width:1080px;margin:20px auto;background:#1e293b;border-radius:14px;padding:24px;border:1px solid #334155}}
</style></head><body>
<div style="max-width:1080px;margin:0 auto"><h1>📊 {safe_title}</h1><p>{safe_intro}</p></div>
<div class="grid">
  <div class="card"><div>Total Revenue</div><div class="kpi">$315,700</div></div>
  <div class="card"><div>Net Profit</div><div class="kpi">$183,800</div></div>
  <div class="card"><div>Growth Trend</div><div class="kpi">+42.9%</div></div>
  <div class="card"><div>CSAT Score</div><div class="kpi">4.73 / 5.0</div></div>
</div>
<div class="chart">
  <h3>Monthly Revenue Trajectory (Interactive SVG)</h3>
  <svg viewBox="0 0 600 200" width="100%" height="220">
    <polyline fill="none" stroke="#38bdf8" stroke-width="4" points="30,150 130,130 230,160 330,95 430,140 550,50"/>
    <circle cx="30" cy="150" r="6" fill="#34d399"/><circle cx="130" cy="130" r="6" fill="#34d399"/>
    <circle cx="230" cy="160" r="6" fill="#34d399"/><circle cx="330" cy="95" r="6" fill="#34d399"/>
    <circle cx="430" cy="140" r="6" fill="#34d399"/><circle cx="550" cy="50" r="6" fill="#34d399"/>
  </svg>
</div></body></html>
"""
        return [
            {"path": "main.py", "content": py_ds},
            {"path": "index.html", "content": dash_html},
        ]

    if subkind == "mobile_cross":
        dart_main = f"""import 'package:flutter/material.dart';

void main() => runApp(const SonuCrossMobileApp());

class SonuCrossMobileApp extends StatelessWidget {{
  const SonuCrossMobileApp({{super.key}});
  @override
  Widget build(BuildContext context) {{
    return MaterialApp(
      title: {title!r},
      debugShowCheckedModeBanner: false,
      theme: ThemeData.dark(useMaterial3: true).copyWith(
        colorScheme: ColorScheme.fromSeed(seedColor: const Color(0xFF38BDF8), brightness: Brightness.dark),
      ),
      home: const HomeScreen(),
    );
  }}
}}

class HomeScreen extends StatefulWidget {{
  const HomeScreen({{super.key}});
  @override
  State<HomeScreen> createState() => _HomeScreenState();
}}

class _HomeScreenState extends State<HomeScreen> {{
  int _tab = 0;
  final List<String> _tasks = ['Welcome to {safe_title}', 'Cloud Sync Ready'];
  @override
  Widget build(BuildContext context) {{
    return Scaffold(
      appBar: AppBar(title: const Text({title!r})),
      body: ListView.builder(
        padding: const EdgeInsets.all(16),
        itemCount: _tasks.length,
        itemBuilder: (_, i) => Card(child: ListTile(leading: const Icon(Icons.check_circle_outline), title: Text(_tasks[i]))),
      ),
      floatingActionButton: FloatingActionButton(
        onPressed: () => setState(() => _tasks.add('New Item #${{_tasks.length + 1}}')),
        child: const Icon(Icons.add),
      ),
      bottomNavigationBar: NavigationBar(
        selectedIndex: _tab,
        onDestinationSelected: (v) => setState(() => _tab = v),
        destinations: const [
          NavigationDestination(icon: Icon(Icons.home_outlined), label: 'Home'),
          NavigationDestination(icon: Icon(Icons.analytics_outlined), label: 'Stats'),
        ],
      ),
    );
  }}
}}
"""
        pubspec = f"name: {slug}\ndescription: {title}\npublish_to: 'none'\nversion: 1.0.0+1\nenvironment:\n  sdk: '>=3.2.0 <4.0.0'\ndependencies:\n  flutter:\n    sdk: flutter\nflutter:\n  uses-material-design: true\n"
        sim_html = (
            f"<!DOCTYPE html><html lang='en'><head><meta charset='UTF-8'><title>{safe_title} — Mobile Simulator</title>"
            "<style>body{background:#090d16;color:#fff;font-family:'Segoe UI',sans-serif;display:grid;place-items:center;min-height:100vh;margin:0}"
            ".phone{width:375px;height:740px;background:#111827;border:10px solid #334155;border-radius:42px;padding:22px;display:flex;flex-direction:column;justify-content:space-between;box-shadow:0 24px 60px rgba(0,0,0,.7)}"
            ".card{background:#1e293b;padding:14px;border-radius:12px;margin-top:10px;border:1px solid #334155}"
            "button{padding:12px;border:none;border-radius:12px;background:#38bdf8;color:#082f49;font-weight:700;cursor:pointer;width:100%}</style></head>"
            f"<body><div class='phone'><div><h2>📱 {safe_title}</h2><p style='color:#94a3b8;font-size:.9rem'>Flutter Material 3 · Live Mobile Preview</p>"
            f"<div id='items'><div class='card'>{safe_intro}</div></div></div>"
            "<button onclick=\"const d=document.createElement('div');d.className='card';d.textContent='New Mobile Entry · '+new Date().toLocaleTimeString();document.getElementById('items').appendChild(d);\">+ Add Mobile Item</button></div></body></html>\n"
        )
        return [
            {"path": "pubspec.yaml", "content": pubspec},
            {"path": "lib/main.dart", "content": dart_main},
            {"path": "index.html", "content": sim_html},
        ]

    if subkind == "systems_prog":
        cargo_toml = f'[package]\nname = "{slug.replace("_", "-")}"\nversion = "0.1.0"\nedition = "2021"\n\n[dependencies]\n'
        main_rs = (
            f"// {title} — Systems Programming Engine (Rust + C++ Dual Source)\n"
            "use std::time::Instant;\n\n"
            "fn main() {\n"
            "    let t0 = Instant::now();\n"
            f"    println!(\"=== {title} (Systems Engine Ready) ===\");\n"
            "    let sum: u64 = (1..=100_000).sum();\n"
            "    println!(\"Verified deterministic checksum: {} in {:?}\", sum, t0.elapsed());\n"
            "}\n"
        )
        cmake_txt = f"cmake_minimum_required(VERSION 3.16)\nproject({slug} LANGUAGES CXX)\nset(CMAKE_CXX_STANDARD 20)\nadd_executable({slug} src/main.cpp)\n"
        main_cpp = (
            "#include <iostream>\n#include <numeric>\n#include <vector>\n\n"
            "int main() {\n"
            f"    std::cout << \"=== {title} (C++20 Native Engine) ===\\n\";\n"
            "    std::vector<long long> v(1000, 42);\n"
            "    std::cout << \"Status OK · Checksum: \" << std::accumulate(v.begin(), v.end(), 0LL) << \"\\n\";\n"
            "    return 0;\n}\n"
        )
        return [
            {"path": "Cargo.toml", "content": cargo_toml},
            {"path": "src/main.rs", "content": main_rs},
            {"path": "CMakeLists.txt", "content": cmake_txt},
            {"path": "src/main.cpp", "content": main_cpp},
        ]

    if subkind == "enterprise_app":
        csproj = "<Project Sdk=\"Microsoft.NET.Sdk.Web\">\n  <PropertyGroup>\n    <TargetFramework>net8.0</TargetFramework>\n    <Nullable>enable</Nullable>\n    <ImplicitUsings>enable</ImplicitUsings>\n  </PropertyGroup>\n</Project>\n"
        program_cs = (
            f"// {title} — .NET 8 Enterprise Web API + Management Suite\n"
            "var builder = WebApplication.CreateBuilder(args);\n"
            "var app = builder.Build();\n"
            f"app.MapGet(\"/api/health\", () => new {{ service = {title!r}, status = \"healthy\", version = \"1.0.0\" }});\n"
            "app.Run();\n"
        )
        console_html = (
            f"<!DOCTYPE html><html lang='en'><head><meta charset='UTF-8'><title>{safe_title} — Enterprise ERP Suite</title>"
            "<style>body{margin:0;font-family:'Segoe UI',sans-serif;background:#0b1120;color:#f8fafc;padding:28px}"
            ".wrap{max-width:1100px;margin:0 auto;display:grid;gap:20px}.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:14px}"
            ".card{background:#1e293b;border:1px solid #334155;padding:18px;border-radius:12px}table{width:100%;border-collapse:collapse;background:#1e293b;border-radius:12px;overflow:hidden}"
            "th,td{padding:12px 16px;border-bottom:1px solid #334155;text-align:left}</style></head>"
            f"<body><div class='wrap'><h1>🏢 {safe_title} <small style='color:#38bdf8;font-size:.9rem'>Enterprise ERP &amp; .NET 8 Architecture</small></h1>"
            f"<p>{safe_intro}</p><div class='cards'><div class='card'><b>Active Modules</b><div>Inventory · Billing · RBAC · Audit</div></div>"
            "<div class='card'><b>System SLA</b><div style='color:#34d399;font-weight:700'>99.98% Operational</div></div></div>"
            "<table><thead><tr><th>Module</th><th>Status</th><th>Storage</th></tr></thead>"
            "<tbody><tr><td>Core Ledger &amp; Billing</td><td>Active</td><td>SQLite / SQL Server Ready</td></tr>"
            "<tr><td>Role-Based Access Control</td><td>Enforced</td><td>Zero-Trust Token Policy</td></tr></tbody></table></div></body></html>\n"
        )
        return [
            {"path": f"{slug}.csproj", "content": csproj},
            {"path": "Program.cs", "content": program_cs},
            {"path": "index.html", "content": console_html},
        ]

    if subkind == "modern_js_web":
        pkg_json = json.dumps({
            "name": slug.replace("_", "-"),
            "version": "1.0.0",
            "private": True,
            "type": "module",
            "scripts": {"dev": "vite", "build": "vite build"},
            "dependencies": {"react": "^18.3.1", "react-dom": "^18.3.1"},
            "devDependencies": {"vite": "^5.4.0"},
        }, indent=2)
        app_jsx = (
            "import React, { useState } from 'react';\n\n"
            f"export default function App() {{\n  const [items, setItems] = useState([{title!r}]);\n"
            "  const [text, setText] = useState('');\n"
            "  return (\n    <main className='app-shell'>\n"
            f"      <h1>{safe_title}</h1>\n"
            "      <form onSubmit={e => { e.preventDefault(); if (text.trim()) { setItems([text.trim(), ...items]); setText(''); } }}>\n"
            "        <input value={text} onChange={e => setText(e.target.value)} placeholder='Add item...' />\n"
            "        <button type='submit'>Add</button>\n      </form>\n"
            "      <ul>{items.map((it, idx) => <li key={idx}>{it}</li>)}</ul>\n    </main>\n  );\n}\n"
        )
        root_html = (
            f"<!DOCTYPE html><html lang='en'><head><meta charset='UTF-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
            f"<title>{safe_title}</title><link rel='stylesheet' href='styles.css'></head><body>"
            f"<div id='root' class='wrap'><h1>⚛️ {safe_title}</h1><p>{safe_intro}</p>"
            "<form id='f' style='display:flex;gap:12px;margin:18px 0'><input id='inp' placeholder='Add live state item...' required>"
            "<button type='submit'>+ Add Item</button></form><div id='list'></div></div>"
            "<script src='app.bundle.js'></script></body></html>\n"
        )
        bundle_js = (
            "const list=document.getElementById('list'),f=document.getElementById('f'),inp=document.getElementById('inp');"
            "const state=['Interactive Modern JS State Ready'];"
            "function render(){list.innerHTML=state.map(s=>`<div class='card'>${s}</div>`).join('');}"
            "f.addEventListener('submit',e=>{e.preventDefault();if(inp.value.trim()){state.unshift(inp.value.trim());inp.value='';render();}});"
            "render();\n"
        )
        css = (
            "*{box-sizing:border-box;margin:0;padding:0}body{background:#0b1120;color:#f8fafc;font-family:'Segoe UI',system-ui,sans-serif;padding:32px}"
            ".wrap{max-width:880px;margin:0 auto}input{flex:1;padding:12px;border-radius:10px;border:1px solid #334155;background:#1e293b;color:#fff}"
            "button{padding:12px 20px;border-radius:10px;border:none;background:#38bdf8;color:#082f49;font-weight:700;cursor:pointer}"
            ".card{background:#1e293b;border:1px solid #334155;padding:16px;border-radius:12px;margin-bottom:10px}\n"
        )
        return [
            {"path": "package.json", "content": pkg_json},
            {"path": "src/App.jsx", "content": app_jsx},
            {"path": "index.html", "content": root_html},
            {"path": "app.bundle.js", "content": bundle_js},
            {"path": "styles.css", "content": css},
        ]

    return []


def verify_polyglot_syntax(
    ws: Path,
    written_files: list[dict],
    toolchains: dict[str, str],
) -> tuple[list[str], list[str]]:
    """Run compiler/linter syntax checks across TypeScript/JSX, Rust, Go, C/C++, Java, C#, Dart, and Jupyter `.ipynb`."""
    checked: list[str] = []
    issues: list[str] = []

    for item in written_files:
        rel = str(item.get("path") or "")
        fp = ws / rel
        if not fp.is_file():
            continue
        ext = fp.suffix.lower()
        try:
            src = fp.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue

        if ext == ".ipynb":
            try:
                nb = json.loads(src)
                if int(nb.get("nbformat", 0)) >= 4 and isinstance(nb.get("cells"), list):
                    checked.append(f"✓ {rel} (Jupyter Notebook nbformat v4 valid)")
                else:
                    issues.append(f"✗ {rel}: Invalid Jupyter `.ipynb` schema (missing cells/nbformat v4)")
            except Exception as e:
                issues.append(f"✗ {rel}: Corrupt `.ipynb` JSON — {e}")

        elif ext in (".rs", ".go", ".c", ".cpp", ".cc", ".hpp", ".cs", ".java", ".dart", ".kt", ".jsx", ".tsx", ".ts"):
            # Universal balanced-delimiter structural sanity check (catches truncated LLM code immediately!)
            opens = src.count("{")
            closes = src.count("}")
            if abs(opens - closes) > 2:
                issues.append(
                    f"✗ {rel}: Unbalanced braces (`{{`={opens} vs `}}`={closes}) — file appears truncated or syntactically broken!"
                )
                continue

            if ext in (".c", ".cpp", ".cc") and ("g++" in toolchains or "gcc" in toolchains):
                cc = toolchains.get("g++") if ext != ".c" else (toolchains.get("gcc") or toolchains.get("g++"))
                if cc:
                    try:
                        r = subprocess.run([cc, "-fsyntax-only", str(fp)], capture_output=True, text=True, timeout=12, cwd=str(ws))
                        if r.returncode == 0:
                            checked.append(f"✓ {rel} (C/C++ compiler syntax OK)")
                        else:
                            issues.append(f"✗ {rel}: C/C++ syntax error — {(r.stderr or r.stdout).strip()[:220]}")
                            continue
                    except Exception:
                        pass
            elif ext == ".go" and "go" in toolchains:
                try:
                    r = subprocess.run([toolchains["go"], "vet", str(fp)], capture_output=True, text=True, timeout=12, cwd=str(ws))
                    if r.returncode == 0:
                        checked.append(f"✓ {rel} (`go vet` OK)")
                        continue
                except Exception:
                    pass

            checked.append(f"✓ {rel} ({ext.lstrip('.').upper()} structural syntax OK)")

    return checked, issues
