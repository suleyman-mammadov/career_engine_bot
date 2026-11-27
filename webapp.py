"""FastAPI server hosting the Pro Web Admin Panel and Telegram Mini App."""

from __future__ import annotations

import base64
import csv
import html
import io
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import Body, FastAPI, HTTPException, Query
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from admin_panel import (
    render_companies_page,
    render_dashboard_page,
    render_filters_page,
    render_jobs_page,
    render_referrals_page,
)
from config import Settings
from cv_matcher import CVMatcher
from database import Database
from outreach_worker import is_within_active_hours
from referral_finder import (
    ReferralFinder,
    clean_company_name,
    extract_job_id,
    normalize_search_location,
)
from scrapers.ats_scrapers import detect_ats_from_url


def create_app(
    db: Database,
    settings: Settings,
    cv_matcher: Optional[CVMatcher] = None,
    scheduler: Optional[Any] = None,
    seeder: Optional[Any] = None,
    referral_finder: Optional[ReferralFinder] = None,
) -> FastAPI:
    """Create FastAPI application bound to the shared SQLite Database & services."""
    app = FastAPI(title="Poland Job Hunter Pro Admin & Mini App", version="2.0.0")
    matcher = cv_matcher or CVMatcher(
        cv_file_path=settings.cv_file_path,
        env_skills=settings.cv_skills,
    )
    finder = referral_finder or ReferralFinder(db=db, settings=settings)
    telegram_connected = bool(
        settings.telegram_bot_token
        and ":" in settings.telegram_bot_token
        and settings.telegram_chat_id
        and "1234567890" not in settings.telegram_bot_token
    )

    # ------------------------------------------------------------------
    # Health & Telegram Mini App Routes
    # ------------------------------------------------------------------

    @app.get("/", include_in_schema=False)
    async def root_redirect() -> RedirectResponse:
        return RedirectResponse(url="/admin", status_code=302)

    @app.get("/health")
    async def health() -> JSONResponse:
        stats = await db.get_stats()
        return JSONResponse(
            {
                "status": "ok",
                "telegram_connected": telegram_connected,
                "active_companies": stats.get("active_companies", 0),
                "total_jobs": stats.get("total_jobs", 0),
                "matched_jobs": stats.get("matched_jobs", 0),
                "notified_today": stats.get("notified_today", 0),
            }
        )

    @app.get("/api/jobs/{job_id}")
    async def get_job_api(job_id: int) -> JSONResponse:
        job = await db.get_job_by_id(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Job not found")
        return JSONResponse(job)

    @app.get("/webapp/job/{job_id}", response_class=HTMLResponse)
    async def job_mini_app(job_id: int) -> HTMLResponse:
        job = await db.get_job_by_id(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Job not found")
        return HTMLResponse(content=_render_mini_app_html(job))

    # ------------------------------------------------------------------
    # Pro Web Admin Panel Pages
    # ------------------------------------------------------------------

    @app.get("/admin", response_class=HTMLResponse)
    async def admin_dashboard_page() -> HTMLResponse:
        return HTMLResponse(render_dashboard_page(telegram_connected))

    @app.get("/admin/jobs", response_class=HTMLResponse)
    async def admin_jobs_page() -> HTMLResponse:
        return HTMLResponse(render_jobs_page(telegram_connected))

    @app.get("/admin/filters", response_class=HTMLResponse)
    async def admin_filters_page() -> HTMLResponse:
        return HTMLResponse(render_filters_page(telegram_connected))

    @app.get("/admin/referrals", response_class=HTMLResponse)
    async def admin_referrals_page() -> HTMLResponse:
        return HTMLResponse(render_referrals_page(telegram_connected))

    @app.get("/admin/companies", response_class=HTMLResponse)
    async def admin_companies_page() -> HTMLResponse:
        return HTMLResponse(render_companies_page(telegram_connected))

    # ------------------------------------------------------------------
    # Admin REST APIs
    # ------------------------------------------------------------------

    @app.get("/api/admin/overview")
    async def api_overview() -> JSONResponse:
        stats = await db.get_stats()
        filters = await db.get_all_filters()
        runs = await db.list_scrape_runs(limit=12)
        connects_24h = await db.count_referral_actions_last_24h(["connect_sent"])
        dms_24h = await db.count_referral_actions_last_24h(["dm_sent"])
        p = matcher.profile
        return JSONResponse(
            {
                "telegram_connected": telegram_connected,
                "stats": stats,
                "filters": filters,
                "runs": runs,
                "cv": {
                    "skills": p.skills,
                    "roles": p.roles,
                    "seniority": p.seniority,
                },
                "outreach_caps": {
                    "connects_24h": connects_24h,
                    "max_connects": settings.max_daily_connects,
                    "dms_24h": dms_24h,
                    "max_dms": settings.max_daily_dms,
                    "active_hours": is_within_active_hours(),
                },
            }
        )

    @app.get("/api/admin/jobs")
    async def api_list_jobs(
        search: str = Query(default=""),
        status: str = Query(default="matched"),
        source: str = Query(default="all"),
        min_score: float = Query(default=0.0),
        remote_only: bool = Query(default=False),
        sort_by: str = Query(default="discovered_desc"),
        limit: int = Query(default=40, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
    ) -> JSONResponse:
        result = await db.list_jobs(
            search=search,
            status=status,
            source=source,
            min_score=min_score,
            remote_only=remote_only,
            sort_by=sort_by,
            limit=limit,
            offset=offset,
        )
        sources = await db.list_job_sources()
        return JSONResponse({**result, "sources": sources})

    @app.post("/api/admin/jobs/{job_id}/find-referrals")
    async def api_job_find_referrals(job_id: int) -> JSONResponse:
        job = await db.get_job_by_id(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Job not found")
        if not settings.serper_api_key.strip():
            return JSONResponse(
                {
                    "targets": [],
                    "note": "SERPER_API_KEY is not configured in .env yet.",
                }
            )
        job_data = {
            "job_id": extract_job_id(
                {
                    "job_id": job.get("external_id") or job_id,
                    "job_url": job.get("apply_url", ""),
                }
            ),
            "company_name": clean_company_name(str(job.get("company_name", ""))),
            "job_title": str(job.get("job_title", "")),
            "job_url": str(job.get("apply_url", "")),
            "location": normalize_search_location(str(job.get("location", ""))),
        }
        targets = await finder.find_referral_targets(job_data)
        await db.mark_job_referral_checked(job_id)
        return JSONResponse({"targets": targets, "job_data": job_data})

    @app.post("/api/admin/jobs/{job_id}/ban-company")
    async def api_job_ban_company(job_id: int) -> JSONResponse:
        job = await db.get_job_by_id(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Job not found")
        company = str(job.get("company_name", "")).strip()
        if not company:
            raise HTTPException(status_code=400, detail="Missing company name")
        await db.add_blacklist_rule("company", company, reason="Banned from Admin Panel")
        if scheduler is not None:
            await scheduler.reevaluate_all_jobs(discover_referrals=False)
        return JSONResponse({"company": company, "status": "banned"})

    @app.get("/api/admin/filters")
    async def api_get_filters() -> JSONResponse:
        return JSONResponse(
            {
                "filters": await db.get_all_filters(),
                "presets": await db.list_saved_filters(),
            }
        )

    @app.put("/api/admin/filters")
    async def api_update_filters(payload: Dict[str, Any] = Body(...)) -> JSONResponse:
        allowed_keys = {
            "min_cv_score",
            "remote_only",
            "block_polish_required",
            "english_only",
            "include_keywords",
            "exclude_keywords",
            "experience_levels",
            "enabled_sources",
            "alerts_paused",
        }
        for k, v in payload.items():
            if k in allowed_keys:
                await db.set_filter(k, v)
        return JSONResponse({"filters": await db.get_all_filters()})

    @app.post("/api/admin/filters/reevaluate")
    async def api_reevaluate_filters(payload: Dict[str, Any] = Body(default={})) -> JSONResponse:
        discover_refs = bool(payload.get("discover_referrals", True))
        if scheduler is None:
            raise HTTPException(status_code=503, detail="Scheduler not attached")
        summary = await scheduler.reevaluate_all_jobs(discover_referrals=discover_refs)
        return JSONResponse(summary)

    @app.post("/api/admin/filters/presets")
    async def api_create_preset(payload: Dict[str, Any] = Body(...)) -> JSONResponse:
        name = str(payload.get("name", "")).strip()
        if not name:
            raise HTTPException(status_code=400, detail="Preset name is required")
        config = payload.get("config") or {}
        activate = bool(payload.get("activate", True))
        reevaluate = bool(payload.get("reevaluate", True))
        run_scan = bool(payload.get("run_scan", False))

        preset_id = await db.create_or_update_saved_filter(name=name, config=config, activate=activate)
        reeval_res: Dict[str, Any] = {}
        scan_res: Dict[str, Any] = {}
        if scheduler is not None:
            if run_scan:
                scan_res = await scheduler.run_once()
            if reevaluate:
                reeval_res = await scheduler.reevaluate_all_jobs(discover_referrals=True)
        return JSONResponse(
            {
                "id": preset_id,
                "name": name,
                "reeval": reeval_res,
                "scan": scan_res,
            }
        )

    @app.post("/api/admin/filters/presets/{filter_id}/activate")
    async def api_activate_preset(
        filter_id: int,
        payload: Dict[str, Any] = Body(default={}),
    ) -> JSONResponse:
        activated = await db.activate_saved_filter(filter_id)
        if activated is None:
            raise HTTPException(status_code=404, detail="Saved filter preset not found")
        reeval_res: Dict[str, Any] = {}
        if scheduler is not None and payload.get("reevaluate", True):
            reeval_res = await scheduler.reevaluate_all_jobs(
                discover_referrals=bool(payload.get("discover_referrals", True))
            )
        return JSONResponse({"activated": activated, "reeval": reeval_res})

    @app.delete("/api/admin/filters/presets/{filter_id}")
    async def api_delete_preset(filter_id: int) -> JSONResponse:
        deleted = await db.delete_saved_filter(filter_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Preset not found")
        return JSONResponse({"deleted": True})

    @app.get("/api/admin/cv")
    async def api_get_cv() -> JSONResponse:
        p = matcher.profile
        return JSONResponse(
            {
                "skills": p.skills,
                "roles": p.roles,
                "seniority": p.seniority,
                "cv_file_path": matcher.cv_file_path,
            }
        )

    @app.post("/api/admin/cv/skills")
    async def api_update_cv_skills(payload: Dict[str, Any] = Body(...)) -> JSONResponse:
        skills = [str(s).strip() for s in (payload.get("skills") or []) if str(s).strip()]
        profile = matcher.update_skills(skills)
        reeval_res: Dict[str, Any] = {}
        if scheduler is not None and payload.get("reevaluate", True):
            reeval_res = await scheduler.reevaluate_all_jobs(discover_referrals=False)
        return JSONResponse({"skills": profile.skills, "reeval": reeval_res})

    @app.post("/api/admin/cv/upload")
    async def api_upload_cv(payload: Dict[str, Any] = Body(...)) -> JSONResponse:
        filename = str(payload.get("filename", "cv.txt")).strip()
        b64_data = str(payload.get("content_base64", ""))
        suffix = Path(filename).suffix.lower()
        if suffix not in (".pdf", ".txt", ".md", ".json"):
            raise HTTPException(status_code=400, detail="Unsupported CV format. Use .pdf, .txt, .md, or .json")
        try:
            raw_bytes = base64.b64decode(b64_data)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid base64 payload: {exc}") from exc

        dest = Path(settings.cv_file_path)
        if dest.suffix.lower() != suffix:
            dest = Path(f"cv{suffix}")
        dest.write_bytes(raw_bytes)
        matcher.cv_file_path = str(dest)
        profile = matcher.reload()

        reeval_res: Dict[str, Any] = {}
        if scheduler is not None and payload.get("reevaluate", True):
            reeval_res = await scheduler.reevaluate_all_jobs(discover_referrals=False)
        return JSONResponse(
            {
                "saved_path": str(dest),
                "skills": profile.skills,
                "roles": profile.roles,
                "seniority": profile.seniority,
                "reeval": reeval_res,
            }
        )

    @app.get("/api/admin/blacklist")
    async def api_get_blacklist() -> JSONResponse:
        return JSONResponse({"rules": await db.list_blacklist_rules(active_only=True)})

    @app.post("/api/admin/blacklist")
    async def api_add_blacklist(payload: Dict[str, Any] = Body(...)) -> JSONResponse:
        rule_type = str(payload.get("rule_type", "keyword")).strip().lower()
        pattern = str(payload.get("pattern", "")).strip()
        if not pattern:
            raise HTTPException(status_code=400, detail="Pattern is required")
        rid = await db.add_blacklist_rule(
            rule_type=rule_type,
            pattern=pattern,
            is_regex=bool(payload.get("is_regex", False)),
            reason=str(payload.get("reason", "Admin Panel")),
        )
        if scheduler is not None:
            await scheduler.reevaluate_all_jobs(discover_referrals=False)
        return JSONResponse({"id": rid})

    @app.delete("/api/admin/blacklist/{rule_id}")
    async def api_delete_blacklist(rule_id: int) -> JSONResponse:
        ok = await db.remove_blacklist_rule(rule_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Blacklist rule not found")
        return JSONResponse({"deleted": True})

    @app.get("/api/admin/referrals")
    async def api_list_referrals(
        status: str = Query(default="all"),
        search: str = Query(default=""),
        limit: int = Query(default=100, ge=1, le=300),
        offset: int = Query(default=0, ge=0),
    ) -> JSONResponse:
        data = await db.list_referrals(status=status, search=search, limit=limit, offset=offset)
        stats = await db.get_referral_stats()
        connects_24h = await db.count_referral_actions_last_24h(["connect_sent"])
        dms_24h = await db.count_referral_actions_last_24h(["dm_sent"])
        return JSONResponse(
            {
                **data,
                "stats": stats,
                "outreach_caps": {
                    "connects_24h": connects_24h,
                    "max_connects": settings.max_daily_connects,
                    "dms_24h": dms_24h,
                    "max_dms": settings.max_daily_dms,
                    "active_hours": is_within_active_hours(),
                },
            }
        )

    @app.post("/api/admin/referrals/discover")
    async def api_manual_discover_referrals(payload: Dict[str, Any] = Body(...)) -> JSONResponse:
        if not settings.serper_api_key.strip():
            return JSONResponse(
                {"targets": [], "note": "SERPER_API_KEY is not set in .env yet."}
            )
        job_data = {
            "job_id": extract_job_id(payload),
            "company_name": clean_company_name(str(payload.get("company_name", ""))),
            "job_title": str(payload.get("job_title", "")).strip(),
            "job_url": str(payload.get("job_url", "")).strip(),
            "location": normalize_search_location(str(payload.get("location", ""))),
        }
        targets = await finder.find_referral_targets(job_data)
        return JSONResponse({"targets": targets})

    @app.post("/api/admin/referrals/bulk-status")
    async def api_bulk_referrals_status(payload: Dict[str, Any] = Body(...)) -> JSONResponse:
        to_status = str(payload.get("to_status", "")).strip()
        from_status = payload.get("from_status")
        target_ids = payload.get("target_ids")
        if to_status not in ("discovered", "queued", "skipped", "connect_sent", "connected", "dm_sent", "failed"):
            raise HTTPException(status_code=400, detail="Invalid target status")
        updated = await db.bulk_update_referrals_status(
            to_status=to_status,
            target_ids=target_ids,
            from_status=str(from_status) if from_status else None,
        )
        return JSONResponse({"updated": updated})

    @app.patch("/api/admin/referrals/{target_id}")
    async def api_patch_referral(target_id: int, payload: Dict[str, Any] = Body(...)) -> JSONResponse:
        if "message_text" in payload:
            ok = await db.update_referral_message(target_id, str(payload["message_text"]))
            if not ok:
                raise HTTPException(status_code=404, detail="Referral target not found")
        if "status" in payload:
            st = str(payload["status"]).strip()
            if st not in ("discovered", "queued", "skipped", "connect_sent", "connected", "dm_sent", "failed"):
                raise HTTPException(status_code=400, detail="Invalid status")
            await db.update_referral_target_status(target_id, st)
        return JSONResponse({"updated": True})

    @app.get("/api/admin/companies")
    async def api_list_companies(
        search: str = Query(default=""),
        ats_type: str = Query(default="all"),
        active_only: bool = Query(default=False),
        limit: int = Query(default=50, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
    ) -> JSONResponse:
        return JSONResponse(
            await db.list_companies(
                search=search,
                ats_type=ats_type,
                active_only=active_only,
                limit=limit,
                offset=offset,
            )
        )

    @app.post("/api/admin/companies")
    async def api_upsert_company(payload: Dict[str, Any] = Body(...)) -> JSONResponse:
        name = str(payload.get("name", "")).strip()
        if not name:
            raise HTTPException(status_code=400, detail="Company name is required")
        career_url = str(payload.get("career_url", "")).strip()
        ats_type = str(payload.get("ats_type", "generic")).strip().lower()
        ats_slug = str(payload.get("ats_slug", "")).strip()
        if ats_type == "generic" and career_url:
            det_t, det_s = detect_ats_from_url(career_url)
            if det_t:
                ats_type = det_t
                ats_slug = det_s or ats_slug
        cid = await db.upsert_company(
            name=name,
            domain=str(payload.get("domain", "")),
            ats_type=ats_type,
            ats_slug=ats_slug,
            career_url=career_url,
        )
        return JSONResponse({"id": cid})

    @app.post("/api/admin/companies/import")
    async def api_import_companies(payload: Dict[str, Any] = Body(...)) -> JSONResponse:
        raw = str(payload.get("payload", "")).strip()
        if not raw:
            raise HTTPException(status_code=400, detail="Empty import payload")
        records: List[Dict[str, Any]] = []
        if raw.startswith("["):
            try:
                data = json.loads(raw)
                if isinstance(data, list):
                    for item in data:
                        if isinstance(item, dict) and item.get("name"):
                            records.append(item)
            except json.JSONDecodeError as exc:
                raise HTTPException(status_code=400, detail=f"Invalid JSON: {exc}") from exc
        else:
            reader = csv.DictReader(io.StringIO(raw))
            for row in reader:
                if row.get("name"):
                    records.append(dict(row))
        imported = await db.bulk_upsert_companies(records)
        return JSONResponse({"imported": imported})

    @app.patch("/api/admin/companies/{company_id}")
    async def api_toggle_company(company_id: int, payload: Dict[str, Any] = Body(...)) -> JSONResponse:
        ok = await db.toggle_company_active(company_id, bool(payload.get("is_active", True)))
        if not ok:
            raise HTTPException(status_code=404, detail="Company not found")
        return JSONResponse({"updated": True})

    @app.post("/api/admin/actions/scan")
    async def api_action_scan() -> JSONResponse:
        if scheduler is None:
            raise HTTPException(status_code=503, detail="Scheduler not attached")
        res = await scheduler.run_once()
        return JSONResponse(res)

    @app.post("/api/admin/actions/seed")
    async def api_action_seed() -> JSONResponse:
        if seeder is None:
            raise HTTPException(status_code=503, detail="Seeder not attached")
        res = await seeder.run_full_seed(probe_limit=150)
        return JSONResponse(res)

    @app.post("/api/admin/actions/probe-ats")
    async def api_action_probe() -> JSONResponse:
        if seeder is None:
            raise HTTPException(status_code=503, detail="Seeder not attached")
        probed = await seeder.probe_companies_for_ats(limit=200)
        return JSONResponse({"probed": probed})

    return app


def _render_mini_app_html(job: Dict[str, Any]) -> str:
    title = html.escape(str(job.get("job_title", "Job Posting")))
    company = html.escape(str(job.get("company_name", "")))
    location = html.escape(str(job.get("location", "Poland")))
    source = html.escape(str(job.get("source_name", "")))
    published = html.escape(str(job.get("published_at") or job.get("discovered_at") or ""))
    experience = html.escape(str(job.get("experience_level") or "Not specified"))
    salary = html.escape(str(job.get("salary") or "Not disclosed"))
    apply_url = html.escape(str(job.get("apply_url", "#")), quote=True)
    score = float(job.get("cv_match_score", 0.0))
    skills = job.get("matched_skills") or []
    skills_html = "".join(
        f'<span class="skill-pill">{html.escape(str(s))}</span>' for s in skills
    ) or '<span class="muted">No specific CV skill tags matched</span>'

    raw_description = str(job.get("description_text", ""))
    escaped_description = html.escape(raw_description)

    full_copy_payload = (
        f"{job.get('job_title', '')} — {job.get('company_name', '')}\n"
        f"Location: {job.get('location', 'Poland')}\n"
        f"Experience: {job.get('experience_level') or 'N/A'}\n"
        f"Salary: {job.get('salary') or 'N/A'}\n"
        f"Source: {job.get('source_name', '')}\n"
        f"Published: {job.get('published_at') or job.get('discovered_at') or ''}\n"
        f"Apply URL: {job.get('apply_url', '')}\n"
        f"{'-' * 48}\n\n"
        f"{raw_description}"
    )
    copy_payload_json = json.dumps(full_copy_payload)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no" />
  <title>{title} - {company}</title>
  <script src="https://telegram.org/js/telegram-web-app.js"></script>
  <style>
    :root {{
      --bg: var(--tg-theme-bg-color, #0f172a);
      --card: var(--tg-theme-secondary-bg-color, #1e293b);
      --text: var(--tg-theme-text-color, #f8fafc);
      --muted: var(--tg-theme-hint-color, #94a3b8);
      --accent: var(--tg-theme-button-color, #3b82f6);
      --accent-text: var(--tg-theme-button-text-color, #ffffff);
      --border: rgba(148, 163, 184, 0.2);
      --success: #10b981;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      padding: 16px 16px 92px;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Inter, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.55;
    }}
    .card {{
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 16px;
      margin-bottom: 14px;
    }}
    h1 {{
      font-size: 1.25rem;
      margin: 0 0 6px;
      line-height: 1.3;
    }}
    .company {{
      font-size: 1rem;
      font-weight: 600;
      color: var(--accent);
      margin-bottom: 12px;
    }}
    .meta-grid {{
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 8px;
      font-size: 0.85rem;
    }}
    .meta-item {{
      background: rgba(15, 23, 42, 0.25);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 8px 10px;
    }}
    .meta-label {{
      display: block;
      font-size: 0.72rem;
      color: var(--muted);
      text-transform: uppercase;
      letter-spacing: 0.04em;
    }}
    .score-badge {{
      display: inline-block;
      padding: 4px 10px;
      border-radius: 999px;
      background: rgba(16, 185, 129, 0.16);
      color: #34d399;
      font-weight: 700;
      font-size: 0.85rem;
      margin-bottom: 10px;
    }}
    .skills-wrap {{
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
      margin-top: 8px;
    }}
    .skill-pill {{
      background: rgba(59, 130, 246, 0.16);
      border: 1px solid rgba(59, 130, 246, 0.35);
      color: var(--text);
      border-radius: 999px;
      padding: 3px 10px;
      font-size: 0.78rem;
      font-weight: 500;
    }}
    .muted {{ color: var(--muted); font-size: 0.85rem; }}
    .desc-box {{
      white-space: pre-wrap;
      word-break: break-word;
      font-size: 0.92rem;
      margin-top: 8px;
    }}
    .sticky-bar {{
      position: fixed;
      left: 0;
      right: 0;
      bottom: 0;
      padding: 12px 16px;
      background: var(--bg);
      border-top: 1px solid var(--border);
      display: flex;
      gap: 10px;
      z-index: 50;
    }}
    .btn {{
      flex: 1;
      border: none;
      border-radius: 12px;
      padding: 13px 14px;
      font-size: 0.95rem;
      font-weight: 600;
      cursor: pointer;
      text-align: center;
      text-decoration: none;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      gap: 6px;
    }}
    .btn-primary {{
      background: var(--accent);
      color: var(--accent-text);
    }}
    .btn-secondary {{
      background: var(--card);
      color: var(--text);
      border: 1px solid var(--border);
    }}
    .btn-copied {{
      background: var(--success) !important;
      color: #ffffff !important;
    }}
  </style>
</head>
<body>
  <div class="card">
    <div class="score-badge">CV Match: {score:.1f}%</div>
    <h1>{title}</h1>
    <div class="company">{company}</div>
    <div class="meta-grid">
      <div class="meta-item"><span class="meta-label">Location</span>{location}</div>
      <div class="meta-item"><span class="meta-label">Experience</span>{experience}</div>
      <div class="meta-item"><span class="meta-label">Salary</span>{salary}</div>
      <div class="meta-item"><span class="meta-label">Source</span>{source}</div>
    </div>
    <div class="meta-item" style="margin-top: 8px;">
      <span class="meta-label">Published (UTC)</span>{published}
    </div>
    <div class="skills-wrap">{skills_html}</div>
  </div>

  <div class="card">
    <span class="meta-label">About this job (Full Text)</span>
    <div id="jobDescription" class="desc-box">{escaped_description}</div>
  </div>

  <div class="sticky-bar">
    <button id="copyBtn" class="btn btn-primary" type="button">Copy Full Job Text</button>
    <a class="btn btn-secondary" href="{apply_url}" target="_blank" rel="noopener noreferrer">Apply</a>
  </div>

  <script>
    (function () {{
      const tg = window.Telegram && window.Telegram.WebApp;
      if (tg) {{
        tg.ready();
        tg.expand();
      }}
      const fullText = {copy_payload_json};
      const copyBtn = document.getElementById("copyBtn");

      function markCopied() {{
        copyBtn.textContent = "Copied to Clipboard!";
        copyBtn.classList.add("btn-copied");
        if (tg && tg.HapticFeedback) {{
          tg.HapticFeedback.notificationOccurred("success");
        }}
        setTimeout(() => {{
          copyBtn.textContent = "Copy Full Job Text";
          copyBtn.classList.remove("btn-copied");
        }}, 2200);
      }}

      function fallbackCopy(text) {{
        const ta = document.createElement("textarea");
        ta.value = text;
        ta.style.position = "fixed";
        ta.style.left = "-9999px";
        document.body.appendChild(ta);
        ta.focus();
        ta.select();
        try {{
          document.execCommand("copy");
          markCopied();
        }} catch (e) {{
          alert("Copy failed. Please select text manually.");
        }}
        document.body.removeChild(ta);
      }}

      copyBtn.addEventListener("click", async function () {{
        if (navigator.clipboard && navigator.clipboard.writeText) {{
          try {{
            await navigator.clipboard.writeText(fullText);
            markCopied();
            return;
          }} catch (e) {{}}
        }}
        fallbackCopy(fullText);
      }});
    }})();
  </script>
</body>
</html>
"""
