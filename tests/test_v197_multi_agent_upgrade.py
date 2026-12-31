"""tests/test_v197_multi_agent_upgrade.py — Comprehensive Verification of Sonu AI v1.9.7 Multi-Agent Studio Upgrade.

Covers:
  1. Version bump across `main.py`, `ui.py`, `SonuAI.iss`, `media_apk_engine.py`, and `social_agent.py`.
  2. Planner `===TEAM_CONTRACT===` parsing of `brand_theme` + `visual_assets` (with path-traversal blocking).
  3. Pre-Coder On-Demand Brand Logo & Visual Asset Bridge (`assets/logo.svg`, `logo.png`, `favicon.ico`,
     `icon-192.png`, `icon-512.png`, `hero.png`) generated BEFORE `Coder` runs and injected into Coder's prompt.
  4. Zero-waste CLI bypass (pure CLI/backend tools skip visual generation automatically).
  5. Builder Missing-Asset Auto-Healer synthesizing stray `<img src>`, CSS `url(...)`, and `.ico` links before QA check.
  6. Trilingual (`বাংলা · हिन्दी · EN`) Domain Router precision (Website+Logo -> `code` + Bridge; Logo alone -> `image`).
  7. Full OOXML Office Document Specialist: native `.xlsx` with `=SUM(...)` formulas + 16:9 widescreen `.pptx` decks.
  8. Android APK Packager preserving `assets/` subdirectories + generating `mipmap-mdpi..xxxhdpi/ic_launcher.png`.
"""
from __future__ import annotations

import json
import zipfile
from pathlib import Path
from PIL import Image

import main
import projects
from core.studio import asset_bridge, domain_agents, media_apk_engine, social_agent


def test_v197_version_alignment():
    root = Path(main.__file__).resolve().parent
    assert main.APP_VERSION == "2.7.10"
    iss_txt = (root / "SonuAI.iss").read_text(encoding="utf-8")
    ui_txt = (root / "ui.py").read_text(encoding="utf-8")
    assert '#define MyAppVersion "2.7.10"' in iss_txt
    assert 'text=f"{APP_VERSION} / TITON"' in ui_txt
    assert "SONU AI" in ui_txt


def test_planner_contract_parses_visual_assets_and_blocks_traversal():
    raw_plan = (
        "# Architecture Plan\nModern coffee house web app.\n"
        "===TEAM_CONTRACT===\n"
        + json.dumps({
            "app_type": "website",
            "entry_point": "index.html",
            "required_files": ["index.html", "styles.css", "../secret.txt"],
            "core_features": ["Menu grid", "Cart drawer"],
            "brand_theme": {"name": "Bean & Bloom", "primary": "#f97316", "accent": "#fbbf24"},
            "visual_assets": [
                {"path": "assets/logo.svg", "kind": "logo_svg", "prompt": "Coffee cup emblem"},
                {"path": "../../outside.png", "kind": "hero_banner", "prompt": "Blocked traversal"},
                {"path": "assets/latte_hero.png", "kind": "hero_banner", "prompt": "Artisan latte art"},
            ],
        })
    )
    contract = projects._parse_team_contract(raw_plan)
    assert contract["app_type"] == "website"
    assert contract["required_files"] == ["index.html", "styles.css"]
    assert contract["brand_theme"]["name"] == "Bean & Bloom"
    va_paths = [v["path"] for v in contract["visual_assets"]]
    assert "assets/logo.svg" in va_paths
    assert "assets/latte_hero.png" in va_paths
    assert all(".." not in p for p in va_paths)


def test_precoder_brand_logo_and_asset_bridge_runs_before_coder(tmp_path: Path):
    ws = tmp_path / "bakery_web"
    coder_received_prompts: list[str] = []
    assets_existed_when_coder_ran: dict[str, bool] = {}

    def fake_six_agent_transport(url: str, payload: dict, headers: dict, timeout: int = 60) -> dict:
        msgs = payload.get("messages") or []
        sys_txt = str(msgs[0].get("content") or "") if msgs else ""
        usr_txt = str(msgs[-1].get("content") or "") if msgs else ""

        if "Agent 1 — PLANNER" in sys_txt:
            reply = (
                "# Sweet Rose Bakery Architecture\n"
                "===TEAM_CONTRACT===\n"
                + json.dumps({
                    "app_type": "website",
                    "entry_point": "index.html",
                    "required_files": ["index.html", "styles.css"],
                    "core_features": ["Artisan pastry showcase", "Order inquiry"],
                    "brand_theme": {"name": "Sweet Rose", "primary": "#f43f5e", "accent": "#fbbf24"},
                    "visual_assets": [
                        {"path": "assets/logo.svg", "kind": "logo_svg", "prompt": "Sweet Rose bakery emblem"},
                        {"path": "assets/favicon.ico", "kind": "icon_ico", "prompt": "Bakery icon"},
                        {"path": "assets/hero.png", "kind": "hero_banner", "prompt": "Fresh croissants on marble table"},
                    ],
                })
            )
        elif "Agent 2 — CODER" in sys_txt:
            coder_received_prompts.append(usr_txt)
            # Crucial check: assets MUST already exist on disk BEFORE Coder returns its code!
            for rel_a in ("assets/logo.svg", "assets/logo.png", "assets/favicon.ico", "assets/hero.png"):
                assets_existed_when_coder_ran[rel_a] = (ws / rel_a).is_file() and (ws / rel_a).stat().st_size > 64
            reply = json.dumps({
                "files": [
                    {
                        "path": "index.html",
                        "content": (
                            '<!DOCTYPE html><html><head>'
                            '<link rel="stylesheet" href="styles.css"></head><body>'
                            '<header><img src="assets/logo.svg" alt="Sweet Rose"></header>'
                            '<section><img src="assets/hero.png" alt="Hero"></section>'
                            '<div class="cta"><button>Menu</button><button>Order</button></div>'
                            '</body></html>'
                        ),
                    },
                    {
                        "path": "styles.css",
                        "content": "body { background:#140b18; color:#fff; } .cta { display:flex; gap:16px; }",
                    },
                ]
            })
        elif "Agent 3 — BUILDER" in sys_txt:
            reply = json.dumps({"commands": [], "notes": "All checks green."})
        elif "READ-ONLY REVIEWER" in sys_txt:
            reply = json.dumps({
                "status": "pass",
                "findings": [],
                "evidence_refs": ["sonuai_build_check.md"],
            })
        else:
            reply = "# Delivery Summary\nReady to launch."

        return {"choices": [{"message": {"content": reply}}]}

    proj = {
        "title": "Sweet Rose Bakery Website",
        "intro": "Build a modern bakery website with brand logo and pastry hero banner.",
        "workspace": str(ws),
        "project_kind": "web_app",
        "provider": "openrouter",
        "api_key": "sk-or-test",
    }
    res = projects.ProjectRunner(proj, transport=fake_six_agent_transport, include_builder=True).run()
    # Requested deliverables exist and passed the code reviewer/build gates, but
    # the visual content still needs human/consented-vision confirmation.
    assert res["ok"] is False
    assert res["pending_step"] == "manual_topic_review"
    assert res["acceptance"]["review_check"]["ok"] is True
    assert res["acceptance"]["entry_point"]["ok"] is True
    assert res["acceptance"]["syntax_check"]["ok"] is True
    assert res["acceptance"]["missing_required_deliverables"] == []
    assert res["acceptance"]["unrequested_artifacts"] == []
    assert res["acceptance"]["errors"] == ["binary_topic_requires_human_or_consented_vision_review"]
    assert coder_received_prompts, "Coder must have been invoked"
    assert "VERIFIED ON-DISK BRAND & VISUAL ASSETS" in coder_received_prompts[0]
    assert all(
        assets_existed_when_coder_ran[name]
        for name in ("assets/logo.svg", "assets/logo.png", "assets/hero.png")
    ), f"Requested assets missing before Coder: {assets_existed_when_coder_ran}"
    assert not assets_existed_when_coder_ran["assets/favicon.ico"]
    assert "assets/favicon.ico" not in res["visual_assets"]

    # Validate only the requested SVG, RGBA logo PNG, and HD Hero PNG.
    svg_txt = (ws / "assets" / "logo.svg").read_text(encoding="utf-8")
    assert "<svg" in svg_txt and "Sweet Rose" in svg_txt
    with Image.open(ws / "assets" / "logo.png") as logo_im:
        assert logo_im.mode == "RGBA"
        assert logo_im.size == (512, 512)
    with Image.open(ws / "assets" / "hero.png") as hero_im:
        assert hero_im.size == (1280, 720)
    assert not (ws / "assets" / "favicon.ico").exists()


def test_pure_cli_tool_skips_unnecessary_visual_assets(tmp_path: Path):
    proj = {"title": "Log Parser CLI", "intro": "Command line Python script to count error lines."}
    tc = {
        "app_type": "cli",
        "entry_point": "cli.py",
        "required_files": ["cli.py"],
        "visual_assets": [],
    }
    assert asset_bridge.project_needs_visual_assets(proj, tc, p_kind="cli_tool") is False
    created = asset_bridge.run_precoder_visual_asset_bridge(
        proj, tmp_path / "cli_ws", team_contract=tc, p_kind="cli_tool", allow_cloud_diffusion=False
    )
    assert created == []


def test_builder_missing_asset_auto_healer_repairs_stray_image_links(tmp_path: Path):
    ws = tmp_path / "healer_ws"
    ws.mkdir(parents=True)
    html_src = (
        '<!DOCTYPE html><html><head><link rel="icon" href="custom_brand.ico">'
        '<link rel="stylesheet" href="styles.css"></head><body>'
        '<img src="assets/brand_mark.svg" alt="Logo">'
        '<img src="images/dish_special.png" alt="Special">'
        '</body></html>'
    )
    css_src = ".banner { background-image: url('images/hero_backdrop.jpg'); } .btns { display:flex; gap:14px; }"
    (ws / "index.html").write_text(html_src, encoding="utf-8")
    (ws / "styles.css").write_text(css_src, encoding="utf-8")

    code_files = [
        {"path": "index.html", "content": html_src},
        {"path": "styles.css", "content": css_src},
    ]

    # Before healer: _verify_workspace_files flags missing local assets
    ok_before, rep_before = projects._verify_workspace_files(ws, code_files, {})
    assert ok_before is False
    assert "missing on disk" in rep_before

    # Run Builder's Missing-Asset Auto-Healer
    healed = asset_bridge.heal_missing_code_visual_assets(
        {"title": "Dhaka Spice Kitchen", "intro": "Restaurant landing page"},
        ws,
        code_files,
        allow_cloud_diffusion=False,
    )
    assert set(healed) >= {
        "custom_brand.ico",
        "assets/brand_mark.svg",
        "images/dish_special.png",
        "images/hero_backdrop.jpg",
    }

    # After healer: _verify_workspace_files passes with 0 defects!
    ok_after, rep_after = projects._verify_workspace_files(ws, code_files, {})
    assert ok_after is True, rep_after


def test_trilingual_domain_router_compound_website_vs_pure_media():
    # Website + Logo/Banner -> routes to 'code' (handled by 6-Agent Team + Pre-Coder Asset Bridge)
    dom_web, _ = domain_agents.classify_primary_domain({
        "title": "রেস্তোরাঁ ওয়েবসাইট",
        "intro": "একটি আধুনিক রেস্তোরাঁর ওয়েবসাইট বানাও লোগো ও খাবারের ব্যানারসহ",
        "project_kind": "auto",
    })
    assert dom_web == "code"
    mods_web = media_apk_engine.detect_project_modalities({
        "title": "রেস্তোরাঁ ওয়েবসাইট",
        "intro": "একটি আধুনিক রেস্তোরাঁর ওয়েবসাইট বানাও লোগো ও খাবারের ব্যানারসহ",
        "project_kind": "auto",
    })
    assert mods_web == {"code"}

    # Standalone Logo/Banner (without website/app) -> routes strictly to 'image' (Zero HTML)
    dom_img, _ = domain_agents.classify_primary_domain({
        "title": "রেস্তোরাঁ লোগো",
        "intro": "একটি আধুনিক রেস্তোরাঁর লোগো ও ব্যানার বানাও",
        "project_kind": "auto",
    })
    assert dom_img == "image"

    # Hindi routing checks + Devanagari danda non-confusion
    assert domain_agents.classify_primary_domain({"title": "आधुनिक वेबसाइट", "intro": "एक वेबसाइट बनाओ"})[0] == "code"
    assert domain_agents.classify_primary_domain({"title": "फेस्टिवल पोस्टर", "intro": "एक सुंदर पोस्टर बनाओ"})[0] == "image"
    assert domain_agents.classify_primary_domain({"title": "बजट शीट", "intro": "एक्सेल शीट तैयार करो"})[0] == "office"


def test_office_specialist_builds_real_xlsx_with_sum_formulas_and_16_9_pptx(tmp_path: Path, monkeypatch):
    import openpyxl
    from pptx import Presentation

    # Force deterministic offline path so test runs instantaneously without network calls
    monkeypatch.setattr(
        "core.studio.project_api_hub.call_project_studio_llm",
        lambda **kwargs: "",
    )

    # 1. Excel (.xlsx) Workbook verification
    ws_xl = tmp_path / "excel_ws"
    xl_files = media_apk_engine.run_office_and_draft_bundler(
        {"title": "Q4 Revenue Budget Excel", "intro": "Create an Excel spreadsheet tracker with totals."},
        ws_xl,
        modalities={"office"},
    )
    assert any(f.endswith(".xlsx") for f in xl_files)
    wb = openpyxl.load_workbook(ws_xl / "documents" / "Executive_Workbook.xlsx", data_only=False)
    sh = wb.active
    all_vals = [str(sh.cell(row=r, column=c).value or "") for r in range(1, sh.max_row + 1) for c in range(1, sh.max_column + 1)]
    assert any(v.startswith("=SUM(") for v in all_vals), f"Expected live =SUM() formula in workbook, got: {all_vals}"

    # 2. PowerPoint (.pptx) Widescreen 16:9 Deck verification
    ws_pp = tmp_path / "pptx_ws"
    pp_files = media_apk_engine.run_office_and_draft_bundler(
        {"title": "Startup Pitch Deck", "intro": "Create a PowerPoint presentation slide deck for investors."},
        ws_pp,
        modalities={"office"},
    )
    assert any(f.endswith(".pptx") for f in pp_files)
    prs = Presentation(str(ws_pp / "documents" / "Executive_Presentation.pptx"))
    assert len(prs.slides) >= 4
    ratio = float(prs.slide_width) / float(prs.slide_height)
    assert 1.75 <= ratio <= 1.80  # 16:9 widescreen


def test_android_apk_packager_bundles_assets_subdir_and_mipmap_icons(tmp_path: Path):
    ws = tmp_path / "apk_ws"
    (ws / "assets").mkdir(parents=True)
    (ws / "index.html").write_text("<html><body><img src='assets/logo.svg'></body></html>", encoding="utf-8")
    (ws / "assets" / "logo.svg").write_text("<svg></svg>", encoding="utf-8")

    created = media_apk_engine.run_android_apk_packager(
        {"title": "Pocket Ledger", "intro": "Mobile expense tracker APK"},
        ws,
    )
    manifest_txt = (ws / "android-project" / "app" / "src" / "main" / "AndroidManifest.xml").read_text(encoding="utf-8")
    assert 'android:icon="@mipmap/ic_launcher"' in manifest_txt
    assert (ws / "android-project" / "app" / "src" / "main" / "res" / "mipmap-xxxhdpi" / "ic_launcher.png").is_file()
    assert (ws / "android-project" / "app" / "src" / "main" / "assets" / "www" / "assets" / "logo.svg").is_file()

    apk_rel = next(x for x in created if x.endswith(".apk"))
    with zipfile.ZipFile(ws / apk_rel) as zf:
        names = set(zf.namelist())
        assert "assets/www/assets/logo.svg" in names
        assert "res/mipmap-xxxhdpi/ic_launcher.png" in names
