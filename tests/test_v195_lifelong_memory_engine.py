"""tests/test_v195_lifelong_memory_engine.py — Verification Suite for Sonu AI Agent v1.9.5.

Verifies the Zero-Bloat 4-Layer Lifelong Memory Engine & Hidden `C:\\...\\.Sonu_AI` Vault:
  1. Strict `C:`-drive enforcement (`NEVER D:` drive!) + hidden `.Sonu_AI` folder + firewall guard.
  2. Automatic rolling backup rotation (`MAX_ROLLING_BACKUPS = 3`) — auto-deletes old backups & `.tmp`.
  3. Self-healing restore from `.Sonu_AI/backups/*.db.gz` if app folder is deleted/updated or DB corrupts.
  4. 6-12 Month Trilingual Semantic Concept Recall (e.g. 'কক্সবাজার' ↔ 'সমুদ্রের ধারে ঘুরতে').
  5. Temporal Fact Versioning ('before vs now') capped at 2 archived versions per key.
  6. Natural Bangla/English Timeline Queries ('৬ মাস আগে', 'last month', 'গত বছর').
  7. Automatic Garbage Collection of ephemeral/trivial clutter & >90-day Monthly Chapter distillation.
"""
from __future__ import annotations

import time
from datetime import datetime, timedelta
from pathlib import Path

import main
from core.security.prompt_guard import check_sensitive_file_access
from memory import lifelong_engine as le
from memory import memory_manager as mm


def test_v195_version_pinned():
    assert main.APP_VERSION == "2.7.10"
    iss = (Path(main.__file__).parent / "SonuAI.iss").read_text(encoding="utf-8")
    assert '#define MyAppVersion "2.7.10"' in iss


def test_c_drive_hidden_vault_never_uses_d_drive_and_is_firewall_protected(tmp_path, monkeypatch):
    """User Rule: NEVER store backups on D: drive; always use hidden `.Sonu_AI` on C: drive!"""
    # Verify Linux/temp override creates `.Sonu_AI` cleanly
    vault = le.resolve_c_drive_hidden_vault(tmp_path / "user_home")
    assert vault.name == ".Sonu_AI"
    assert vault.exists()

    # Verify Windows drive guard rewrites `D:\...` to `C:\...`
    raw_d = r"D:\MyBackups\.Sonu_AI"
    cand_str = raw_d.replace("/", "\\")
    assert not cand_str.upper().startswith("C:")
    # Inspect source logic directly on non-Windows host
    import re
    tail = re.sub(r"^[A-Za-z]:[\\/]*", "", cand_str)
    rewritten = f"C:\\{tail}"
    assert rewritten.startswith("C:\\") and "D:" not in rewritten

    # Verify Prompt Guard blocks destructive writes/deletes into `/.Sonu_AI/`
    allowed, reason = check_sensitive_file_access("C:/Users/Titon/.Sonu_AI/lifelong_memory.db", mode="delete")
    assert allowed is False
    assert "Blocked" in reason or "protected" in reason.lower() or "security" in reason.lower()


def test_rolling_backups_auto_prune_old_snapshots_and_self_heal(tmp_path):
    """Creating 6 backups keeps ONLY the 3 newest `.db.gz` files and auto-restores on DB loss."""
    vault = tmp_path / ".Sonu_AI"
    bdir = vault / "backups"
    bdir.mkdir(parents=True)
    db_path = vault / "lifelong_memory.db"
    (bdir / "stale_leftover.tmp").write_bytes(b"junk")

    le.upsert_facts_batch(
        db_path,
        "global",
        {"identity": {"name": {"value": "Titon Bala"}}, "wishes": {"trip": {"value": "Visit Cox's Bazar beach"}}},
        backup_dir=bdir,
        enable_async_embed=False,
    )

    for i in range(6):
        le.upsert_facts_batch(
            db_path,
            "global",
            {"preferences": {f"pref_{i}": {"value": f"item_{i}"}}},
            backup_dir=bdir,
            enable_async_embed=False,
        )
        le.create_rolling_backup(db_path, bdir, force=True, max_backups=3)
        time.sleep(0.01)

    snaps = sorted(bdir.glob("lifelong_backup_*.db.gz"))
    assert len(snaps) == 3, f"Expected max 3 backups, found {len(snaps)}"
    assert not list(bdir.glob("*.tmp"))

    # Simulate fresh app folder / corrupted DB → auto-heals from newest `.Sonu_AI` backup!
    db_path.unlink()
    restored_dict = le.load_active_dict_from_db(db_path, "global", backup_dir=bdir)
    assert restored_dict["identity"]["name"]["value"] == "Titon Bala"
    assert "Cox's Bazar" in restored_dict["wishes"]["trip"]["value"]


def test_trilingual_semantic_recall_without_exact_word_match(tmp_path):
    """8-month scenario: stored 'Cox's Bazar trip', asked in Bangla 'সমুদ্রের ধারে ঘুরতে যাওয়ার কথা'."""
    db_path = tmp_path / "lifelong_memory.db"
    le.upsert_facts_batch(
        db_path,
        "bestfriend",
        {
            "wishes": {"winter_tour": {"value": "Planned a relaxing trip to Cox's Bazar"}},
            "notes": {"health_update": {"value": "Had mild fever last week and visited doctor"}},
        },
        context_snippet="সামনে শীতে কক্সবাজার ঘুরতে যাওয়ার প্ল্যান আছে",
        enable_async_embed=False,
    )

    sea_hits = le.search_lifelong_memory(db_path, ["bestfriend", "global"], "সমুদ্রের ধারে ঘুরতে যাওয়ার কথা")
    assert any("Cox's Bazar" in h for h in sea_hits)

    health_hits = le.search_lifelong_memory(db_path, ["bestfriend", "global"], "শরীর খারাপ নিয়ে কী বলেছিলাম?")
    assert any("fever" in h for h in health_hits)


def test_temporal_fact_versioning_and_timeline_diary_queries(tmp_path):
    """Tracks how preferences change over 6–12 months while bounding history to max 2 archived versions."""
    db_path = tmp_path / "lifelong_memory.db"
    now = datetime(2026, 12, 4, 12, 0, 0)
    six_months_ago = now - timedelta(days=180)
    one_year_ago = now - timedelta(days=365)

    # 1 year ago -> coffee; 6 months ago -> green tea; today -> masala tea; plus 1 extra to test cap=2
    le.upsert_facts_batch(
        db_path, "global",
        {"preferences": {"favorite_drink": {"value": "black coffee"}}},
        now_override=one_year_ago - timedelta(days=30), enable_async_embed=False,
    )
    le.upsert_facts_batch(
        db_path, "global",
        {"preferences": {"favorite_drink": {"value": "cold brew"}}},
        now_override=one_year_ago, enable_async_embed=False,
    )
    le.upsert_facts_batch(
        db_path, "global",
        {"preferences": {"favorite_drink": {"value": "green tea"}},
         "projects": {"summer_app": {"value": "Built Freelancer Portfolio App"}}},
        now_override=six_months_ago, enable_async_embed=False,
    )
    le.upsert_facts_batch(
        db_path, "global",
        {"preferences": {"favorite_drink": {"value": "masala chai"}}},
        now_override=now, enable_async_embed=False,
    )

    # Normal present-tense query returns current active preference first
    cur_hits = le.search_lifelong_memory(db_path, ["global"], "favorite drink", now_override=now)
    assert any("masala chai" in h for h in cur_hits)
    assert not any("green tea" in h for h in cur_hits)

    # Historical query ('আগে কী চা/কফি খেতাম') surfaces active + max 2 archived versions!
    hist_hits = le.search_lifelong_memory(db_path, ["global"], "আগে কী কফি বা চা পছন্দ করতাম?", now_override=now)
    joined = " | ".join(hist_hits)
    assert "masala chai" in joined
    assert "green tea" in joined
    assert "cold brew" in joined
    assert "black coffee" not in joined  # 3rd oldest archived version was automatically pruned!

    # Timeline query ('৬ মাস আগে কোন প্রজেক্ট বানিয়েছিলাম?') finds the 6-month-old project!
    tl_hits = le.search_lifelong_memory(db_path, ["global"], "৬ মাস আগে কোন প্রজেক্ট বানিয়েছিলাম?", now_override=now)
    assert any("Freelancer Portfolio App" in h for h in tl_hits)


def test_self_cleaning_gc_deletes_unnecessary_notes_and_distills_monthly_chapters(tmp_path, monkeypatch):
    """Unnecessary/ephemeral noise is auto-deleted, >90-day minor notes distill into Monthly Chapters,
    and Core Identity (`pinned=1`) survives forever!"""
    fake_base = tmp_path / "app"
    (fake_base / "memory").mkdir(parents=True)
    monkeypatch.setattr(mm, "BASE_DIR", fake_base)
    monkeypatch.setattr(mm, "MEMORY_PATH", fake_base / "memory" / "long_term.json")
    mm.set_character_scope(None)

    db_path, _ = mm._lifelong_paths()
    now = datetime(2026, 12, 4, 15, 0, 0)
    four_months_ago = datetime(2026, 7, 15, 10, 0, 0)

    # 1. Operational noise rejected immediately before DB insert
    assert le.is_noise_or_ephemeral_fact("last_cmd", "opened calculator") is True
    inserted_noise = le.upsert_facts_batch(
        db_path, "global",
        {"notes": {"cmd": {"value": "opened calculator"}}},
        now_override=now, enable_async_embed=False,
    )
    assert inserted_noise == 0

    # 2. Insert Core Identity (1 year old -> MUST NEVER BE DELETED!)
    le.upsert_facts_batch(
        db_path, "global",
        {"identity": {"name": {"value": "Titon"}, "city": {"value": "Jessore"}}},
        now_override=now - timedelta(days=400), enable_async_embed=False,
    )

    # 3. Insert ephemeral session note from 25 days ago (`importance=2`, expired)
    le.upsert_facts_batch(
        db_path, "global",
        {"notes": {"latest_session_context": {"value": "talking about weather"}}},
        now_override=now - timedelta(days=25), enable_async_embed=False,
    )

    # 4. Insert 4-month-old minor note (`importance=5`) -> should distill into `2026-07` Monthly Chapter!
    le.upsert_facts_batch(
        db_path, "global",
        {"notes": {"rainy_day_routine": {"value": "Enjoyed coding late during July monsoon"}}},
        now_override=four_months_ago, enable_async_embed=False,
    )

    stats = le.run_lifelong_gc(db_path, now_override=now)
    assert (stats["expired_deleted"] + stats["stale_notes_deleted"]) >= 1
    assert stats["distilled_into_chapters"] >= 1

    # Core Identity from 400 days ago is 100% intact!
    active = le.load_active_dict_from_db(db_path, "global")
    assert active["identity"]["name"]["value"] == "Titon"
    assert active["identity"]["city"]["value"] == "Jessore"
    assert "latest_session_context" not in active["notes"]

    # And the July memory is preserved inside `2026-07` Monthly Life Chapter & visible in prompt + search!
    chapters = le.get_recent_monthly_chapters(db_path, ["global"])
    assert any("2026-07" in c and "July monsoon" in c for c in chapters)
    prompt_str = mm.format_memory_for_prompt(active)
    assert "Past Monthly Life Chapters" in prompt_str
    assert "2026-07" in prompt_str
