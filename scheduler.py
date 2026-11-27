"""Main async orchestrator running scraping, filtering, CV matching, deduplication & alerting every 10-15 min."""

from __future__ import annotations

import asyncio
import logging
import random
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from blacklist_engine import BlacklistEngine
from company_seeder import CompanySeeder
from config import Settings
from cv_matcher import CVMatcher
from database import Database, compute_canonical_key, compute_job_hash
from referral_finder import (
    ReferralFinder,
    clean_company_name,
    extract_job_id,
    normalize_search_location,
)
from scrapers.ats_scrapers import scrape_company_ats
from scrapers.base import AsyncHttpClient, DiscoveredCompany, JobPosting
from scrapers.generic_career import scrape_generic_career_page
from scrapers.job_boards import scrape_all_job_boards
from telegram_bot import TelegramBotManager

logger = logging.getLogger(__name__)


class JobScheduler:
    """Periodic async job monitoring orchestrator with jitter and deduplication."""

    def __init__(
        self,
        settings: Settings,
        db: Database,
        http_client: AsyncHttpClient,
        cv_matcher: CVMatcher,
        blacklist_engine: BlacklistEngine,
        notifier: TelegramBotManager,
        seeder: CompanySeeder,
        referral_finder: Optional[ReferralFinder] = None,
    ) -> None:
        self.settings = settings
        self.db = db
        self.client = http_client
        self.cv_matcher = cv_matcher
        self.blacklist_engine = blacklist_engine
        self.notifier = notifier
        self.seeder = seeder
        self.referral_finder = referral_finder

        self._stop_event = asyncio.Event()
        self._run_lock = asyncio.Lock()
        self._last_seed_at: Optional[datetime] = None

    def stop(self) -> None:
        """Signal the scheduler loop to terminate gracefully."""
        self._stop_event.set()

    async def run_once(self) -> Dict[str, Any]:
        """Execute one full monitoring pass across all job boards & active companies."""
        if self._run_lock.locked():
            logger.info("Scrape cycle already running; skipping overlapping trigger.")
            return {"status": "skipped_already_running"}

        async with self._run_lock:
            run_id = await self.db.start_scrape_run()
            companies_checked = 0
            boards_checked = 7
            jobs_discovered = 0
            jobs_matched = 0
            jobs_notified = 0
            errors_count = 0

            try:
                user_filters = await self.db.get_all_filters()
                blacklist_rules = await self.db.list_blacklist_rules(active_only=True)
                min_cv_score = float(user_filters.get("min_cv_score", self.settings.min_cv_match_score))

                # 1. Scrape all job boards + due company career pages concurrently
                due_companies = await self.db.get_due_companies(limit=self.settings.company_batch_size)
                logger.info(
                    "Starting scrape run #%d: %d active companies + %d job boards",
                    run_id,
                    len(due_companies),
                    boards_checked,
                )

                board_task = asyncio.create_task(scrape_all_job_boards(self.client))
                company_tasks = [self._scrape_single_company(comp) for comp in due_companies]

                company_results = await asyncio.gather(*company_tasks, return_exceptions=True)
                board_jobs, discovered_companies, board_errors = await board_task
                errors_count += board_errors

                all_postings: List[JobPosting] = list(board_jobs)
                for res in company_results:
                    companies_checked += 1
                    if isinstance(res, Exception):
                        errors_count += 1
                    elif isinstance(res, list):
                        all_postings.extend(res)

                # 2. Persist newly discovered companies from boards into SQLite
                if discovered_companies:
                    await self._save_discovered_companies(discovered_companies)

                # 3. Deduplicate, filter, score CV match, and store jobs
                jobs_discovered = len(all_postings)
                for posting in all_postings:
                    try:
                        job_id, is_allowed = await self._process_posting(
                            posting=posting,
                            user_filters=user_filters,
                            blacklist_rules=blacklist_rules,
                            min_cv_score=min_cv_score,
                        )
                        if job_id is not None and is_allowed:
                            jobs_matched += 1
                    except Exception as exc:
                        errors_count += 1
                        logger.debug("Error processing posting '%s': %s", posting.job_title, exc)

                # 4. Dispatch pending Telegram notifications (if Telegram is configured & active)
                telegram_ready = bool(self.notifier.bot and self.settings.telegram_chat_id)
                if telegram_ready and not user_filters.get("alerts_paused", False):
                    pending = await self.db.get_pending_notifications(limit=60)
                    for job_row in pending:
                        if self._stop_event.is_set():
                            break
                        msg_id = await self.notifier.send_job_alert(job_row)
                        if msg_id is not None:
                            jobs_notified += 1

                # 5. Run Referral Discovery for all matched jobs not yet checked
                #    (Decoupled from Telegram so local-only mode still discovers referrals!)
                if self.referral_finder is not None and self.settings.referral_discovery_enabled:
                    ref_jobs = await self.db.get_jobs_needing_referrals(limit=40)
                    for job_row in ref_jobs:
                        if self._stop_event.is_set():
                            break
                        await self._trigger_referral_discovery(job_row)

                await self.db.finish_scrape_run(
                    run_id=run_id,
                    companies_checked=companies_checked,
                    boards_checked=boards_checked,
                    jobs_discovered=jobs_discovered,
                    jobs_matched=jobs_matched,
                    jobs_notified=jobs_notified,
                    errors_count=errors_count,
                    status="completed",
                )
                summary = {
                    "run_id": run_id,
                    "companies_checked": companies_checked,
                    "boards_checked": boards_checked,
                    "jobs_discovered": jobs_discovered,
                    "jobs_matched": jobs_matched,
                    "jobs_notified": jobs_notified,
                    "errors_count": errors_count,
                }
                logger.info("Scrape run #%d finished: %s", run_id, summary)
                return summary

            except Exception as exc:
                errors_count += 1
                logger.exception("Scrape run #%d failed: %s", run_id, exc)
                await self.db.finish_scrape_run(
                    run_id=run_id,
                    companies_checked=companies_checked,
                    boards_checked=boards_checked,
                    jobs_discovered=jobs_discovered,
                    jobs_matched=jobs_matched,
                    jobs_notified=jobs_notified,
                    errors_count=errors_count,
                    status="failed",
                )
                return {"run_id": run_id, "status": "failed", "error": str(exc)}

    async def _trigger_referral_discovery(self, job_row: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Run external Google X-Ray referral discovery for a matched job (local or Telegram mode)."""
        job_db_id = int(job_row["id"])
        if self.referral_finder is None or not self.settings.referral_discovery_enabled:
            return []
        if not self.settings.serper_api_key.strip():
            await self.db.mark_job_referral_checked(job_db_id)
            return []
        try:
            job_data = {
                "job_id": extract_job_id(
                    {
                        "job_id": job_row.get("external_id") or job_db_id,
                        "job_url": job_row.get("apply_url", ""),
                    }
                ),
                "company_name": clean_company_name(str(job_row.get("company_name", ""))),
                "job_title": str(job_row.get("job_title", "")),
                "job_url": str(job_row.get("apply_url", "")),
                "location": normalize_search_location(str(job_row.get("location", ""))),
            }
            targets = await self.referral_finder.find_referral_targets(job_data)
            await self.db.mark_job_referral_checked(job_db_id)
            if targets and self.notifier.bot and self.settings.telegram_chat_id:
                await self.notifier.send_referral_alert(
                    job_data=job_data,
                    targets=targets,
                    thread_id=job_row.get("telegram_thread_id"),
                )
            return targets
        except Exception as exc:
            logger.warning("Referral discovery failed for job %s: %s", job_db_id, exc)
            return []

    async def reevaluate_all_jobs(self, discover_referrals: bool = True) -> Dict[str, int]:
        """Re-evaluate all stored jobs against current filters, CV skills, and blacklists."""
        user_filters = await self.db.get_all_filters()
        blacklist_rules = await self.db.list_blacklist_rules(active_only=True)
        min_cv_score = float(user_filters.get("min_cv_score", self.settings.min_cv_match_score))
        jobs = await self.db.get_all_jobs_for_reeval(limit=5000)

        matched_count = 0
        filtered_count = 0
        referrals_added = 0

        for j in jobs:
            trust_pl = str(j.get("source_name", "")).lower() in (
                "just join it",
                "no fluff jobs",
                "pracuj.pl",
                "theprotocol.it",
                "bulldogjob",
                "indeed",
                "linkedin",
                "traffit",
                "erecruiter",
            )
            decision = self.blacklist_engine.evaluate(
                source_name=str(j.get("source_name", "")),
                company_name=str(j.get("company_name", "")),
                job_title=str(j.get("job_title", "")),
                location=str(j.get("location", "")),
                apply_url=str(j.get("apply_url", "")),
                description_text=str(j.get("description_text", "")),
                is_remote=bool(j.get("is_remote")),
                experience_level=str(j.get("experience_level", "")),
                user_filters=user_filters,
                blacklist_rules=blacklist_rules,
                trust_source_poland=trust_pl,
            )
            match_res = self.cv_matcher.score_job(
                job_title=str(j.get("job_title", "")),
                description_text=str(j.get("description_text", "")),
                experience_level=str(j.get("experience_level", "")),
            )
            is_filtered_out = not decision.allowed
            filter_reason = decision.reason
            if not is_filtered_out and match_res.score < min_cv_score:
                is_filtered_out = True
                filter_reason = f"CV match score {match_res.score:.1f}% < threshold {min_cv_score:.1f}%"

            await self.db.update_job_evaluation(
                job_id=int(j["id"]),
                cv_match_score=match_res.score,
                matched_skills=match_res.matched_skills,
                language=decision.language,
                is_filtered_out=is_filtered_out,
                filter_reason=filter_reason,
            )
            if is_filtered_out:
                filtered_count += 1
            else:
                matched_count += 1

        if discover_referrals and self.referral_finder is not None and self.settings.referral_discovery_enabled:
            need_refs = await self.db.get_jobs_needing_referrals(limit=25)
            for job_row in need_refs:
                targets = await self._trigger_referral_discovery(job_row)
                referrals_added += len(targets)

        return {
            "total_evaluated": len(jobs),
            "matched": matched_count,
            "filtered_out": filtered_count,
            "referrals_added": referrals_added,
        }

    async def _scrape_single_company(self, company: Dict[str, Any]) -> List[JobPosting]:
        cid = int(company["id"])
        ats_type = str(company.get("ats_type", "generic")).lower()
        ats_slug = str(company.get("ats_slug", "")).strip()
        try:
            if ats_type != "generic" and ats_slug:
                jobs = await scrape_company_ats(self.client, company)
            else:
                jobs = await scrape_generic_career_page(self.client, company)
            await self.db.mark_company_checked(cid, success=True, jobs_found=len(jobs))
            return jobs
        except Exception as exc:
            await self.db.mark_company_checked(cid, success=False, error_message=str(exc))
            return []

    async def _save_discovered_companies(self, discovered: List[DiscoveredCompany]) -> None:
        rows = [
            {
                "name": c.name,
                "domain": c.domain,
                "ats_type": c.ats_type,
                "ats_slug": c.ats_slug,
                "career_url": c.career_url,
                "priority": 60 if c.ats_type != "generic" else 110,
            }
            for c in discovered
            if c.name
        ]
        if rows:
            await self.db.bulk_upsert_companies(rows)

    async def _process_posting(
        self,
        *,
        posting: JobPosting,
        user_filters: Dict[str, Any],
        blacklist_rules: List[Dict[str, Any]],
        min_cv_score: float,
    ) -> tuple[Optional[int], bool]:
        job_hash = compute_job_hash(
            source_name=posting.source_name,
            external_id=posting.external_id,
            company_name=posting.company_name,
            job_title=posting.job_title,
            apply_url=posting.apply_url,
        )
        canonical_key = compute_canonical_key(posting.company_name, posting.job_title)

        if await self.db.job_exists(job_hash, canonical_key):
            return None, False

        decision = self.blacklist_engine.evaluate(
            source_name=posting.source_name,
            company_name=posting.company_name,
            job_title=posting.job_title,
            location=posting.location,
            apply_url=posting.apply_url,
            description_text=posting.description_text,
            is_remote=posting.is_remote,
            experience_level=posting.experience_level,
            user_filters=user_filters,
            blacklist_rules=blacklist_rules,
            trust_source_poland=posting.trust_source_poland,
        )

        match_res = self.cv_matcher.score_job(
            job_title=posting.job_title,
            description_text=posting.description_text,
            experience_level=posting.experience_level,
        )

        is_filtered_out = not decision.allowed
        filter_reason = decision.reason
        if not is_filtered_out and match_res.score < min_cv_score:
            is_filtered_out = True
            filter_reason = f"CV match score {match_res.score:.1f}% < threshold {min_cv_score:.1f}%"

        job_id = await self.db.insert_job(
            {
                "job_hash": job_hash,
                "canonical_key": canonical_key,
                "external_id": posting.external_id,
                "source_name": posting.source_name,
                "company_id": posting.company_id,
                "company_name": posting.company_name,
                "job_title": posting.job_title,
                "location": posting.location,
                "is_remote": posting.is_remote,
                "experience_level": posting.experience_level or match_res.detected_seniority,
                "salary": posting.salary,
                "published_at": posting.published_at,
                "apply_url": posting.apply_url,
                "description_text": posting.description_text,
                "language": decision.language,
                "cv_match_score": match_res.score,
                "matched_skills": match_res.matched_skills,
                "is_filtered_out": is_filtered_out,
                "filter_reason": filter_reason,
            }
        )
        return job_id, not is_filtered_out

    async def start_loop(self) -> None:
        """Run periodic scraping + periodic company seeding until stopped."""
        if self.settings.auto_seed_on_startup:
            active_count = await self.db.get_company_count(active_only=True)
            if active_count < 20:
                logger.info("Initial startup company seed triggered (active=%d)...", active_count)
                try:
                    await self.seeder.run_full_seed(probe_limit=100)
                except Exception as exc:
                    logger.warning("Startup seeding encountered an issue: %s", exc)
            self._last_seed_at = datetime.now(timezone.utc)

        while not self._stop_event.is_set():
            # Periodic seeder refresh every SEEDER_INTERVAL_HOURS
            now = datetime.now(timezone.utc)
            if (
                self._last_seed_at is None
                or (now - self._last_seed_at) >= timedelta(hours=self.settings.seeder_interval_hours)
            ):
                try:
                    await self.seeder.run_full_seed(probe_limit=100)
                except Exception as exc:
                    logger.warning("Periodic company seeding failed: %s", exc)
                self._last_seed_at = datetime.now(timezone.utc)

            await self.run_once()

            base_seconds = self.settings.poll_interval_minutes * 60
            jitter = random.uniform(0, float(self.settings.poll_jitter_seconds))
            sleep_for = base_seconds + jitter
            logger.info("Next poll scheduled in %.1f seconds.", sleep_for)
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=sleep_for)
            except asyncio.TimeoutError:
                continue
