"""Async SQLite (WAL mode) persistence layer for Poland Job Hunter."""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
from urllib.parse import urlparse

import aiosqlite


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


def normalize_text_key(value: str) -> str:
    """Normalize a string for deduplication and lookup keys."""
    cleaned = re.sub(r"[^a-z0-9]+", " ", (value or "").lower()).strip()
    return re.sub(r"\s+", " ", cleaned)


def canonical_url_key(url: str) -> str:
    """Strip tracking query parameters from URLs for deduplication."""
    if not url:
        return ""
    parsed = urlparse(url.strip())
    host = parsed.netloc.lower().removeprefix("www.")
    path = parsed.path.rstrip("/").lower()
    return f"{host}{path}"


def compute_job_hash(
    source_name: str,
    external_id: str,
    company_name: str,
    job_title: str,
    apply_url: str,
) -> str:
    """Compute a deterministic SHA-256 hash for job deduplication."""
    if external_id and source_name:
        raw = f"{source_name.lower()}::{external_id.strip()}"
    else:
        raw = (
            f"{normalize_text_key(company_name)}::"
            f"{normalize_text_key(job_title)}::"
            f"{canonical_url_key(apply_url)}"
        )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def compute_canonical_key(company_name: str, job_title: str) -> str:
    """Compute cross-board deduplication key for same company + title."""
    return f"{normalize_text_key(company_name)}::{normalize_text_key(job_title)}"


DEFAULT_USER_FILTERS: Dict[str, Any] = {
    "min_cv_score": 25.0,
    "remote_only": False,
    "block_polish_required": True,
    "english_only": True,
    "include_keywords": [],
    "exclude_keywords": [],
    "experience_levels": [],
    "enabled_sources": [],
    "alerts_paused": False,
}


class Database:
    """Async SQLite database wrapper configured for high-concurrency WAL access."""

    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        self._conn: Optional[aiosqlite.Connection] = None
        self._write_lock = asyncio.Lock()

    async def connect(self) -> None:
        """Open SQLite connection, enable WAL mode, and ensure schema exists."""
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(self.db_path, timeout=30.0)
        self._conn.row_factory = aiosqlite.Row
        await self._conn.execute("PRAGMA journal_mode=WAL;")
        await self._conn.execute("PRAGMA synchronous=NORMAL;")
        await self._conn.execute("PRAGMA foreign_keys=ON;")
        await self._conn.execute("PRAGMA busy_timeout=15000;")
        await self._conn.execute("PRAGMA temp_store=MEMORY;")
        await self._conn.execute("PRAGMA cache_size=-32000;")
        await self.init_schema()

    async def close(self) -> None:
        """Close the SQLite connection cleanly."""
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    @property
    def conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("Database is not connected. Call await db.connect() first.")
        return self._conn

    async def init_schema(self) -> None:
        """Create all tables and performance indexes if they do not exist."""
        schema_sql = """
        CREATE TABLE IF NOT EXISTS companies (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            normalized_name TEXT NOT NULL UNIQUE,
            domain TEXT DEFAULT '',
            ats_type TEXT DEFAULT 'generic',
            ats_slug TEXT DEFAULT '',
            career_url TEXT DEFAULT '',
            is_active INTEGER NOT NULL DEFAULT 1,
            priority INTEGER NOT NULL DEFAULT 100,
            last_checked_at TEXT,
            last_success_at TEXT,
            error_count INTEGER NOT NULL DEFAULT 0,
            last_error TEXT DEFAULT '',
            jobs_found_total INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_companies_active_checked
            ON companies(is_active, last_checked_at, priority);
        CREATE INDEX IF NOT EXISTS idx_companies_ats
            ON companies(ats_type, ats_slug);
        CREATE INDEX IF NOT EXISTS idx_companies_domain
            ON companies(domain);

        CREATE TABLE IF NOT EXISTS jobs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            job_hash TEXT NOT NULL UNIQUE,
            canonical_key TEXT NOT NULL,
            external_id TEXT DEFAULT '',
            source_name TEXT NOT NULL,
            company_id INTEGER REFERENCES companies(id) ON DELETE SET NULL,
            company_name TEXT NOT NULL,
            job_title TEXT NOT NULL,
            location TEXT DEFAULT '',
            is_remote INTEGER NOT NULL DEFAULT 0,
            experience_level TEXT DEFAULT '',
            salary TEXT DEFAULT '',
            published_at TEXT DEFAULT '',
            discovered_at TEXT NOT NULL,
            apply_url TEXT NOT NULL,
            description_text TEXT NOT NULL,
            description_preview TEXT DEFAULT '',
            language TEXT DEFAULT 'unknown',
            cv_match_score REAL NOT NULL DEFAULT 0.0,
            matched_skills TEXT NOT NULL DEFAULT '[]',
            is_filtered_out INTEGER NOT NULL DEFAULT 0,
            filter_reason TEXT DEFAULT '',
            notified_at TEXT,
            telegram_message_id INTEGER,
            telegram_thread_id INTEGER,
            referral_checked_at TEXT
        );

        CREATE INDEX IF NOT EXISTS idx_jobs_canonical_discovered
            ON jobs(canonical_key, discovered_at);
        CREATE INDEX IF NOT EXISTS idx_jobs_discovered
            ON jobs(discovered_at DESC);
        CREATE INDEX IF NOT EXISTS idx_jobs_notified
            ON jobs(notified_at, is_filtered_out);
        CREATE INDEX IF NOT EXISTS idx_jobs_company
            ON jobs(company_name, source_name);

        CREATE TABLE IF NOT EXISTS blacklist_rules (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            rule_type TEXT NOT NULL,
            pattern TEXT NOT NULL,
            is_regex INTEGER NOT NULL DEFAULT 0,
            reason TEXT DEFAULT '',
            is_active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            UNIQUE(rule_type, pattern)
        );

        CREATE INDEX IF NOT EXISTS idx_blacklist_active
            ON blacklist_rules(is_active, rule_type);

        CREATE TABLE IF NOT EXISTS user_filters (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            filter_key TEXT NOT NULL UNIQUE,
            filter_value TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS saved_filters (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            config_json TEXT NOT NULL,
            is_active INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS telegram_topics (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            topic_key TEXT NOT NULL UNIQUE,
            topic_name TEXT NOT NULL,
            thread_id INTEGER NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS scrape_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            started_at TEXT NOT NULL,
            finished_at TEXT,
            companies_checked INTEGER NOT NULL DEFAULT 0,
            boards_checked INTEGER NOT NULL DEFAULT 0,
            jobs_discovered INTEGER NOT NULL DEFAULT 0,
            jobs_matched INTEGER NOT NULL DEFAULT 0,
            jobs_notified INTEGER NOT NULL DEFAULT 0,
            errors_count INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'running'
        );

        CREATE TABLE IF NOT EXISTS referral_targets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            job_id TEXT,
            company_name TEXT NOT NULL,
            job_title TEXT NOT NULL,
            job_url TEXT NOT NULL,
            tier TEXT NOT NULL,
            full_name TEXT,
            headline TEXT,
            linkedin_url TEXT UNIQUE NOT NULL,
            status TEXT DEFAULT 'discovered',
            message_text TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE INDEX IF NOT EXISTS idx_referral_status_updated
            ON referral_targets(status, updated_at);
        CREATE INDEX IF NOT EXISTS idx_referral_job_id
            ON referral_targets(job_id, status);
        """
        async with self._write_lock:
            await self.conn.executescript(schema_sql)
            # Safe migration for existing DBs missing referral_checked_at
            cur = await self.conn.execute("PRAGMA table_info(jobs)")
            cols = {str(r["name"]) for r in await cur.fetchall()}
            if "referral_checked_at" not in cols:
                await self.conn.execute("ALTER TABLE jobs ADD COLUMN referral_checked_at TEXT")
            await self.conn.commit()
        await self.ensure_default_filters()

    async def ensure_default_filters(self) -> None:
        """Seed default user filter keys if missing."""
        now = utc_now_iso()
        async with self._write_lock:
            for key, value in DEFAULT_USER_FILTERS.items():
                await self.conn.execute(
                    """
                    INSERT OR IGNORE INTO user_filters (filter_key, filter_value, updated_at)
                    VALUES (?, ?, ?)
                    """,
                    (key, json.dumps(value), now),
                )
            await self.conn.commit()

    # ------------------------------------------------------------------
    # Company Operations
    # ------------------------------------------------------------------

    async def upsert_company(
        self,
        name: str,
        domain: str = "",
        ats_type: str = "generic",
        ats_slug: str = "",
        career_url: str = "",
        is_active: bool = True,
        priority: int = 100,
    ) -> int:
        """Insert or update a single company and return its row ID."""
        norm = normalize_text_key(name)
        if not norm:
            raise ValueError("Company name cannot be empty.")
        now = utc_now_iso()
        async with self._write_lock:
            await self.conn.execute(
                """
                INSERT INTO companies (
                    name, normalized_name, domain, ats_type, ats_slug, career_url,
                    is_active, priority, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(normalized_name) DO UPDATE SET
                    domain = CASE WHEN excluded.domain != '' THEN excluded.domain ELSE companies.domain END,
                    ats_type = CASE
                        WHEN companies.ats_type = 'generic' AND excluded.ats_type != 'generic' THEN excluded.ats_type
                        WHEN excluded.ats_type != 'generic' AND excluded.ats_slug != '' THEN excluded.ats_type
                        ELSE companies.ats_type
                    END,
                    ats_slug = CASE WHEN excluded.ats_slug != '' THEN excluded.ats_slug ELSE companies.ats_slug END,
                    career_url = CASE WHEN excluded.career_url != '' THEN excluded.career_url ELSE companies.career_url END,
                    priority = MIN(companies.priority, excluded.priority),
                    updated_at = excluded.updated_at
                """,
                (
                    name.strip(),
                    norm,
                    domain.strip().lower(),
                    ats_type.strip().lower() or "generic",
                    ats_slug.strip(),
                    career_url.strip(),
                    1 if is_active else 0,
                    priority,
                    now,
                    now,
                ),
            )
            await self.conn.commit()
            cur = await self.conn.execute(
                "SELECT id FROM companies WHERE normalized_name = ?",
                (norm,),
            )
            row = await cur.fetchone()
            return int(row["id"])

    async def bulk_upsert_companies(self, companies: Sequence[Dict[str, Any]]) -> int:
        """Batch upsert hundreds or thousands of companies efficiently."""
        if not companies:
            return 0
        now = utc_now_iso()
        deduped: Dict[str, Tuple[Any, ...]] = {}
        for c in companies:
            name = str(c.get("name", "")).strip()
            norm = normalize_text_key(name)
            if not norm:
                continue
            deduped[norm] = (
                name,
                norm,
                str(c.get("domain", "")).strip().lower(),
                str(c.get("ats_type", "generic")).strip().lower() or "generic",
                str(c.get("ats_slug", "")).strip(),
                str(c.get("career_url", "")).strip(),
                1 if c.get("is_active", True) else 0,
                int(c.get("priority", 100)),
                now,
                now,
            )

        rows = list(deduped.values())
        if not rows:
            return 0

        async with self._write_lock:
            await self.conn.executemany(
                """
                INSERT INTO companies (
                    name, normalized_name, domain, ats_type, ats_slug, career_url,
                    is_active, priority, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(normalized_name) DO UPDATE SET
                    domain = CASE WHEN excluded.domain != '' THEN excluded.domain ELSE companies.domain END,
                    ats_type = CASE
                        WHEN companies.ats_type = 'generic' AND excluded.ats_type != 'generic' THEN excluded.ats_type
                        WHEN excluded.ats_type != 'generic' AND excluded.ats_slug != '' THEN excluded.ats_type
                        ELSE companies.ats_type
                    END,
                    ats_slug = CASE WHEN excluded.ats_slug != '' THEN excluded.ats_slug ELSE companies.ats_slug END,
                    career_url = CASE WHEN excluded.career_url != '' THEN excluded.career_url ELSE companies.career_url END,
                    priority = MIN(companies.priority, excluded.priority),
                    updated_at = excluded.updated_at
                """,
                rows,
            )
            await self.conn.commit()
        return len(rows)

    async def get_due_companies(self, limit: int = 0) -> List[Dict[str, Any]]:
        """Fetch active companies ordered oldest-checked-first."""
        sql = """
            SELECT * FROM companies
            WHERE is_active = 1
              AND ((ats_type != 'generic' AND ats_slug != '') OR career_url != '')
            ORDER BY
                CASE WHEN last_checked_at IS NULL THEN 0 ELSE 1 END ASC,
                last_checked_at ASC,
                priority ASC,
                id ASC
        """
        params: Tuple[Any, ...] = ()
        if limit > 0:
            sql += " LIMIT ?"
            params = (limit,)
        cur = await self.conn.execute(sql, params)
        rows = await cur.fetchall()
        return [dict(r) for r in rows]

    async def get_companies_without_ats(self, limit: int = 500) -> List[Dict[str, Any]]:
        """Fetch companies that still need ATS probing."""
        cur = await self.conn.execute(
            """
            SELECT * FROM companies
            WHERE is_active = 1 AND (ats_type = 'generic' OR ats_slug = '')
            ORDER BY priority ASC, id ASC
            LIMIT ?
            """,
            (limit,),
        )
        rows = await cur.fetchall()
        return [dict(r) for r in rows]

    async def mark_company_checked(
        self,
        company_id: int,
        success: bool,
        jobs_found: int = 0,
        error_message: str = "",
        auto_disable_threshold: int = 15,
    ) -> None:
        """Update company check timestamps and error counters."""
        now = utc_now_iso()
        async with self._write_lock:
            if success:
                await self.conn.execute(
                    """
                    UPDATE companies
                    SET last_checked_at = ?,
                        last_success_at = ?,
                        error_count = 0,
                        last_error = '',
                        jobs_found_total = jobs_found_total + ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (now, now, jobs_found, now, company_id),
                )
            else:
                await self.conn.execute(
                    """
                    UPDATE companies
                    SET last_checked_at = ?,
                        error_count = error_count + 1,
                        last_error = ?,
                        is_active = CASE WHEN error_count + 1 >= ? THEN 0 ELSE is_active END,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (now, error_message[:500], auto_disable_threshold, now, company_id),
                )
            await self.conn.commit()

    async def get_company_count(self, active_only: bool = True) -> int:
        sql = "SELECT COUNT(*) AS cnt FROM companies"
        if active_only:
            sql += " WHERE is_active = 1"
        cur = await self.conn.execute(sql)
        row = await cur.fetchone()
        return int(row["cnt"]) if row else 0

    # ------------------------------------------------------------------
    # Job Operations
    # ------------------------------------------------------------------

    async def job_exists(
        self,
        job_hash: str,
        canonical_key: str = "",
        cross_board_dedup_days: int = 7,
    ) -> bool:
        """Return True if exact job hash exists or same company+title was seen recently."""
        cur = await self.conn.execute(
            "SELECT 1 FROM jobs WHERE job_hash = ? LIMIT 1",
            (job_hash,),
        )
        if await cur.fetchone() is not None:
            return True

        if canonical_key:
            cutoff = (
                datetime.now(timezone.utc) - timedelta(days=cross_board_dedup_days)
            ).isoformat()
            cur2 = await self.conn.execute(
                """
                SELECT 1 FROM jobs
                WHERE canonical_key = ? AND discovered_at >= ?
                LIMIT 1
                """,
                (canonical_key, cutoff),
            )
            if await cur2.fetchone() is not None:
                return True
        return False

    async def insert_job(self, job_data: Dict[str, Any]) -> Optional[int]:
        """Insert a new job record; return its ID or None if duplicate."""
        job_hash = job_data["job_hash"]
        canonical_key = job_data["canonical_key"]
        discovered_at = job_data.get("discovered_at") or utc_now_iso()
        matched_skills_json = json.dumps(job_data.get("matched_skills", []))
        desc = str(job_data.get("description_text", ""))
        preview = desc[:450].strip()

        async with self._write_lock:
            cur = await self.conn.execute(
                """
                INSERT OR IGNORE INTO jobs (
                    job_hash, canonical_key, external_id, source_name, company_id,
                    company_name, job_title, location, is_remote, experience_level,
                    salary, published_at, discovered_at, apply_url, description_text,
                    description_preview, language, cv_match_score, matched_skills,
                    is_filtered_out, filter_reason
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job_hash,
                    canonical_key,
                    str(job_data.get("external_id", "")),
                    str(job_data["source_name"]),
                    job_data.get("company_id"),
                    str(job_data["company_name"]),
                    str(job_data["job_title"]),
                    str(job_data.get("location", "")),
                    1 if job_data.get("is_remote") else 0,
                    str(job_data.get("experience_level", "")),
                    str(job_data.get("salary", "")),
                    str(job_data.get("published_at", "")),
                    discovered_at,
                    str(job_data["apply_url"]),
                    desc,
                    preview,
                    str(job_data.get("language", "unknown")),
                    float(job_data.get("cv_match_score", 0.0)),
                    matched_skills_json,
                    1 if job_data.get("is_filtered_out") else 0,
                    str(job_data.get("filter_reason", "")),
                ),
            )
            await self.conn.commit()
            if cur.rowcount == 0:
                return None
            return int(cur.lastrowid)

    async def mark_job_notified(
        self,
        job_id: int,
        message_id: Optional[int],
        thread_id: Optional[int] = None,
    ) -> None:
        """Record Telegram notification metadata for a job."""
        async with self._write_lock:
            await self.conn.execute(
                """
                UPDATE jobs
                SET notified_at = ?,
                    telegram_message_id = ?,
                    telegram_thread_id = ?
                WHERE id = ?
                """,
                (utc_now_iso(), message_id, thread_id, job_id),
            )
            await self.conn.commit()

    async def get_job_by_id(self, job_id: int) -> Optional[Dict[str, Any]]:
        """Retrieve a full job record by ID."""
        cur = await self.conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,))
        row = await cur.fetchone()
        if row is None:
            return None
        data = dict(row)
        try:
            data["matched_skills"] = json.loads(data.get("matched_skills") or "[]")
        except json.JSONDecodeError:
            data["matched_skills"] = []
        return data

    async def get_pending_notifications(self, limit: int = 50) -> List[Dict[str, Any]]:
        """Retrieve matched jobs that have not been sent to Telegram yet."""
        cur = await self.conn.execute(
            """
            SELECT * FROM jobs
            WHERE is_filtered_out = 0 AND notified_at IS NULL
            ORDER BY cv_match_score DESC, discovered_at ASC
            LIMIT ?
            """,
            (limit,),
        )
        rows = await cur.fetchall()
        results: List[Dict[str, Any]] = []
        for row in rows:
            data = dict(row)
            try:
                data["matched_skills"] = json.loads(data.get("matched_skills") or "[]")
            except json.JSONDecodeError:
                data["matched_skills"] = []
            results.append(data)
        return results

    # ------------------------------------------------------------------
    # Blacklist & User Filter Operations
    # ------------------------------------------------------------------

    async def add_blacklist_rule(
        self,
        rule_type: str,
        pattern: str,
        is_regex: bool = False,
        reason: str = "",
    ) -> int:
        """Create or re-activate a blacklist rule."""
        now = utc_now_iso()
        async with self._write_lock:
            await self.conn.execute(
                """
                INSERT INTO blacklist_rules (rule_type, pattern, is_regex, reason, is_active, created_at)
                VALUES (?, ?, ?, ?, 1, ?)
                ON CONFLICT(rule_type, pattern) DO UPDATE SET
                    is_regex = excluded.is_regex,
                    reason = CASE WHEN excluded.reason != '' THEN excluded.reason ELSE blacklist_rules.reason END,
                    is_active = 1
                """,
                (rule_type.strip().lower(), pattern.strip(), 1 if is_regex else 0, reason.strip(), now),
            )
            await self.conn.commit()
            cur = await self.conn.execute(
                "SELECT id FROM blacklist_rules WHERE rule_type = ? AND pattern = ?",
                (rule_type.strip().lower(), pattern.strip()),
            )
            row = await cur.fetchone()
            return int(row["id"])

    async def remove_blacklist_rule(self, rule_id: int) -> bool:
        """Delete a blacklist rule by ID."""
        async with self._write_lock:
            cur = await self.conn.execute("DELETE FROM blacklist_rules WHERE id = ?", (rule_id,))
            await self.conn.commit()
            return cur.rowcount > 0

    async def list_blacklist_rules(self, active_only: bool = True) -> List[Dict[str, Any]]:
        """List blacklist rules."""
        sql = "SELECT * FROM blacklist_rules"
        if active_only:
            sql += " WHERE is_active = 1"
        sql += " ORDER BY rule_type ASC, id DESC"
        cur = await self.conn.execute(sql)
        rows = await cur.fetchall()
        return [dict(r) for r in rows]

    async def get_all_filters(self) -> Dict[str, Any]:
        """Return all user filter settings merged with defaults."""
        filters = dict(DEFAULT_USER_FILTERS)
        cur = await self.conn.execute("SELECT filter_key, filter_value FROM user_filters")
        rows = await cur.fetchall()
        for row in rows:
            key = row["filter_key"]
            try:
                filters[key] = json.loads(row["filter_value"])
            except json.JSONDecodeError:
                filters[key] = row["filter_value"]
        return filters

    async def set_filter(self, key: str, value: Any) -> None:
        """Persist a user filter setting."""
        async with self._write_lock:
            await self.conn.execute(
                """
                INSERT INTO user_filters (filter_key, filter_value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(filter_key) DO UPDATE SET
                    filter_value = excluded.filter_value,
                    updated_at = excluded.updated_at
                """,
                (key, json.dumps(value), utc_now_iso()),
            )
            await self.conn.commit()

    # ------------------------------------------------------------------
    # Telegram Topics & Scrape Run Telemetry
    # ------------------------------------------------------------------

    async def upsert_topic(self, topic_key: str, topic_name: str, thread_id: int) -> None:
        async with self._write_lock:
            await self.conn.execute(
                """
                INSERT INTO telegram_topics (topic_key, topic_name, thread_id, created_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(topic_key) DO UPDATE SET
                    topic_name = excluded.topic_name,
                    thread_id = excluded.thread_id
                """,
                (topic_key, topic_name, thread_id, utc_now_iso()),
            )
            await self.conn.commit()

    async def get_topics_map(self) -> Dict[str, int]:
        cur = await self.conn.execute("SELECT topic_key, thread_id FROM telegram_topics")
        rows = await cur.fetchall()
        return {row["topic_key"]: int(row["thread_id"]) for row in rows}

    async def start_scrape_run(self) -> int:
        async with self._write_lock:
            cur = await self.conn.execute(
                "INSERT INTO scrape_runs (started_at, status) VALUES (?, 'running')",
                (utc_now_iso(),),
            )
            await self.conn.commit()
            return int(cur.lastrowid)

    async def finish_scrape_run(
        self,
        run_id: int,
        companies_checked: int,
        boards_checked: int,
        jobs_discovered: int,
        jobs_matched: int,
        jobs_notified: int,
        errors_count: int,
        status: str = "completed",
    ) -> None:
        async with self._write_lock:
            await self.conn.execute(
                """
                UPDATE scrape_runs
                SET finished_at = ?,
                    companies_checked = ?,
                    boards_checked = ?,
                    jobs_discovered = ?,
                    jobs_matched = ?,
                    jobs_notified = ?,
                    errors_count = ?,
                    status = ?
                WHERE id = ?
                """,
                (
                    utc_now_iso(),
                    companies_checked,
                    boards_checked,
                    jobs_discovered,
                    jobs_matched,
                    jobs_notified,
                    errors_count,
                    status,
                    run_id,
                ),
            )
            await self.conn.commit()

    async def get_stats(self) -> Dict[str, Any]:
        """Return comprehensive operational metrics."""
        stats: Dict[str, Any] = {}
        cur = await self.conn.execute(
            """
            SELECT
                COUNT(*) AS total_companies,
                SUM(CASE WHEN is_active = 1 THEN 1 ELSE 0 END) AS active_companies
            FROM companies
            """
        )
        comp = await cur.fetchone()
        stats["total_companies"] = int(comp["total_companies"] or 0)
        stats["active_companies"] = int(comp["active_companies"] or 0)

        cur_ats = await self.conn.execute(
            """
            SELECT ats_type, COUNT(*) AS cnt
            FROM companies
            WHERE is_active = 1
            GROUP BY ats_type
            ORDER BY cnt DESC
            """
        )
        stats["companies_by_ats"] = {
            row["ats_type"]: int(row["cnt"]) for row in await cur_ats.fetchall()
        }

        today_prefix = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        cur_jobs = await self.conn.execute(
            """
            SELECT
                COUNT(*) AS total_jobs,
                SUM(CASE WHEN is_filtered_out = 0 THEN 1 ELSE 0 END) AS matched_jobs,
                SUM(CASE WHEN notified_at IS NOT NULL THEN 1 ELSE 0 END) AS notified_jobs,
                SUM(CASE WHEN discovered_at LIKE ? THEN 1 ELSE 0 END) AS jobs_today,
                SUM(CASE WHEN discovered_at LIKE ? AND notified_at IS NOT NULL THEN 1 ELSE 0 END) AS notified_today
            FROM jobs
            """,
            (f"{today_prefix}%", f"{today_prefix}%"),
        )
        jobs = await cur_jobs.fetchone()
        stats["total_jobs"] = int(jobs["total_jobs"] or 0)
        stats["matched_jobs"] = int(jobs["matched_jobs"] or 0)
        stats["notified_jobs"] = int(jobs["notified_jobs"] or 0)
        stats["jobs_today"] = int(jobs["jobs_today"] or 0)
        stats["notified_today"] = int(jobs["notified_today"] or 0)

        cur_run = await self.conn.execute(
            "SELECT * FROM scrape_runs ORDER BY id DESC LIMIT 1"
        )
        last_run = await cur_run.fetchone()
        stats["last_run"] = dict(last_run) if last_run else None

        cur_bl = await self.conn.execute(
            "SELECT COUNT(*) AS cnt FROM blacklist_rules WHERE is_active = 1"
        )
        bl = await cur_bl.fetchone()
        stats["blacklist_count"] = int(bl["cnt"] or 0)
        stats["referrals"] = await self.get_referral_stats()
        return stats

    # ------------------------------------------------------------------
    # LinkedIn Referral Target Operations
    # ------------------------------------------------------------------

    async def referral_target_exists(self, linkedin_url: str) -> bool:
        """Return True if this LinkedIn profile already exists in referral_targets."""
        cur = await self.conn.execute(
            "SELECT 1 FROM referral_targets WHERE linkedin_url = ? LIMIT 1",
            (linkedin_url.strip(),),
        )
        return (await cur.fetchone()) is not None

    async def insert_referral_targets(
        self, targets: Sequence[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """Insert unique referral targets; skip duplicates by UNIQUE linkedin_url and return inserted rows."""
        if not targets:
            return []
        inserted: List[Dict[str, Any]] = []
        now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        async with self._write_lock:
            for t in targets:
                li_url = str(t["linkedin_url"]).strip()
                if not li_url:
                    continue
                cur = await self.conn.execute(
                    """
                    INSERT OR IGNORE INTO referral_targets (
                        job_id, company_name, job_title, job_url, tier,
                        full_name, headline, linkedin_url, status, message_text,
                        created_at, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(t.get("job_id") or "N/A"),
                        str(t["company_name"]),
                        str(t["job_title"]),
                        str(t["job_url"]),
                        str(t["tier"]),
                        str(t.get("full_name") or ""),
                        str(t.get("headline") or ""),
                        li_url,
                        str(t.get("status") or "discovered"),
                        str(t.get("message_text") or ""),
                        now_utc,
                        now_utc,
                    ),
                )
                if cur.rowcount > 0:
                    row_copy = dict(t)
                    row_copy["id"] = int(cur.lastrowid)
                    inserted.append(row_copy)
            await self.conn.commit()
        return inserted

    async def update_referral_status_by_job(
        self,
        job_id: str,
        to_status: str,
        allowed_from_statuses: Sequence[str] = ("discovered",),
    ) -> int:
        """Bulk-update referral_targets status for a specific job_id."""
        if not allowed_from_statuses:
            return 0
        placeholders = ",".join("?" for _ in allowed_from_statuses)
        now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        async with self._write_lock:
            cur = await self.conn.execute(
                f"""
                UPDATE referral_targets
                SET status = ?, updated_at = ?
                WHERE job_id = ? AND status IN ({placeholders})
                """,
                (to_status, now_utc, str(job_id), *allowed_from_statuses),
            )
            await self.conn.commit()
            return int(cur.rowcount)

    async def update_referral_target_status(self, target_id: int, status: str) -> None:
        """Update a single referral target's status and updated_at timestamp."""
        now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        async with self._write_lock:
            await self.conn.execute(
                """
                UPDATE referral_targets
                SET status = ?, updated_at = ?
                WHERE id = ?
                """,
                (status, now_utc, target_id),
            )
            await self.conn.commit()

    async def count_referral_actions_last_24h(self, statuses: Sequence[str]) -> int:
        """Count referral_targets with given statuses whose updated_at is within the last 24 hours."""
        if not statuses:
            return 0
        placeholders = ",".join("?" for _ in statuses)
        cur = await self.conn.execute(
            f"""
            SELECT COUNT(*) AS cnt
            FROM referral_targets
            WHERE status IN ({placeholders})
              AND datetime(updated_at) >= datetime('now', '-24 hours')
            """,
            tuple(statuses),
        )
        row = await cur.fetchone()
        return int(row["cnt"] or 0) if row else 0

    async def get_accepted_check_candidates(
        self, min_age_hours: int = 24, limit: int = 25
    ) -> List[Dict[str, Any]]:
        """Fetch connect_sent targets older than min_age_hours to verify connection acceptance."""
        cur = await self.conn.execute(
            """
            SELECT * FROM referral_targets
            WHERE status = 'connect_sent'
              AND datetime(updated_at) <= datetime('now', ?)
            ORDER BY updated_at ASC, id ASC
            LIMIT ?
            """,
            (f"-{int(min_age_hours)} hours", limit),
        )
        rows = await cur.fetchall()
        return [dict(r) for r in rows]

    async def get_oldest_queued_referral(self) -> Optional[Dict[str, Any]]:
        """Return the oldest queued referral target ready for connection request."""
        cur = await self.conn.execute(
            """
            SELECT * FROM referral_targets
            WHERE status = 'queued'
            ORDER BY created_at ASC, id ASC
            LIMIT 1
            """
        )
        row = await cur.fetchone()
        return dict(row) if row else None

    async def get_referral_targets_by_job(self, job_id: str) -> List[Dict[str, Any]]:
        """List all referral targets for a given job_id."""
        cur = await self.conn.execute(
            "SELECT * FROM referral_targets WHERE job_id = ? ORDER BY id ASC",
            (str(job_id),),
        )
        rows = await cur.fetchall()
        return [dict(r) for r in rows]

    async def get_referral_stats(self) -> Dict[str, int]:
        """Return counts of referral targets grouped by status."""
        cur = await self.conn.execute(
            """
            SELECT status, COUNT(*) AS cnt
            FROM referral_targets
            GROUP BY status
            """
        )
        rows = await cur.fetchall()
        return {str(r["status"]): int(r["cnt"]) for r in rows}

    # ------------------------------------------------------------------
    # Admin Panel Query & Management Operations
    # ------------------------------------------------------------------

    async def mark_job_referral_checked(self, job_id: int) -> None:
        """Record that referral discovery was attempted for a job."""
        async with self._write_lock:
            await self.conn.execute(
                "UPDATE jobs SET referral_checked_at = ? WHERE id = ?",
                (utc_now_iso(), job_id),
            )
            await self.conn.commit()

    async def get_jobs_needing_referrals(self, limit: int = 30) -> List[Dict[str, Any]]:
        """Fetch matched jobs that have not run referral discovery yet (works with or without Telegram)."""
        cur = await self.conn.execute(
            """
            SELECT * FROM jobs
            WHERE is_filtered_out = 0 AND referral_checked_at IS NULL
            ORDER BY cv_match_score DESC, discovered_at DESC
            LIMIT ?
            """,
            (limit,),
        )
        rows = await cur.fetchall()
        results: List[Dict[str, Any]] = []
        for row in rows:
            data = dict(row)
            try:
                data["matched_skills"] = json.loads(data.get("matched_skills") or "[]")
            except json.JSONDecodeError:
                data["matched_skills"] = []
            results.append(data)
        return results

    async def list_jobs(
        self,
        *,
        search: str = "",
        status: str = "all",
        source: str = "",
        min_score: float = 0.0,
        remote_only: bool = False,
        sort_by: str = "discovered_desc",
        limit: int = 50,
        offset: int = 0,
    ) -> Dict[str, Any]:
        """Paginated and filterable job explorer query for the Admin Panel."""
        clauses: List[str] = ["cv_match_score >= ?"]
        params: List[Any] = [float(min_score)]

        if status == "matched":
            clauses.append("is_filtered_out = 0")
        elif status == "filtered":
            clauses.append("is_filtered_out = 1")

        if source and source.lower() != "all":
            clauses.append("LOWER(source_name) = LOWER(?)")
            params.append(source.strip())

        if remote_only:
            clauses.append("is_remote = 1")

        if search.strip():
            like = f"%{search.strip()}%"
            clauses.append(
                "(job_title LIKE ? OR company_name LIKE ? OR location LIKE ? OR matched_skills LIKE ?)"
            )
            params.extend([like, like, like, like])

        where_sql = " AND ".join(clauses)
        order_map = {
            "score_desc": "cv_match_score DESC, discovered_at DESC",
            "discovered_desc": "discovered_at DESC, cv_match_score DESC",
            "published_desc": "published_at DESC, discovered_at DESC",
        }
        order_sql = order_map.get(sort_by, "discovered_at DESC, cv_match_score DESC")

        cur_cnt = await self.conn.execute(
            f"SELECT COUNT(*) AS cnt FROM jobs WHERE {where_sql}",
            tuple(params),
        )
        total_row = await cur_cnt.fetchone()
        total = int(total_row["cnt"] or 0) if total_row else 0

        cur = await self.conn.execute(
            f"""
            SELECT id, external_id, source_name, company_name, job_title, location,
                   is_remote, experience_level, salary, published_at, discovered_at,
                   apply_url, description_preview, language, cv_match_score,
                   matched_skills, is_filtered_out, filter_reason, notified_at,
                   referral_checked_at
            FROM jobs
            WHERE {where_sql}
            ORDER BY {order_sql}
            LIMIT ? OFFSET ?
            """,
            (*params, limit, offset),
        )
        rows = await cur.fetchall()
        items: List[Dict[str, Any]] = []
        for r in rows:
            d = dict(r)
            try:
                d["matched_skills"] = json.loads(d.get("matched_skills") or "[]")
            except json.JSONDecodeError:
                d["matched_skills"] = []
            items.append(d)
        return {"items": items, "total": total}

    async def list_job_sources(self) -> List[str]:
        """Return distinct job sources stored in DB."""
        cur = await self.conn.execute(
            "SELECT DISTINCT source_name FROM jobs ORDER BY source_name ASC"
        )
        return [str(r["source_name"]) for r in await cur.fetchall() if r["source_name"]]

    async def get_all_jobs_for_reeval(self, limit: int = 5000) -> List[Dict[str, Any]]:
        """Fetch recent jobs to re-evaluate against updated filters/CV/blacklists."""
        cur = await self.conn.execute(
            """
            SELECT id, source_name, company_name, job_title, location, apply_url,
                   description_text, is_remote, experience_level
            FROM jobs
            ORDER BY discovered_at DESC
            LIMIT ?
            """,
            (limit,),
        )
        return [dict(r) for r in await cur.fetchall()]

    async def update_job_evaluation(
        self,
        job_id: int,
        *,
        cv_match_score: float,
        matched_skills: List[str],
        language: str,
        is_filtered_out: bool,
        filter_reason: str,
    ) -> None:
        """Update job match score and filter verdict after filter/CV changes."""
        async with self._write_lock:
            await self.conn.execute(
                """
                UPDATE jobs
                SET cv_match_score = ?,
                    matched_skills = ?,
                    language = ?,
                    is_filtered_out = ?,
                    filter_reason = ?
                WHERE id = ?
                """,
                (
                    float(cv_match_score),
                    json.dumps(matched_skills),
                    language,
                    1 if is_filtered_out else 0,
                    filter_reason,
                    job_id,
                ),
            )
            await self.conn.commit()

    # ------------------------------------------------------------------
    # Saved Custom Filter Presets
    # ------------------------------------------------------------------

    async def list_saved_filters(self) -> List[Dict[str, Any]]:
        """List all named filter presets."""
        cur = await self.conn.execute(
            "SELECT * FROM saved_filters ORDER BY is_active DESC, updated_at DESC, id DESC"
        )
        rows = await cur.fetchall()
        results: List[Dict[str, Any]] = []
        for r in rows:
            d = dict(r)
            try:
                d["config"] = json.loads(d.pop("config_json") or "{}")
            except json.JSONDecodeError:
                d["config"] = {}
            results.append(d)
        return results

    async def create_or_update_saved_filter(
        self,
        name: str,
        config: Dict[str, Any],
        activate: bool = True,
    ) -> int:
        """Save a named filter preset and optionally activate it as current user_filters."""
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Filter preset name cannot be empty.")
        now = utc_now_iso()
        merged = dict(DEFAULT_USER_FILTERS)
        merged.update(config)

        async with self._write_lock:
            if activate:
                await self.conn.execute("UPDATE saved_filters SET is_active = 0")
            await self.conn.execute(
                """
                INSERT INTO saved_filters (name, config_json, is_active, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(name) DO UPDATE SET
                    config_json = excluded.config_json,
                    is_active = CASE WHEN ? = 1 THEN 1 ELSE saved_filters.is_active END,
                    updated_at = excluded.updated_at
                """,
                (clean_name, json.dumps(merged), 1 if activate else 0, now, now, 1 if activate else 0),
            )
            if activate:
                for k, v in merged.items():
                    await self.conn.execute(
                        """
                        INSERT INTO user_filters (filter_key, filter_value, updated_at)
                        VALUES (?, ?, ?)
                        ON CONFLICT(filter_key) DO UPDATE SET
                            filter_value = excluded.filter_value,
                            updated_at = excluded.updated_at
                        """,
                        (k, json.dumps(v), now),
                    )
            await self.conn.commit()
            cur = await self.conn.execute(
                "SELECT id FROM saved_filters WHERE name = ?",
                (clean_name,),
            )
            row = await cur.fetchone()
            return int(row["id"])

    async def activate_saved_filter(self, filter_id: int) -> Optional[Dict[str, Any]]:
        """Apply a saved filter preset into user_filters and mark it active."""
        cur = await self.conn.execute(
            "SELECT * FROM saved_filters WHERE id = ?",
            (filter_id,),
        )
        row = await cur.fetchone()
        if not row:
            return None
        try:
            cfg = json.loads(row["config_json"] or "{}")
        except json.JSONDecodeError:
            cfg = {}
        merged = dict(DEFAULT_USER_FILTERS)
        merged.update(cfg)
        now = utc_now_iso()

        async with self._write_lock:
            await self.conn.execute("UPDATE saved_filters SET is_active = 0")
            await self.conn.execute(
                "UPDATE saved_filters SET is_active = 1, updated_at = ? WHERE id = ?",
                (now, filter_id),
            )
            for k, v in merged.items():
                await self.conn.execute(
                    """
                    INSERT INTO user_filters (filter_key, filter_value, updated_at)
                    VALUES (?, ?, ?)
                    ON CONFLICT(filter_key) DO UPDATE SET
                        filter_value = excluded.filter_value,
                        updated_at = excluded.updated_at
                    """,
                    (k, json.dumps(v), now),
                )
            await self.conn.commit()
        return {"id": filter_id, "name": row["name"], "config": merged}

    async def delete_saved_filter(self, filter_id: int) -> bool:
        """Delete a saved filter preset."""
        async with self._write_lock:
            cur = await self.conn.execute("DELETE FROM saved_filters WHERE id = ?", (filter_id,))
            await self.conn.commit()
            return cur.rowcount > 0

    # ------------------------------------------------------------------
    # Admin Referrals & Companies Queries
    # ------------------------------------------------------------------

    async def list_referrals(
        self,
        *,
        status: str = "all",
        search: str = "",
        limit: int = 100,
        offset: int = 0,
    ) -> Dict[str, Any]:
        """List referral_targets with filtering and pagination."""
        clauses: List[str] = ["1=1"]
        params: List[Any] = []

        if status and status != "all":
            clauses.append("status = ?")
            params.append(status)

        if search.strip():
            like = f"%{search.strip()}%"
            clauses.append(
                "(full_name LIKE ? OR company_name LIKE ? OR job_title LIKE ? OR headline LIKE ? OR tier LIKE ?)"
            )
            params.extend([like, like, like, like, like])

        where_sql = " AND ".join(clauses)
        cur_cnt = await self.conn.execute(
            f"SELECT COUNT(*) AS cnt FROM referral_targets WHERE {where_sql}",
            tuple(params),
        )
        total = int((await cur_cnt.fetchone())["cnt"] or 0)

        cur = await self.conn.execute(
            f"""
            SELECT * FROM referral_targets
            WHERE {where_sql}
            ORDER BY updated_at DESC, id DESC
            LIMIT ? OFFSET ?
            """,
            (*params, limit, offset),
        )
        items = [dict(r) for r in await cur.fetchall()]
        return {"items": items, "total": total}

    async def update_referral_message(self, target_id: int, message_text: str) -> bool:
        """Edit DM text for a referral target."""
        now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        async with self._write_lock:
            cur = await self.conn.execute(
                "UPDATE referral_targets SET message_text = ?, updated_at = ? WHERE id = ?",
                (message_text.strip(), now_utc, target_id),
            )
            await self.conn.commit()
            return cur.rowcount > 0

    async def bulk_update_referrals_status(
        self,
        to_status: str,
        target_ids: Optional[Sequence[int]] = None,
        from_status: Optional[str] = None,
    ) -> int:
        """Bulk-transition referral_targets statuses (e.g. queue all discovered)."""
        now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        clauses: List[str] = ["1=1"]
        params: List[Any] = [to_status, now_utc]

        if target_ids:
            placeholders = ",".join("?" for _ in target_ids)
            clauses.append(f"id IN ({placeholders})")
            params.extend(int(x) for x in target_ids)
        if from_status:
            clauses.append("status = ?")
            params.append(from_status)

        async with self._write_lock:
            cur = await self.conn.execute(
                f"UPDATE referral_targets SET status = ?, updated_at = ? WHERE {' AND '.join(clauses)}",
                tuple(params),
            )
            await self.conn.commit()
            return int(cur.rowcount)

    async def list_companies(
        self,
        *,
        search: str = "",
        ats_type: str = "all",
        active_only: bool = False,
        limit: int = 100,
        offset: int = 0,
    ) -> Dict[str, Any]:
        """List tracked companies with search, ATS filter, and pagination."""
        clauses: List[str] = ["1=1"]
        params: List[Any] = []
        if active_only:
            clauses.append("is_active = 1")
        if ats_type and ats_type != "all":
            clauses.append("ats_type = ?")
            params.append(ats_type.lower())
        if search.strip():
            like = f"%{search.strip()}%"
            clauses.append("(name LIKE ? OR domain LIKE ? OR ats_slug LIKE ?)")
            params.extend([like, like, like])

        where_sql = " AND ".join(clauses)
        cur_cnt = await self.conn.execute(
            f"SELECT COUNT(*) AS cnt FROM companies WHERE {where_sql}",
            tuple(params),
        )
        total = int((await cur_cnt.fetchone())["cnt"] or 0)

        cur = await self.conn.execute(
            f"""
            SELECT * FROM companies
            WHERE {where_sql}
            ORDER BY is_active DESC, jobs_found_total DESC, id DESC
            LIMIT ? OFFSET ?
            """,
            (*params, limit, offset),
        )
        return {"items": [dict(r) for r in await cur.fetchall()], "total": total}

    async def toggle_company_active(self, company_id: int, is_active: bool) -> bool:
        """Enable or disable scraping for a company."""
        async with self._write_lock:
            cur = await self.conn.execute(
                "UPDATE companies SET is_active = ?, error_count = 0, updated_at = ? WHERE id = ?",
                (1 if is_active else 0, utc_now_iso(), company_id),
            )
            await self.conn.commit()
            return cur.rowcount > 0

    async def list_scrape_runs(self, limit: int = 15) -> List[Dict[str, Any]]:
        """Fetch recent scrape_runs telemetry rows."""
        cur = await self.conn.execute(
            "SELECT * FROM scrape_runs ORDER BY id DESC LIMIT ?",
            (limit,),
        )
        return [dict(r) for r in await cur.fetchall()]
