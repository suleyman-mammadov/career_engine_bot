"""End-to-end self-test script validating DB, CV matcher, filters, ATS fetch, WebApp, Admin Panel, Referral Discovery, and Outreach Guards."""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from blacklist_engine import BlacklistEngine
from company_seeder import CompanySeeder, generate_candidate_slugs
from config import Settings
from cv_matcher import CVMatcher
from database import Database, compute_canonical_key, compute_job_hash
from outreach_worker import (
    WARSAW_TZ,
    is_within_active_hours,
    seconds_until_next_active_window,
)
from referral_finder import (
    ReferralFinder,
    build_referral_keyboard,
    clean_company_name,
    format_referral_alert,
    normalize_linkedin_profile_url,
    normalize_search_location,
)
from scheduler import JobScheduler
from scrapers.ats_scrapers import _parse_jsonld_text, detect_ats_from_url, scrape_greenhouse
from scrapers.base import AsyncHttpClient, html_to_clean_text, normalize_published_at
from telegram_bot import TelegramBotManager, format_job_card, resolve_topic_key
from webapp import create_app


async def _run_all_checks(
    db: Database,
    settings: Settings,
    cv_path: Path,
    db_path: str,
) -> None:
    # 1. WAL mode + 1,500-company scale upsert
    cur = await db.conn.execute("PRAGMA journal_mode;")
    mode = (await cur.fetchone())[0]
    assert str(mode).lower() == "wal", f"Expected WAL mode, got {mode}"

    t0 = time.perf_counter()
    bulk_companies = [
        {
            "name": f"Poland Tech Corp {i}",
            "domain": f"techcorp{i}.pl",
            "ats_type": "greenhouse" if i % 2 == 0 else "lever",
            "ats_slug": f"techcorp{i}",
        }
        for i in range(1500)
    ]
    inserted_co = await db.bulk_upsert_companies(bulk_companies)
    elapsed = time.perf_counter() - t0
    assert inserted_co == 1500, f"Expected 1500 companies, got {inserted_co}"
    due = await db.get_due_companies(limit=100)
    assert len(due) == 100
    print(f"[2/8] Database WAL mode verified + 1,500 companies upserted in {elapsed:.3f}s")

    # 2. CV Matcher check
    cv_matcher = CVMatcher(cv_file_path=str(cv_path), env_skills=["REST API"])
    assert "Python" in cv_matcher.profile.skills
    assert "FastAPI" in cv_matcher.profile.skills

    good_desc = (
        "We are looking for a Senior Backend Engineer in Warsaw, Poland.\n"
        "• Build scalable REST API microservices with Python, FastAPI, and Asyncio\n"
        "• Manage PostgreSQL, Redis, Kafka, Docker, and Kubernetes on AWS"
    )
    match = cv_matcher.score_job("Senior Python Backend Engineer", good_desc, "Senior")
    assert match.score >= 70.0, f"Expected high CV score, got {match.score}"
    assert "Python" in match.matched_skills and "FastAPI" in match.matched_skills
    print(f"[3/8] CV Matcher OK (score={match.score}%, matched={len(match.matched_skills)} skills)")

    # 3. Blacklist & Language Filter Engine check
    engine = BlacklistEngine(poland_keywords=settings.poland_location_keywords)
    await db.add_blacklist_rule("company", "SpamCorp", reason="test")
    await db.add_blacklist_rule("title", r"\bPHP\b|\bWordPress\b", is_regex=True, reason="test regex")
    filters = await db.get_all_filters()
    rules = await db.list_blacklist_rules()

    d_ok = engine.evaluate(
        source_name="Greenhouse",
        company_name="Allegro",
        job_title="Senior Python Backend Engineer",
        location="Warsaw, Poland",
        apply_url="https://boards.greenhouse.io/allegro/jobs/1",
        description_text=good_desc,
        is_remote=False,
        experience_level="Senior",
        user_filters=filters,
        blacklist_rules=rules,
    )
    assert d_ok.allowed, f"Expected allowed, got blocked: {d_ok.reason}"

    d_pl_lang = engine.evaluate(
        source_name="Pracuj.pl",
        company_name="Firma X",
        job_title="Programista Python",
        location="Warszawa, Polska",
        apply_url="https://pracuj.pl/1",
        description_text=(
            "Wymagania: doświadczenie w programowaniu w języku Python oraz znajomość baz danych PostgreSQL. "
            "Oferujemy pracę zdalną, prywatną opiekę medyczną oraz atrakcyjne wynagrodzenie w naszym zespole."
        ),
        is_remote=True,
        experience_level="Mid",
        user_filters=filters,
        blacklist_rules=rules,
        trust_source_poland=True,
    )
    assert not d_pl_lang.allowed and "Non-English" in d_pl_lang.reason

    d_pl_req = engine.evaluate(
        source_name="LinkedIn",
        company_name="GlobalBank",
        job_title="Backend Engineer",
        location="Kraków, Poland",
        apply_url="https://linkedin.com/jobs/view/123",
        description_text=(
            "Join our engineering team in Krakow to build microservices in Python and AWS. "
            "Requirements: 4+ years of backend development experience. Fluent Polish (C1) is required."
        ),
        is_remote=False,
        experience_level="Mid",
        user_filters=filters,
        blacklist_rules=rules,
    )
    assert not d_pl_req.allowed and d_pl_req.polish_required

    d_pl_opt = engine.evaluate(
        source_name="Ashby",
        company_name="RemoteTech",
        job_title="Python Developer",
        location="Remote EMEA",
        apply_url="https://jobs.ashbyhq.com/remotetech/1",
        description_text=(
            "We are hiring a Python Developer across EMEA to build FastAPI and Docker services. "
            "English is our working language; Polish is a nice to have."
        ),
        is_remote=True,
        experience_level="Mid",
        user_filters=filters,
        blacklist_rules=rules,
    )
    assert d_pl_opt.allowed, f"Optional Polish falsely blocked: {d_pl_opt.reason}"

    d_us = engine.evaluate(
        source_name="Greenhouse",
        company_name="USCo",
        job_title="Python Engineer",
        location="San Francisco, CA (US Only)",
        apply_url="https://boards.greenhouse.io/usco/1",
        description_text="Looking for a Python backend engineer based in California.",
        is_remote=False,
        experience_level="Mid",
        user_filters=filters,
        blacklist_rules=rules,
    )
    assert not d_us.allowed and not d_us.location_relevant

    d_ban = engine.evaluate(
        source_name="Lever",
        company_name="SpamCorp",
        job_title="Backend Engineer",
        location="Warsaw, Poland",
        apply_url="https://jobs.lever.co/spamcorp/1",
        description_text=good_desc,
        is_remote=False,
        experience_level="Mid",
        user_filters=filters,
        blacklist_rules=rules,
    )
    assert not d_ban.allowed and "Blacklisted" in d_ban.reason

    d_regex = engine.evaluate(
        source_name="Lever",
        company_name="GoodCorp",
        job_title="Senior PHP Developer",
        location="Warsaw, Poland",
        apply_url="https://jobs.lever.co/goodcorp/1",
        description_text="Build APIs and backend services in Warsaw with Docker and AWS.",
        is_remote=False,
        experience_level="Senior",
        user_filters=filters,
        blacklist_rules=rules,
    )
    assert not d_regex.allowed and "Blacklisted" in d_regex.reason
    print("[4/8] Blacklist & Language Filter Engine passed all 7 test cases")

    # 4. Scrapers, HTML-to-text, JSON-LD, ATS detection & Live ATS fetch
    clean = html_to_clean_text("<h2>About</h2><p>Build <b>APIs</b></p><ul><li>Python</li><li>FastAPI</li></ul>")
    assert "• Python" in clean and "• FastAPI" in clean
    assert detect_ats_from_url("https://boards.greenhouse.io/docplanner/jobs/123") == ("greenhouse", "docplanner")
    assert detect_ats_from_url("https://company.wd5.myworkdayjobs.com/en-US/Careers") == ("workday", "company|wd5|Careers")
    assert detect_ats_from_url("https://stxnext.traffit.com/public/an/1") == ("traffit", "stxnext")
    assert "cdprojektred" in generate_candidate_slugs("CD PROJEKT RED", "cdprojektred.com")
    assert normalize_published_at("2026-11-27T08:00:00Z").startswith("2026-11-27T08:00:00")

    sample_ld = json.dumps(
        {
            "@type": "JobPosting",
            "title": "Cloud Engineer",
            "hiringOrganization": {"name": "TestOrg"},
            "jobLocation": {"address": {"addressLocality": "Gdańsk", "addressCountry": "Poland"}},
            "description": "<p>Kubernetes and Terraform</p>",
            "datePosted": "2026-11-26",
        }
    )
    ld_job = _parse_jsonld_text(sample_ld, "https://example.com/jobs/1", "Career Page", "TestOrg")
    assert ld_job is not None and "Gdańsk" in ld_job.location

    live_note = "skipped"
    async with AsyncHttpClient(concurrency=10, timeout_seconds=10, max_retries=1) as client:
        try:
            live_jobs = await scrape_greenhouse(client, "Grafana Labs", "grafanalabs")
            live_note = f"fetched {len(live_jobs)} live postings"
        except Exception as exc:
            live_note = f"network unavailable ({exc})"
    print(f"[5/8] Scraper parsers & ATS detection OK (live Greenhouse check: {live_note})")

    # 5. Insert job + Deduplication + Pro Admin Panel & Mini App endpoints
    j_hash = compute_job_hash("Greenhouse", "gh-101", "Allegro", "Senior Python Backend Engineer", "https://boards.greenhouse.io/allegro/jobs/101")
    c_key = compute_canonical_key("Allegro", "Senior Python Backend Engineer")
    job_id = await db.insert_job(
        {
            "job_hash": j_hash,
            "canonical_key": c_key,
            "external_id": "gh-101",
            "source_name": "Greenhouse",
            "company_name": "Allegro",
            "job_title": "Senior Python Backend Engineer",
            "location": "Warsaw, Poland",
            "is_remote": True,
            "experience_level": "Senior",
            "salary": "22,000 - 28,000 PLN",
            "published_at": "2026-11-27T07:30:00+00:00",
            "apply_url": "https://boards.greenhouse.io/allegro/jobs/101",
            "description_text": good_desc,
            "language": "en",
            "cv_match_score": match.score,
            "matched_skills": match.matched_skills,
            "is_filtered_out": False,
            "filter_reason": "",
        }
    )
    assert job_id is not None
    assert await db.job_exists(j_hash, c_key) is True

    bot_mgr = TelegramBotManager(settings=settings, db=db, cv_matcher=cv_matcher)
    async with AsyncHttpClient(concurrency=5, timeout_seconds=5, max_retries=0) as dummy_http:
        seeder = CompanySeeder(db=db, client=dummy_http)
        finder = ReferralFinder(db=db, settings=settings)
        scheduler = JobScheduler(
            settings=settings,
            db=db,
            http_client=dummy_http,
            cv_matcher=cv_matcher,
            blacklist_engine=engine,
            notifier=bot_mgr,
            seeder=seeder,
            referral_finder=finder,
        )

        app = create_app(
            db=db,
            settings=settings,
            cv_matcher=cv_matcher,
            scheduler=scheduler,
            seeder=seeder,
            referral_finder=finder,
        )
        with TestClient(app) as tc:
            r_health = tc.get("/health")
            assert r_health.status_code == 200
            assert r_health.json()["telegram_connected"] is False
            r_api = tc.get(f"/api/jobs/{job_id}")
            assert r_api.status_code == 200 and r_api.json()["company_name"] == "Allegro"
            r_html = tc.get(f"/webapp/job/{job_id}")
            assert r_html.status_code == 200 and "Copy Full Job Text" in r_html.text

            for route in ("/admin", "/admin/jobs", "/admin/filters", "/admin/referrals", "/admin/companies"):
                r_page = tc.get(route)
                assert r_page.status_code == 200, f"Admin page {route} failed: {r_page.status_code}"

            r_ov = tc.get("/api/admin/overview")
            assert r_ov.status_code == 200 and r_ov.json()["stats"]["active_companies"] == 1500
            r_jlist = tc.get("/api/admin/jobs?status=matched")
            assert r_jlist.status_code == 200 and r_jlist.json()["total"] == 1

            # Create custom filter preset that excludes FastAPI -> verify re-evaluation filters job out
            r_preset1 = tc.post(
                "/api/admin/filters/presets",
                json={
                    "name": "No FastAPI",
                    "config": {"min_cv_score": 25, "exclude_keywords": ["FastAPI"]},
                    "activate": True,
                    "reevaluate": True,
                },
            )
            assert r_preset1.status_code == 200
            assert r_preset1.json()["reeval"]["filtered_out"] == 1

            # Create custom filter preset matching Python -> verify re-evaluation brings job back to matched!
            r_preset2 = tc.post(
                "/api/admin/filters/presets",
                json={
                    "name": "Python Senior Warsaw",
                    "config": {"min_cv_score": 30, "include_keywords": ["Python"], "remote_only": False},
                    "activate": True,
                    "reevaluate": True,
                },
            )
            assert r_preset2.status_code == 200
            assert r_preset2.json()["reeval"]["matched"] == 1
            r_flts = tc.get("/api/admin/filters")
            assert len(r_flts.json()["presets"]) == 2
        print("[6/8] Job persistence, Mini App & Pro Admin Panel pages/APIs + Preset Re-eval OK")

    # 6. Telegram formatting & keyboard check
    saved_job = await db.get_job_by_id(job_id)
    assert saved_job is not None
    card_html = format_job_card(saved_job)
    assert len(card_html) <= 4096
    assert "Allegro" in card_html and "Senior Python Backend Engineer" in card_html
    assert resolve_topic_key(saved_job) == "high_match"

    kb_settings = Settings(database_path=db_path, webapp_public_url="https://jobs.example.com")
    bot_mgr_https = TelegramBotManager(settings=kb_settings, db=db, cv_matcher=cv_matcher)
    kb = bot_mgr_https.build_job_keyboard(saved_job)
    assert kb.inline_keyboard[0][1].web_app is not None
    await bot_mgr_https.stop()
    await bot_mgr.stop()
    print("[7/8] Telegram job card formatting, Topic routing & Mini App keyboard OK")

    # 7. Cascading Referral Discovery + SQLite Deduplication + Outreach Worker Guards
    assert clean_company_name("UBS Sp. z o.o.") == "UBS"
    assert normalize_search_location("") == "Kraków"
    assert normalize_search_location("Warszawa, Polska") == "Warsaw"
    assert (
        normalize_linkedin_profile_url("https://pl.linkedin.com/in/elvin-aliyev-123?trk=public")
        == "https://www.linkedin.com/in/elvin-aliyev-123/"
    )

    tier_calls = []

    def _mock_serper(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        q = body["q"]
        tier_calls.append(q)
        if "Azerbaijan" in q:
            return httpx.Response(
                200,
                json={
                    "organic": [
                        {
                            "title": "Elvin Aliyev - Senior Software Engineer - UBS | LinkedIn",
                            "link": "https://pl.linkedin.com/in/elvin-aliyev-krk",
                            "snippet": "Kraków, ADA University",
                        },
                        {
                            "title": "Nigar Hasanova - Lead Data Engineer - UBS | LinkedIn",
                            "link": "https://www.linkedin.com/in/nigar-hasanova-pl/?originalSubdomain=pl",
                            "snippet": "Baku State University",
                        },
                    ]
                },
            )
        if "Turkey" in q:
            return httpx.Response(
                200,
                json={
                    "organic": [
                        {
                            "title": "Ahmet Yilmaz - Staff Python Developer - UBS | LinkedIn",
                            "link": "https://www.linkedin.com/in/ahmet-yilmaz-dev",
                            "snippet": "ODTÜ, Kraków",
                        }
                    ]
                },
            )
        return httpx.Response(200, json={"organic": []})

    ref_settings = Settings(
        database_path=db_path,
        serper_api_key="TEST_SERPER_KEY",
        candidate_pitch="3+ years of IT/SQL/Python experience and full Polish work authorization",
    )
    ref_finder = ReferralFinder(db=db, settings=ref_settings)
    job_data = {
        "job_id": "998877",
        "company_name": "UBS",
        "job_title": "Senior Python Engineer",
        "job_url": "https://jobs.ubs.com/998877",
        "location": "Kraków",
    }
    async with httpx.AsyncClient(transport=httpx.MockTransport(_mock_serper)) as mock_http:
        found_targets = await ref_finder.find_referral_targets(job_data, http_client=mock_http)
        assert len(tier_calls) == 2, f"Expected 2 cascading queries, got {len(tier_calls)}"
        assert len(found_targets) == 3
        assert found_targets[0]["tier"] == "Tier 1: AZ"
        assert found_targets[2]["tier"] == "Tier 2: TR"
        assert "998877" in found_targets[0]["message_text"]

        found_second = await ref_finder.find_referral_targets(
            {**job_data, "job_id": "998878"},
            http_client=mock_http,
        )
        assert len(found_second) == 0, "Expected duplicate linkedin_url profiles to be skipped"

    ref_html = format_referral_alert(job_data, found_targets)
    assert "Elvin Aliyev" in ref_html and "Tier 1: AZ" in ref_html
    ref_kb = build_referral_keyboard("998877")
    assert ref_kb.inline_keyboard[0][0].callback_data == "ref_queue:998877"
    assert ref_kb.inline_keyboard[0][1].callback_data == "ref_skip:998877"

    queued_cnt = await db.update_referral_status_by_job("998877", "queued", ("discovered",))
    assert queued_cnt == 3
    oldest = await db.get_oldest_queued_referral()
    assert oldest is not None and oldest["linkedin_url"] == "https://www.linkedin.com/in/elvin-aliyev-krk/"
    await db.update_referral_target_status(int(oldest["id"]), "connect_sent")
    assert await db.count_referral_actions_last_24h(["connect_sent"]) == 1

    mon_ok = datetime(2026, 11, 23, 11, 0, tzinfo=WARSAW_TZ)
    sat_off = datetime(2026, 11, 28, 11, 0, tzinfo=WARSAW_TZ)
    mon_late = datetime(2026, 11, 23, 21, 0, tzinfo=WARSAW_TZ)
    assert is_within_active_hours(mon_ok) is True
    assert is_within_active_hours(sat_off) is False
    assert is_within_active_hours(mon_late) is False
    assert seconds_until_next_active_window(sat_off) > 3600

    print("[8/8] Referral Discovery, Deduplication, Telegram Controls & Outreach Guards OK")


async def run_verification() -> None:
    print("=== Poland Job Hunter: End-to-End Verification ===\n")

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        db_path = str(tmp / "test_jobs.db")
        cv_path = tmp / "test_cv.txt"
        cv_path.write_text(
            "Senior Python Backend Engineer\n"
            "Skills: Python, FastAPI, Asyncio, PostgreSQL, Docker, Kubernetes, AWS, Redis, Kafka, Git\n",
            encoding="utf-8",
        )

        settings = Settings(
            database_path=db_path,
            cv_file_path=str(cv_path),
            telegram_bot_token="",
            telegram_chat_id="",
            webapp_public_url="https://jobs.example.com",
        )
        print("[1/8] Config loaded OK")

        db = Database(db_path)
        await db.connect()
        try:
            await _run_all_checks(db, settings, cv_path, db_path)
        finally:
            await db.close()

    print("\nALL VERIFICATION CHECKS PASSED SUCCESSFULLY!")


if __name__ == "__main__":
    try:
        asyncio.run(run_verification())
    except AssertionError as exc:
        print(f"VERIFICATION FAILED: {exc}", file=sys.stderr)
        sys.exit(1)
