"""Automated discovery, ATS probing, and bulk importer for 1,000-10,000+ companies in Poland."""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import logging
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import urlparse

from blacklist_engine import check_poland_relevance
from config import get_settings
from database import Database
from scrapers.ats_scrapers import ATS_SCRAPERS, detect_ats_from_url
from scrapers.base import AsyncHttpClient, DiscoveredCompany
from scrapers.job_boards import (
    scrape_bulldogjob,
    scrape_justjoin,
    scrape_nofluffjobs,
    scrape_pracuj_pl,
    scrape_theprotocol,
)

logger = logging.getLogger(__name__)

# Curated baseline seed of major international & local tech employers operating in Poland
# (Augmented dynamically by scraping thousands more from Polish job boards & ATS probing)
BASELINE_POLAND_COMPANIES: List[Dict[str, str]] = [
    {"name": "Allegro", "domain": "allegro.pl", "ats_type": "smartrecruiters", "ats_slug": "Allegro"},
    {"name": "CD PROJEKT RED", "domain": "cdprojektred.com", "ats_type": "smartrecruiters", "ats_slug": "CDPROJEKTRED"},
    {"name": "Docplanner", "domain": "docplanner.com", "ats_type": "greenhouse", "ats_slug": "docplanner"},
    {"name": "Brainly", "domain": "brainly.com", "ats_type": "greenhouse", "ats_slug": "brainly"},
    {"name": "Tidio", "domain": "tidio.com", "ats_type": "recruitee", "ats_slug": "tidio"},
    {"name": "Booksy", "domain": "booksy.com", "ats_type": "lever", "ats_slug": "booksy"},
    {"name": "Netguru", "domain": "netguru.com", "ats_type": "lever", "ats_slug": "netguru"},
    {"name": "STX Next", "domain": "stxnext.com", "ats_type": "traffit", "ats_slug": "stxnext"},
    {"name": "Infermedica", "domain": "infermedica.com", "ats_type": "recruitee", "ats_slug": "infermedica"},
    {"name": "Snowflake", "domain": "snowflake.com", "ats_type": "ashby", "ats_slug": "snowflake"},
    {"name": "Databricks", "domain": "databricks.com", "ats_type": "greenhouse", "ats_slug": "databricks"},
    {"name": "GitLab", "domain": "gitlab.com", "ats_type": "greenhouse", "ats_slug": "gitlab"},
    {"name": "Stripe", "domain": "stripe.com", "ats_type": "greenhouse", "ats_slug": "stripe"},
    {"name": "Cloudflare", "domain": "cloudflare.com", "ats_type": "greenhouse", "ats_slug": "cloudflare"},
    {"name": "Revolut", "domain": "revolut.com", "ats_type": "greenhouse", "ats_slug": "revolut"},
    {"name": "Wise", "domain": "wise.com", "ats_type": "smartrecruiters", "ats_slug": "Wise"},
    {"name": "Dynatrace", "domain": "dynatrace.com", "ats_type": "greenhouse", "ats_slug": "dynatrace"},
    {"name": "Box", "domain": "box.com", "ats_type": "greenhouse", "ats_slug": "boxinc"},
    {"name": "Relativity", "domain": "relativity.com", "ats_type": "greenhouse", "ats_slug": "relativity"},
    {"name": "EPAM Systems", "domain": "epam.com", "ats_type": "generic", "ats_slug": "", "career_url": "https://www.epam.com/careers"},
    {"name": "Luxoft", "domain": "luxoft.com", "ats_type": "generic", "ats_slug": "", "career_url": "https://career.luxoft.com/jobs"},
    {"name": "GlobalLogic", "domain": "globallogic.com", "ats_type": "generic", "ats_slug": "", "career_url": "https://www.globallogic.com/poland/careers/"},
    {"name": "Sii Poland", "domain": "sii.pl", "ats_type": "generic", "ats_slug": "", "career_url": "https://sii.pl/en/job-offers/"},
    {"name": "10Clouds", "domain": "10clouds.com", "ats_type": "traffit", "ats_slug": "10clouds"},
    {"name": "Monterail", "domain": "monterail.com", "ats_type": "recruitee", "ats_slug": "monterail"},
    {"name": "Vinted", "domain": "vinted.com", "ats_type": "lever", "ats_slug": "vinted"},
    {"name": "OLX Group", "domain": "olxgroup.com", "ats_type": "greenhouse", "ats_slug": "olxgroup"},
    {"name": "Preply", "domain": "preply.com", "ats_type": "greenhouse", "ats_slug": "preply"},
    {"name": "Ramp Network", "domain": "ramp.network", "ats_type": "ashby", "ats_slug": "ramp"},
    {"name": "ElevenLabs", "domain": "elevenlabs.io", "ats_type": "ashby", "ats_slug": "elevenlabs"},
    {"name": "Remote", "domain": "remote.com", "ats_type": "greenhouse", "ats_slug": "remotecom"},
    {"name": "Deel", "domain": "deel.com", "ats_type": "ashby", "ats_slug": "deel"},
    {"name": "Grafana Labs", "domain": "grafana.com", "ats_type": "greenhouse", "ats_slug": "grafanalabs"},
    {"name": "Elastic", "domain": "elastic.co", "ats_type": "greenhouse", "ats_slug": "elastic"},
    {"name": "MongoDB", "domain": "mongodb.com", "ats_type": "greenhouse", "ats_slug": "mongodb"},
    {"name": "Canonical", "domain": "canonical.com", "ats_type": "greenhouse", "ats_slug": "canonical"},
    {"name": "Motorola Solutions", "domain": "motorolasolutions.com", "ats_type": "workday", "ats_slug": "motorolasolutions|wd5|Careers"},
    {"name": "Nokia", "domain": "nokia.com", "ats_type": "generic", "ats_slug": "", "career_url": "https://www.nokia.com/about-us/careers/"},
    {"name": "Comarch", "domain": "comarch.com", "ats_type": "generic", "ats_slug": "", "career_url": "https://career.comarch.com/"},
    {"name": "Asseco Poland", "domain": "asseco.com", "ats_type": "erecruiter", "ats_slug": "asseco"},
    {"name": "InPost", "domain": "inpost.pl", "ats_type": "erecruiter", "ats_slug": "inpost"},
    {"name": "mBank", "domain": "mbank.pl", "ats_type": "erecruiter", "ats_slug": "mbank"},
    {"name": "ING Hubs Poland", "domain": "ing.com", "ats_type": "workday", "ats_slug": "ing|wd3|ICS"},
    {"name": "UBS", "domain": "ubs.com", "ats_type": "generic", "ats_slug": "", "career_url": "https://jobs.ubs.com/TGnewUI/Search/Home/Home?partnerid=25008&siteid=5012"},
    {"name": "HSBC", "domain": "hsbc.com", "ats_type": "generic", "ats_slug": "", "career_url": "https://mycareer.hsbc.com/en_GB/external"},
    {"name": "Goldman Sachs", "domain": "goldmansachs.com", "ats_type": "generic", "ats_slug": "", "career_url": "https://higher.gs.com/"},
    {"name": "Nordea", "domain": "nordea.com", "ats_type": "workday", "ats_slug": "nordea|wd3|Nordea"},
    {"name": "Capgemini", "domain": "capgemini.com", "ats_type": "smartrecruiters", "ats_slug": "Capgemini"},
    {"name": "Accenture", "domain": "accenture.com", "ats_type": "workday", "ats_slug": "accenture|wd3|AccentureCareers"},
    {"name": "Schibsted", "domain": "schibsted.com", "ats_type": "smartrecruiters", "ats_slug": "Schibsted"},
]


def generate_candidate_slugs(company_name: str, domain: str = "") -> List[str]:
    """Generate likely ATS board slugs from company name and domain."""
    candidates: List[str] = []
    if domain:
        base_dom = domain.lower().removeprefix("www.").split(".")[0]
        if base_dom:
            candidates.append(base_dom)

    cleaned = re.sub(
        r"\b(sp\.?\s*z\.?\s*o\.?\s*o\.?|s\.a\.?|ltd|inc|llc|gmbh|poland|polska|group|technologies|technology|software|systems)\b",
        "",
        company_name.lower(),
    )
    tokens = re.findall(r"[a-z0-9]+", cleaned)
    if tokens:
        candidates.append("".join(tokens))
        candidates.append("-".join(tokens))
        if len(tokens) > 1:
            candidates.append(tokens[0])

    # Deduplicate preserving order
    seen: set[str] = set()
    unique: List[str] = []
    for c in candidates:
        if len(c) >= 2 and c not in seen:
            seen.add(c)
            unique.append(c)
    return unique[:4]


class CompanySeeder:
    """Discovers, probes, imports, and maintains thousands of Poland-active companies in SQLite."""

    def __init__(self, db: Database, client: AsyncHttpClient) -> None:
        self.db = db
        self.client = client

    async def seed_baseline(self) -> int:
        """Upsert curated baseline companies operating in Poland."""
        count = await self.db.bulk_upsert_companies(BASELINE_POLAND_COMPANIES)
        logger.info("Seeded %d baseline companies.", count)
        return count

    async def seed_from_job_boards(self, jj_pages: int = 10, nfj_pages: int = 8) -> int:
        """Extract unique employers, domains, and ATS URLs directly from Polish job boards."""
        discovered: Dict[str, DiscoveredCompany] = {}

        async def _collect(coro: Any, label: str) -> None:
            try:
                _, companies = await coro
                for comp in companies:
                    key = comp.name.strip().lower()
                    if not key:
                        continue
                    existing = discovered.get(key)
                    if existing is None or (existing.ats_type == "generic" and comp.ats_type != "generic"):
                        discovered[key] = comp
                logger.info("Seeder extracted %d companies from %s", len(companies), label)
            except Exception as exc:
                logger.warning("Seeder failed on %s: %s", label, exc)

        await asyncio.gather(
            _collect(scrape_justjoin(self.client, max_pages=jj_pages), "Just Join IT"),
            _collect(scrape_nofluffjobs(self.client, pages=nfj_pages), "No Fluff Jobs"),
            _collect(scrape_theprotocol(self.client), "TheProtocol.it"),
            _collect(scrape_bulldogjob(self.client), "Bulldogjob"),
            _collect(scrape_pracuj_pl(self.client), "Pracuj.pl"),
        )

        # Also extract employer lists directly from JustJoin & NoFluffJobs public endpoints
        extra_jj = await self._fetch_justjoin_companies_bulk(pages=jj_pages)
        for comp in extra_jj:
            key = comp.name.lower()
            if key not in discovered:
                discovered[key] = comp

        rows = [
            {
                "name": c.name,
                "domain": c.domain,
                "ats_type": c.ats_type,
                "ats_slug": c.ats_slug,
                "career_url": c.career_url,
                "priority": 50 if c.ats_type != "generic" else 100,
            }
            for c in discovered.values()
        ]
        saved = await self.db.bulk_upsert_companies(rows)
        logger.info("Seeder persisted %d unique companies from Polish job boards.", saved)
        return saved

    async def _fetch_justjoin_companies_bulk(self, pages: int = 10) -> List[DiscoveredCompany]:
        """Lightweight scan of Just Join IT listing pages solely to harvest unique company names/URLs."""
        headers = {
            "Accept": "application/json",
            "Origin": "https://justjoin.it",
            "Referer": "https://justjoin.it/",
            "Version": "2",
        }
        companies: Dict[str, DiscoveredCompany] = {}
        for page in range(1, pages + 1):
            data = await self.client.get_json(
                f"https://api.justjoin.it/v2/user-panel/offers?page={page}&perPage=100",
                headers=headers,
            )
            items = data.get("data", []) if isinstance(data, dict) else []
            if not items:
                break
            for item in items:
                cname = str(item.get("companyName", "")).strip()
                c_url = str(item.get("companyUrl", "") or "").strip()
                if not cname:
                    continue
                ats_t, ats_s = detect_ats_from_url(c_url)
                dom = urlparse(c_url).netloc.lower().removeprefix("www.") if c_url.startswith("http") else ""
                companies[cname.lower()] = DiscoveredCompany(
                    name=cname,
                    domain=dom,
                    ats_type=ats_t or "generic",
                    ats_slug=ats_s or "",
                    career_url=c_url if c_url.startswith("http") else "",
                )
            if len(items) < 100:
                break
        return list(companies.values())

    async def probe_companies_for_ats(self, limit: int = 200) -> int:
        """Probe unmapped companies against major ATS public APIs and validate active Poland/Remote jobs."""
        unmapped = await self.db.get_companies_without_ats(limit=limit)
        if not unmapped:
            return 0

        probe_sem = asyncio.Semaphore(25)
        matched_count = 0

        async def _probe_one(comp: Dict[str, Any]) -> None:
            nonlocal matched_count
            name = str(comp["name"])
            domain = str(comp.get("domain", ""))
            slugs = generate_candidate_slugs(name, domain)
            if not slugs:
                return

            async with probe_sem:
                found = await self._probe_slugs(slugs)
                if found:
                    ats_type, ats_slug = found
                    await self.db.upsert_company(
                        name=name,
                        domain=domain,
                        ats_type=ats_type,
                        ats_slug=ats_slug,
                        career_url=str(comp.get("career_url", "")),
                        priority=40,
                    )
                    matched_count += 1

        await asyncio.gather(*[_probe_one(c) for c in unmapped], return_exceptions=True)
        logger.info("ATS prober mapped %d / %d companies to active ATS boards.", matched_count, len(unmapped))
        return matched_count

    async def _probe_slugs(self, slugs: Sequence[str]) -> Optional[Tuple[str, str]]:
        """Check fast JSON ATS endpoints for a company slug and validate Poland/Remote relevance."""
        for slug in slugs:
            # 1. Greenhouse
            gh = await self.client.get_json(
                f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs",
                timeout=8,
            )
            if isinstance(gh, dict) and gh.get("jobs"):
                if self._has_poland_or_remote_jobs(gh["jobs"], loc_getter=lambda j: (j.get("location") or {}).get("name", "")):
                    return "greenhouse", slug

            # 2. Lever
            lv = await self.client.get_json(
                f"https://api.lever.co/v0/postings/{slug}?mode=json",
                timeout=8,
            )
            if isinstance(lv, list) and lv:
                if self._has_poland_or_remote_jobs(lv, loc_getter=lambda j: (j.get("categories") or {}).get("location", "")):
                    return "lever", slug

            # 3. Ashby
            ab = await self.client.get_json(
                f"https://api.ashbyhq.com/posting-api/job-board/{slug}",
                timeout=8,
            )
            if isinstance(ab, dict) and ab.get("jobs"):
                if self._has_poland_or_remote_jobs(ab["jobs"], loc_getter=lambda j: j.get("location", "")):
                    return "ashby", slug

            # 4. SmartRecruiters
            sr = await self.client.get_json(
                f"https://api.smartrecruiters.com/v1/companies/{slug}/postings?limit=20",
                timeout=8,
            )
            if isinstance(sr, dict) and sr.get("content"):
                if self._has_poland_or_remote_jobs(
                    sr["content"],
                    loc_getter=lambda j: f"{(j.get('location') or {}).get('city', '')} {(j.get('location') or {}).get('country', '')}",
                ):
                    return "smartrecruiters", slug

            # 5. Recruitee
            rc = await self.client.get_json(
                f"https://{slug}.recruitee.com/api/offers/",
                timeout=8,
            )
            if isinstance(rc, dict) and rc.get("offers"):
                if self._has_poland_or_remote_jobs(
                    rc["offers"],
                    loc_getter=lambda j: f"{j.get('location', '')} {j.get('country', '')}",
                ):
                    return "recruitee", slug

            # 6. Traffit (Poland-native ATS)
            tr = await self.client.get_json(
                f"https://{slug}.traffit.com/public/job_posts/published",
                timeout=8,
            )
            if isinstance(tr, (list, dict)) and tr:
                items = tr if isinstance(tr, list) else tr.get("data", [])
                if items:
                    return "traffit", slug
        return None

    @staticmethod
    def _has_poland_or_remote_jobs(jobs: Sequence[Dict[str, Any]], loc_getter: Any) -> bool:
        for j in jobs[:50]:
            loc = str(loc_getter(j) or "")
            title = str(j.get("title") or j.get("text") or j.get("name") or "")
            relevant, _ = check_poland_relevance(loc, title=title)
            if relevant:
                return True
        return False

    async def import_from_file(self, file_path: str) -> int:
        """Bulk import companies from a CSV or JSON file."""
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"Import file not found: {file_path}")

        records: List[Dict[str, Any]] = []
        if path.suffix.lower() == ".json":
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                for item in data:
                    if isinstance(item, dict) and item.get("name"):
                        records.append(self._normalize_import_row(item))
        elif path.suffix.lower() == ".csv":
            with path.open("r", encoding="utf-8-sig", newline="") as fh:
                reader = csv.DictReader(fh)
                for row in reader:
                    if row.get("name"):
                        records.append(self._normalize_import_row(row))
        else:
            raise ValueError("Unsupported file format. Use .csv or .json.")

        saved = await self.db.bulk_upsert_companies(records)
        logger.info("Imported %d companies from %s", saved, file_path)
        return saved

    @staticmethod
    def _normalize_import_row(row: Dict[str, Any]) -> Dict[str, Any]:
        career_url = str(row.get("career_url", "")).strip()
        ats_type = str(row.get("ats_type", "")).strip().lower()
        ats_slug = str(row.get("ats_slug", "")).strip()
        if (not ats_type or ats_type == "generic") and career_url:
            det_t, det_s = detect_ats_from_url(career_url)
            if det_t:
                ats_type = det_t
                ats_slug = det_s or ats_slug
        return {
            "name": str(row.get("name", "")).strip(),
            "domain": str(row.get("domain", "")).strip(),
            "ats_type": ats_type or "generic",
            "ats_slug": ats_slug,
            "career_url": career_url,
            "is_active": str(row.get("is_active", "true")).lower() not in ("0", "false", "no"),
            "priority": int(row.get("priority") or 80),
        }

    async def run_full_seed(self, probe_limit: int = 150) -> Dict[str, int]:
        """Run baseline seed + job board company extraction + ATS probing."""
        baseline = await self.seed_baseline()
        boards = await self.seed_from_job_boards()
        probed = await self.probe_companies_for_ats(limit=probe_limit)
        total = await self.db.get_company_count(active_only=True)
        return {
            "baseline_upserted": baseline,
            "boards_upserted": boards,
            "ats_probed": probed,
            "total_active_companies": total,
        }


async def _cli_main() -> None:
    parser = argparse.ArgumentParser(description="Poland Job Hunter - Company Seeder CLI")
    parser.add_argument("--seed-baseline", action="store_true", help="Seed curated Poland companies")
    parser.add_argument("--seed-boards", action="store_true", help="Extract companies from Polish job boards")
    parser.add_argument("--probe-ats", type=int, default=0, help="Probe N unmapped companies against ATS APIs")
    parser.add_argument("--import-file", type=str, default="", help="Bulk import companies from CSV or JSON")
    parser.add_argument("--full", action="store_true", help="Run baseline + boards + ATS probing")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    settings = get_settings()
    db = Database(settings.database_path)
    await db.connect()
    client = AsyncHttpClient(
        concurrency=settings.concurrency_limit,
        timeout_seconds=settings.request_timeout_seconds,
        max_retries=settings.max_retries,
        impersonate=settings.impersonate_browser,
        proxies=settings.proxy_list,
    )
    await client.start()

    try:
        seeder = CompanySeeder(db, client)
        if args.import_file:
            await seeder.import_from_file(args.import_file)
        if args.seed_baseline:
            await seeder.seed_baseline()
        if args.seed_boards:
            await seeder.seed_from_job_boards()
        if args.probe_ats > 0:
            await seeder.probe_companies_for_ats(limit=args.probe_ats)
        if args.full or not any([args.import_file, args.seed_baseline, args.seed_boards, args.probe_ats]):
            summary = await seeder.run_full_seed()
            print(json.dumps(summary, indent=2))
    finally:
        await client.close()
        await db.close()


if __name__ == "__main__":
    asyncio.run(_cli_main())
