"""Part 1: Cascading LinkedIn Referral Discovery Module using Serper.dev Google X-Ray search."""

from __future__ import annotations

import hashlib
import html
import logging
import random
import re
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

import httpx
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from config import Settings, get_settings
from database import Database

logger = logging.getLogger(__name__)

SERPER_SEARCH_URL = "https://google.serper.dev/search"

MANDATORY_ROLE_FILTER = (
    '("Senior" OR "Lead" OR "Staff" OR "Principal" OR "Engineer" OR "Developer" '
    'OR "Specialist" OR "Analyst") '
    '-Intern -Junior -Trainee -Recruiter -HR -"Talent Acquisition" -Sourcer'
)

PRIORITY_TIERS: List[Tuple[str, str]] = [
    (
        "Tier 1: AZ",
        '("Azerbaijan" OR "Baku" OR "ADA University" OR "ASOIU" OR "UNEC" '
        'OR "Baku State" OR "Kapital Bank" OR "PASHA")',
    ),
    (
        "Tier 2: TR",
        '("Turkey" OR "Türkiye" OR "Istanbul" OR "Ankara" OR "ODTÜ" '
        'OR "İTÜ" OR "Bilkent" OR "Boğaziçi")',
    ),
    (
        "Tier 3: UZ/KZ",
        '("Uzbekistan" OR "Tashkent" OR "Kazakhstan" OR "Almaty" OR "Astana" OR "Nazarbayev")',
    ),
    (
        "Tier 4: CIS",
        '("Russia" OR "Moscow" OR "Saint Petersburg" OR "Belarus" OR "MIPT" OR "HSE")',
    ),
    (
        "Tier 5: Peer",
        "",
    ),
]

GREETING_VARIATIONS: List[str] = [
    "Hi {first_name},",
    "Hello {first_name},",
    "Hey {first_name},",
]

LEGAL_SUFFIX_RE = re.compile(
    r"(?<!\w)(?:sp\.?\s*z\.?\s*o\.?\s*o\.?|s\.a\.?|llc|ltd\.?|inc\.?|gmbh|poland|polska|spółka\s+z\s+o\.o\.?)(?!\w)",
    re.IGNORECASE,
)

LINKEDIN_PROFILE_RE = re.compile(
    r"^https?://(?:[a-z]{2,3}\.)?linkedin\.com/in/([a-zA-Z0-9\-%_]+)",
    re.IGNORECASE,
)

POLISH_CITY_ALIASES = [
    ("warsaw", "Warsaw"),
    ("warszawa", "Warsaw"),
    ("kraków", "Kraków"),
    ("krakow", "Kraków"),
    ("wrocław", "Wrocław"),
    ("wroclaw", "Wrocław"),
    ("gdańsk", "Gdańsk"),
    ("gdansk", "Gdańsk"),
    ("poznań", "Poznań"),
    ("poznan", "Poznań"),
    ("katowice", "Katowice"),
    ("łódź", "Łódź"),
    ("lodz", "Łódź"),
    ("gdynia", "Gdynia"),
    ("szczecin", "Szczecin"),
    ("lublin", "Lublin"),
    ("rzeszów", "Rzeszów"),
    ("rzeszow", "Rzeszów"),
]


def clean_company_name(company_name: str) -> str:
    """Clean legal entity suffixes for higher-recall X-Ray queries."""
    cleaned = LEGAL_SUFFIX_RE.sub("", company_name or "")
    cleaned = re.sub(r"[,/|.\s]+$", "", cleaned).strip()
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()
    return cleaned or (company_name or "").strip()


def normalize_search_location(location: str) -> str:
    """Extract clean city name for X-Ray search, defaulting to Kraków when unspecified/generic."""
    raw = (location or "").strip()
    if not raw:
        return "Kraków"
    low = raw.lower()
    for token, canonical in POLISH_CITY_ALIASES:
        if token in low:
            return canonical
    if low in ("poland", "polska", "pl", "remote", "remote poland", "remote emea", "remote eu", "remote europe"):
        return "Kraków"
    # Take primary city segment before comma/parenthesis
    city = re.split(r"[,(/]", raw)[0].strip()
    return city or "Kraków"


def extract_job_id(job_data: Dict[str, Any]) -> str:
    """Extract a compact job_id (safe for 64-byte Telegram callback_data) with 'N/A' fallback."""
    candidate = str(job_data.get("job_id") or job_data.get("external_id") or "").strip()
    if not candidate or candidate.lower() == "none":
        job_url = str(job_data.get("job_url") or job_data.get("apply_url") or "").strip()
        if job_url:
            parsed = urlparse(job_url)
            parts = [p for p in parsed.path.split("/") if p]
            if parts:
                tail = parts[-1]
                m = re.search(r"(\d{5,})", tail)
                candidate = m.group(1) if m else tail
            elif parsed.query:
                m = re.search(r"(?:jk|id|gh_jid|jobId)=([a-zA-Z0-9_-]+)", parsed.query)
                if m:
                    candidate = m.group(1)
    if not candidate:
        return "N/A"
    # Keep callback_data comfortably under Telegram's 64-byte limit
    if len(candidate) > 42:
        candidate = hashlib.sha1(candidate.encode("utf-8")).hexdigest()[:12]
    return candidate


def normalize_linkedin_profile_url(url: str) -> Optional[str]:
    """Normalize any LinkedIn /in/ profile URL to https://www.linkedin.com/in/<slug>/."""
    if not url:
        return None
    clean_input = url.strip().split("?")[0].split("#")[0]
    match = LINKEDIN_PROFILE_RE.match(clean_input)
    if not match:
        return None
    slug = match.group(1).strip("/")
    if not slug or slug.lower() in ("dir", "pub", "company", "jobs"):
        return None
    return f"https://www.linkedin.com/in/{slug}/"


def parse_google_profile_result(item: Dict[str, Any]) -> Optional[Tuple[str, str, str]]:
    """Parse a Serper.dev organic result into (full_name, headline, normalized_linkedin_url)."""
    link = str(item.get("link") or "")
    li_url = normalize_linkedin_profile_url(link)
    if not li_url:
        return None

    raw_title = str(item.get("title") or "").strip()
    snippet = str(item.get("snippet") or "").strip()

    # Strip trailing "| LinkedIn" or "- LinkedIn"
    cleaned_title = re.sub(r"\s*[|\-–—]\s*LinkedIn\s*$", "", raw_title, flags=re.IGNORECASE).strip()
    parts = re.split(r"\s+[-–—|]\s+", cleaned_title, maxsplit=1)
    full_name = parts[0].strip() if parts else ""
    headline = parts[1].strip() if len(parts) > 1 else ""

    if not headline and snippet:
        headline = snippet[:140].strip()
    if not full_name:
        slug = li_url.rstrip("/").split("/")[-1]
        full_name = slug.replace("-", " ").title()

    return full_name, headline, li_url


def build_tier_query(company_name: str, location: str, tier_clause: str) -> str:
    """Build Google X-Ray search query for a given priority tier."""
    base = f'site:linkedin.com/in/ "{company_name}" "{location}" {MANDATORY_ROLE_FILTER}'
    if tier_clause:
        return f"{base} {tier_clause}"
    return base


def generate_referral_message(
    *,
    full_name: str,
    company_name: str,
    location: str,
    job_title: str,
    job_id: str,
    job_url: str,
    candidate_pitch: str,
) -> str:
    """Generate a personalized referral DM using greeting spintax and CANDIDATE_PITCH."""
    first_name = (full_name or "there").strip().split()[0]
    first_name = re.sub(r"[^A-Za-zÀ-ÖØ-öø-ÿƏəĞğİıÖöŞşÜüÇç'-]", "", first_name) or "there"
    greeting = random.choice(GREETING_VARIATIONS).format(first_name=first_name)
    pitch = (candidate_pitch or "3+ years of IT/SQL/Python experience and full Polish work authorization").strip()
    return (
        f"{greeting} I noticed you're working at {company_name} in {location}. "
        f"I'm currently based in Kraków with {pitch}, and I'm very interested in the "
        f"{job_title} role (ID: {job_id}). Would you be open to referring me or sharing a referral link? "
        f"Here is the job link: {job_url} — Happy to share my CV if you're open to it. Thanks!"
    )


def format_referral_alert(
    job_data: Dict[str, Any],
    targets: List[Dict[str, Any]],
) -> str:
    """Format discovered referral targets into a clean HTML Telegram alert."""
    company = html.escape(str(job_data.get("company_name", "")))
    title = html.escape(str(job_data.get("job_title", "")))
    location = html.escape(str(job_data.get("location") or "Kraków"))
    job_url = html.escape(str(job_data.get("job_url", "")), quote=True)
    job_id = html.escape(str(job_data.get("job_id", "N/A")))

    lines: List[str] = [
        f"🤝 <b>Referral Targets Found — {company}</b>",
        f"💼 <a href=\"{job_url}\">{title}</a> (ID: <code>{job_id}</code>)",
        f"📍 <b>Location:</b> {location}\n",
    ]
    for idx, t in enumerate(targets, 1):
        tier = html.escape(str(t.get("tier", "")))
        name = html.escape(str(t.get("full_name") or "LinkedIn Member"))
        headline = html.escape(str(t.get("headline") or "")[:110])
        li_url = html.escape(str(t.get("linkedin_url", "")), quote=True)
        lines.append(f"{idx}. [<b>{tier}</b>] <a href=\"{li_url}\">{name}</a> — {headline}")

    sample_msg = str(targets[0].get("message_text", "")) if targets else ""
    if sample_msg:
        lines.append("\n✉️ <b>Generated Referral DM (Spintax Sample):</b>")
        lines.append(f"<pre>{html.escape(sample_msg[:1800])}</pre>")

    return "\n".join(lines)[:4090]


def build_referral_keyboard(job_id: str) -> InlineKeyboardMarkup:
    """Build inline Queue / Skip controls for discovered referral targets."""
    safe_id = str(job_id or "N/A")[:42]
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Queue All for Auto-Connect",
                    callback_data=f"ref_queue:{safe_id}",
                ),
                InlineKeyboardButton(
                    text="❌ Skip",
                    callback_data=f"ref_skip:{safe_id}",
                ),
            ]
        ]
    )


class ReferralFinder:
    """Cascading 5-Tier Serper.dev LinkedIn profile finder & SQLite persistence coordinator."""

    def __init__(self, db: Database, settings: Settings) -> None:
        self.db = db
        self.settings = settings

    async def find_referral_targets(
        self,
        job_data: Dict[str, Any],
        http_client: Optional[httpx.AsyncClient] = None,
    ) -> List[Dict[str, Any]]:
        """
        Query Serper.dev across 5 cascading priority tiers for a matched job.
        Stops as soon as >= 3 unique new profiles are found, capped at 5 profiles per job.
        """
        api_key = self.settings.serper_api_key.strip()
        if not api_key:
            logger.debug("SERPER_API_KEY not configured; skipping referral discovery.")
            return []

        raw_company = str(job_data.get("company_name") or "").strip()
        company_name = clean_company_name(raw_company)
        job_title = str(job_data.get("job_title") or "").strip()
        job_url = str(job_data.get("job_url") or "").strip()
        if not company_name or not job_title or not job_url:
            return []

        location = normalize_search_location(str(job_data.get("location") or ""))
        job_id = extract_job_id(job_data)

        collected: List[Dict[str, Any]] = []
        seen_urls: set[str] = set()

        owns_client = http_client is None
        client = http_client or httpx.AsyncClient(timeout=20.0)
        try:
            for tier_label, tier_clause in PRIORITY_TIERS:
                if len(collected) >= 3:
                    break

                query = build_tier_query(company_name, location, tier_clause)
                organic = await self._query_serper(client, api_key, query)
                for item in organic:
                    parsed = parse_google_profile_result(item)
                    if parsed is None:
                        continue
                    full_name, headline, li_url = parsed
                    if li_url in seen_urls:
                        continue
                    # Crucial deduplication rule: skip anyone already in referral_targets
                    if await self.db.referral_target_exists(li_url):
                        continue

                    seen_urls.add(li_url)
                    dm_text = generate_referral_message(
                        full_name=full_name,
                        company_name=company_name,
                        location=location,
                        job_title=job_title,
                        job_id=job_id,
                        job_url=job_url,
                        candidate_pitch=self.settings.candidate_pitch,
                    )
                    collected.append(
                        {
                            "job_id": job_id,
                            "company_name": company_name,
                            "job_title": job_title,
                            "job_url": job_url,
                            "location": location,
                            "tier": tier_label,
                            "full_name": full_name,
                            "headline": headline,
                            "linkedin_url": li_url,
                            "status": "discovered",
                            "message_text": dm_text,
                        }
                    )
                    if len(collected) >= 5:
                        break
        finally:
            if owns_client:
                await client.aclose()

        if not collected:
            return []

        inserted = await self.db.insert_referral_targets(collected)
        logger.info(
            "Referral discovery for %s (%s): found %d unique new targets.",
            company_name,
            job_title,
            len(inserted),
        )
        return inserted

    @staticmethod
    async def _query_serper(
        client: httpx.AsyncClient,
        api_key: str,
        query: str,
    ) -> List[Dict[str, Any]]:
        try:
            resp = await client.post(
                SERPER_SEARCH_URL,
                headers={
                    "X-API-KEY": api_key,
                    "Content-Type": "application/json",
                },
                json={"q": query, "num": 10},
            )
            if resp.status_code != 200:
                logger.warning("Serper API returned status %d: %s", resp.status_code, resp.text[:200])
                return []
            payload = resp.json()
            organic = payload.get("organic", [])
            return organic if isinstance(organic, list) else []
        except Exception as exc:
            logger.warning("Serper API request failed: %s", exc)
            return []


async def find_referral_targets(
    job_data: Dict[str, Any],
    db: Optional[Database] = None,
    settings: Optional[Settings] = None,
) -> List[Dict[str, Any]]:
    """Convenience function entrypoint matching `find_referral_targets(job_data)` contract."""
    cfg = settings or get_settings()
    owns_db = db is None
    database = db or Database(cfg.database_path)
    if owns_db:
        await database.connect()
    try:
        finder = ReferralFinder(database, cfg)
        return await finder.find_referral_targets(job_data)
    finally:
        if owns_db:
            await database.close()
