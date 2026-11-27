"""Job board scrapers for Poland: LinkedIn (Guest API), Indeed, Just Join IT, No Fluff Jobs, Pracuj.pl, TheProtocol.it, Bulldogjob."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any, Callable, Coroutine, Dict, List, Optional, Tuple
from urllib.parse import quote_plus, urljoin, urlparse

from bs4 import BeautifulSoup

from .ats_scrapers import _parse_jsonld_text, detect_ats_from_url
from .base import (
    BS_HTML_PARSER,
    AsyncHttpClient,
    DiscoveredCompany,
    JobPosting,
    html_to_clean_text,
    normalize_published_at,
)

logger = logging.getLogger(__name__)


def _extract_domain(url: str) -> str:
    if not url:
        return ""
    host = urlparse(url).netloc.lower().removeprefix("www.")
    # Ignore job board hosts themselves
    for board in (
        "linkedin.com",
        "indeed.com",
        "justjoin.it",
        "nofluffjobs.com",
        "pracuj.pl",
        "theprotocol.it",
        "bulldogjob.pl",
        "bulldogjob.com",
    ):
        if host.endswith(board):
            return ""
    return host


def _company_from_url(name: str, url: str = "") -> Optional[DiscoveredCompany]:
    cleaned_name = (name or "").strip()
    if not cleaned_name:
        return None
    ats_type, ats_slug = detect_ats_from_url(url)
    domain = _extract_domain(url)
    return DiscoveredCompany(
        name=cleaned_name,
        domain=domain,
        ats_type=ats_type or "generic",
        ats_slug=ats_slug or "",
        career_url=url if domain else "",
    )


# ----------------------------------------------------------------------
# 1. LinkedIn (Guest API)
# ----------------------------------------------------------------------


async def scrape_linkedin_guest(
    client: AsyncHttpClient,
    keywords_list: Optional[List[str]] = None,
) -> Tuple[List[JobPosting], List[DiscoveredCompany]]:
    """Scrape public LinkedIn Guest Jobs API for Poland (past 24h)."""
    queries = keywords_list or [
        "Software Engineer",
        "Backend Engineer",
        "Python",
        "DevOps",
        "Data Engineer",
    ]
    seen_ids: set[str] = set()
    raw_cards: List[Dict[str, str]] = []

    for kw in queries:
        url = (
            "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
            f"?keywords={quote_plus(kw)}&location=Poland&f_TPR=r86400&start=0"
        )
        html_text = await client.get_text(
            url,
            headers={
                "Referer": "https://www.linkedin.com/jobs/search/",
                "Accept": "text/html,application/xhtml+xml",
            },
        )
        if not html_text:
            continue
        soup = BeautifulSoup(html_text, BS_HTML_PARSER)
        for li in soup.select("li"):
            card = li.select_one("div.base-card") or li
            urn = str(card.get("data-entity-urn", "") or "")
            id_match = re.search(r"(\d+)$", urn)
            link_el = li.select_one("a.base-card__full-link, a[href*='/jobs/view/']")
            href = str(link_el.get("href", "")).split("?")[0] if link_el else ""
            if not id_match and href:
                id_match = re.search(r"-(\d+)(?:/|$)", href)
            if not id_match:
                continue
            job_id = id_match.group(1)
            if job_id in seen_ids:
                continue
            seen_ids.add(job_id)

            title_el = li.select_one("h3.base-search-card__title")
            comp_el = li.select_one("h4.base-search-card__subtitle")
            loc_el = li.select_one("span.job-search-card__location")
            time_el = li.select_one("time")

            raw_cards.append(
                {
                    "job_id": job_id,
                    "title": title_el.get_text(" ", strip=True) if title_el else "",
                    "company": comp_el.get_text(" ", strip=True) if comp_el else "",
                    "location": loc_el.get_text(" ", strip=True) if loc_el else "Poland",
                    "published_at": str(time_el.get("datetime", "")) if time_el else "",
                    "url": href or f"https://www.linkedin.com/jobs/view/{job_id}/",
                }
            )

    async def _fetch_li_detail(card: Dict[str, str]) -> Optional[Tuple[JobPosting, Optional[DiscoveredCompany]]]:
        jid = card["job_id"]
        detail_url = f"https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{jid}"
        detail_html = await client.get_text(detail_url)
        desc = card["title"]
        exp_level = ""
        apply_url = card["url"]
        pub = normalize_published_at(card["published_at"])

        if detail_html:
            dsoup = BeautifulSoup(detail_html, BS_HTML_PARSER)
            desc_el = dsoup.select_one("div.show-more-less-html__markup, div.description__text")
            if desc_el:
                desc = html_to_clean_text(str(desc_el))
            for li in dsoup.select("li.description__job-criteria-item"):
                hdr = li.select_one("h3")
                val = li.select_one("span.description__job-criteria-text")
                if hdr and val and "seniority" in hdr.get_text(strip=True).lower():
                    exp_level = val.get_text(" ", strip=True)
            ext_apply = dsoup.select_one("a.apply-button[href], code#applyUrl")
            if ext_apply:
                if ext_apply.name == "code":
                    candidate = ext_apply.get_text(strip=True).strip('"')
                    if candidate.startswith("http"):
                        apply_url = candidate
                elif ext_apply.get("href"):
                    href_val = str(ext_apply["href"])
                    if href_val.startswith("http") and "linkedin.com" not in href_val:
                        apply_url = href_val

        title = card["title"]
        company = card["company"]
        if not title or not company:
            return None

        jp = JobPosting(
            external_id=jid,
            source_name="LinkedIn",
            company_name=company,
            job_title=title,
            location=card["location"] or "Poland",
            apply_url=apply_url,
            description_text=desc,
            published_at=pub,
            experience_level=exp_level,
            is_remote="remote" in (card["location"] + title).lower(),
            trust_source_poland=True,
        )
        dc = _company_from_url(company, apply_url)
        return jp, dc

    results = await asyncio.gather(*[_fetch_li_detail(c) for c in raw_cards[:40]], return_exceptions=True)
    jobs: List[JobPosting] = []
    companies: List[DiscoveredCompany] = []
    for res in results:
        if isinstance(res, tuple):
            jobs.append(res[0])
            if res[1]:
                companies.append(res[1])
    return jobs, companies


# ----------------------------------------------------------------------
# 2. Indeed Poland
# ----------------------------------------------------------------------


async def scrape_indeed_pl(
    client: AsyncHttpClient,
    keywords_list: Optional[List[str]] = None,
) -> Tuple[List[JobPosting], List[DiscoveredCompany]]:
    """Scrape Indeed Poland (pl.indeed.com) search results and job details."""
    queries = keywords_list or ["software engineer", "python", "devops", "data engineer"]
    jobs: List[JobPosting] = []
    companies: List[DiscoveredCompany] = []
    seen_keys: set[str] = set()

    for kw in queries:
        search_url = f"https://pl.indeed.com/jobs?q={quote_plus(kw)}&l=Poland&sort=date&fromage=3"
        html_text = await client.get_text(search_url)
        if not html_text:
            continue

        # Try embedded mosaic JSON first
        cards_data: List[Dict[str, Any]] = []
        m = re.search(
            r'window\.mosaic\.providerData\["mosaic-provider-jobcards"\]\s*=\s*(\{.*?\});\s*</script>',
            html_text,
            re.DOTALL,
        )
        if m:
            try:
                parsed = json.loads(m.group(1))
                cards_data = (
                    parsed.get("metaData", {})
                    .get("mosaicProviderJobCardsModel", {})
                    .get("results", [])
                )
            except json.JSONDecodeError:
                cards_data = []

        if cards_data:
            for item in cards_data:
                jk = str(item.get("jobkey", "")).strip()
                title = str(item.get("title") or item.get("displayTitle") or "").strip()
                company = str(item.get("company", "")).strip()
                if not jk or not title or not company or jk in seen_keys:
                    continue
                seen_keys.add(jk)
                location = str(item.get("formattedLocation") or "Poland").strip()
                snippet = html_to_clean_text(str(item.get("snippet", "")))
                salary = ""
                sal_obj = item.get("extractedSalary") or {}
                if sal_obj.get("min") or sal_obj.get("max"):
                    salary = f"{sal_obj.get('min', '')}-{sal_obj.get('max', '')} {sal_obj.get('type', '')}".strip()
                pub = normalize_published_at(item.get("pubDate") or item.get("formattedRelativeTime"))
                apply_url = f"https://pl.indeed.com/viewjob?jk={jk}"
                jobs.append(
                    JobPosting(
                        external_id=jk,
                        source_name="Indeed",
                        company_name=company,
                        job_title=title,
                        location=location,
                        apply_url=apply_url,
                        description_text=snippet or title,
                        published_at=pub,
                        salary=salary,
                        is_remote="remote" in (location + title).lower() or "zdal" in (location + title).lower(),
                        trust_source_poland=True,
                    )
                )
                companies.append(DiscoveredCompany(name=company))
        else:
            # HTML card fallback
            soup = BeautifulSoup(html_text, BS_HTML_PARSER)
            for a in soup.select("a[data-jk], a.jcs-JobTitle"):
                jk = str(a.get("data-jk", "")).strip()
                if not jk:
                    href = str(a.get("href", ""))
                    jk_m = re.search(r"jk=([a-zA-Z0-9]+)", href)
                    jk = jk_m.group(1) if jk_m else ""
                title = a.get_text(" ", strip=True)
                if not jk or not title or jk in seen_keys:
                    continue
                seen_keys.add(jk)
                parent = a.find_parent("td") or a.find_parent("div")
                comp_el = parent.select_one("[data-testid='company-name'], span.companyName") if parent else None
                loc_el = parent.select_one("[data-testid='text-location'], div.companyLocation") if parent else None
                company = comp_el.get_text(" ", strip=True) if comp_el else "Unknown"
                location = loc_el.get_text(" ", strip=True) if loc_el else "Poland"
                jobs.append(
                    JobPosting(
                        external_id=jk,
                        source_name="Indeed",
                        company_name=company,
                        job_title=title,
                        location=location,
                        apply_url=f"https://pl.indeed.com/viewjob?jk={jk}",
                        description_text=title,
                        is_remote="remote" in (location + title).lower(),
                        trust_source_poland=True,
                    )
                )
                if company != "Unknown":
                    companies.append(DiscoveredCompany(name=company))

    # Enrich top Indeed jobs with full description from viewjob
    async def _enrich_indeed(job: JobPosting) -> None:
        page = await client.get_text(job.apply_url)
        if not page:
            return
        psoup = BeautifulSoup(page, BS_HTML_PARSER)
        desc_el = psoup.select_one("#jobDescriptionText")
        if desc_el:
            clean = html_to_clean_text(str(desc_el))
            if clean:
                job.description_text = clean

    await asyncio.gather(*[_enrich_indeed(j) for j in jobs[:20]], return_exceptions=True)
    return jobs, companies


# ----------------------------------------------------------------------
# 3. Just Join IT
# ----------------------------------------------------------------------


async def scrape_justjoin(
    client: AsyncHttpClient,
    max_pages: int = 3,
) -> Tuple[List[JobPosting], List[DiscoveredCompany]]:
    """Scrape Just Join IT public offers API + offer details."""
    headers = {
        "Accept": "application/json",
        "Origin": "https://justjoin.it",
        "Referer": "https://justjoin.it/",
        "Version": "2",
    }
    raw_offers: List[Dict[str, Any]] = []
    for page in range(1, max_pages + 1):
        url = f"https://api.justjoin.it/v2/user-panel/offers?page={page}&perPage=100&sortBy=newest"
        data = await client.get_json(url, headers=headers)
        if isinstance(data, dict) and isinstance(data.get("data"), list):
            batch = data["data"]
            raw_offers.extend(batch)
            if len(batch) < 100:
                break
        elif isinstance(data, list):
            raw_offers.extend(data)
            break
        else:
            break

    companies_map: Dict[str, DiscoveredCompany] = {}
    for item in raw_offers:
        cname = str(item.get("companyName", "")).strip()
        if cname:
            c_url = str(item.get("companyUrl", "") or "")
            dc = _company_from_url(cname, c_url)
            if dc:
                companies_map[cname.lower()] = dc

    async def _fetch_jj_detail(item: Dict[str, Any]) -> Optional[JobPosting]:
        slug = str(item.get("slug") or item.get("id") or "").strip()
        title = str(item.get("title", "")).strip()
        company = str(item.get("companyName", "")).strip()
        if not slug or not title or not company:
            return None

        detail = await client.get_json(
            f"https://api.justjoin.it/v2/user-panel/offers/{slug}",
            headers=headers,
        )
        city = str(item.get("city", "")).strip()
        country = str(item.get("countryCode", "") or "PL").strip()
        workplace = str(item.get("workplaceType", "")).lower()
        location = f"{city}, {country}".strip(", ") if city else "Poland"
        if workplace == "remote" and "remote" not in location.lower():
            location = f"{location} (Remote)"

        salary_parts: List[str] = []
        for emp in item.get("employmentTypes", []) or []:
            s_from = emp.get("from")
            s_to = emp.get("to")
            curr = str(emp.get("currency", "PLN")).upper()
            etype = str(emp.get("type", "")).upper()
            if s_from or s_to:
                salary_parts.append(f"{s_from or ''}-{s_to or ''} {curr} ({etype})".strip())

        skills_list = [
            str(s.get("name", ""))
            for s in (item.get("requiredSkills") or item.get("skills") or [])
            if isinstance(s, dict) and s.get("name")
        ]

        desc = ""
        apply_url = f"https://justjoin.it/job-offer/{slug}"
        if isinstance(detail, dict):
            body_html = str(detail.get("body") or detail.get("description") or "")
            desc = html_to_clean_text(body_html)
            ext_apply = str(detail.get("applyUrl") or detail.get("applyingUrl") or "").strip()
            if ext_apply.startswith("http"):
                ats_t, ats_s = detect_ats_from_url(ext_apply)
                if ats_t and company.lower() in companies_map:
                    companies_map[company.lower()].ats_type = ats_t
                    companies_map[company.lower()].ats_slug = ats_s or ""
                    companies_map[company.lower()].career_url = ext_apply
                apply_url = ext_apply

        if not desc:
            desc = f"{title} at {company}\nSkills: {', '.join(skills_list)}"
        elif skills_list:
            desc = f"Required Skills: {', '.join(skills_list)}\n\n{desc}"

        return JobPosting(
            external_id=slug,
            source_name="Just Join IT",
            company_name=company,
            job_title=title,
            location=location,
            apply_url=apply_url,
            description_text=desc,
            published_at=normalize_published_at(item.get("publishedAt")),
            experience_level=str(item.get("experienceLevel", "")),
            salary=" / ".join(salary_parts),
            is_remote=workplace == "remote" or bool(item.get("remoteInterview")),
            trust_source_poland=True,
        )

    results = await asyncio.gather(*[_fetch_jj_detail(it) for it in raw_offers[:60]], return_exceptions=True)
    jobs = [r for r in results if isinstance(r, JobPosting)]
    return jobs, list(companies_map.values())


# ----------------------------------------------------------------------
# 4. No Fluff Jobs
# ----------------------------------------------------------------------


async def scrape_nofluffjobs(
    client: AsyncHttpClient,
    pages: int = 2,
) -> Tuple[List[JobPosting], List[DiscoveredCompany]]:
    """Scrape No Fluff Jobs search API + full posting details."""
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "Origin": "https://nofluffjobs.com",
        "Referer": "https://nofluffjobs.com/",
    }
    raw_postings: List[Dict[str, Any]] = []
    for page in range(1, pages + 1):
        url = f"https://nofluffjobs.com/api/search/posting?page={page}&salaryCurrency=PLN&salaryPeriod=month"
        payload = {"criteriaSearch": {"country": ["PL"]}, "pageSize": 50}
        data = await client.post_json(url, json_body=payload, headers=headers)
        if isinstance(data, dict) and isinstance(data.get("postings"), list):
            raw_postings.extend(data["postings"])
        else:
            break

    companies_map: Dict[str, DiscoveredCompany] = {}
    for p in raw_postings:
        cname = str(p.get("name", "")).strip()
        if cname:
            companies_map[cname.lower()] = DiscoveredCompany(name=cname)

    async def _fetch_nfj_detail(item: Dict[str, Any]) -> Optional[JobPosting]:
        pid = str(item.get("id") or item.get("url") or "").strip()
        title = str(item.get("title", "")).strip()
        company = str(item.get("name", "")).strip()
        if not pid or not title or not company:
            return None

        detail = await client.get_json(f"https://nofluffjobs.com/api/posting/{pid}", headers=headers)
        loc_obj = item.get("location") or {}
        places = loc_obj.get("places", []) or []
        cities = [str(pl.get("city", "")) for pl in places if isinstance(pl, dict) and pl.get("city")]
        is_remote = bool(loc_obj.get("fullyRemote")) or "remote" in " ".join(cities).lower()
        location = ", ".join(dict.fromkeys(cities)) or ("Remote Poland" if is_remote else "Poland")

        sal = item.get("salary") or {}
        salary = ""
        if sal.get("from") or sal.get("to"):
            salary = f"{sal.get('from', '')}-{sal.get('to', '')} {sal.get('currency', 'PLN')}".strip()

        seniority_list = item.get("seniority") or []
        exp_level = ", ".join(str(s) for s in seniority_list)

        desc_sections: List[str] = []
        apply_url = f"https://nofluffjobs.com/pl/job/{item.get('url') or pid}"
        if isinstance(detail, dict):
            reqs = detail.get("requirements") or {}
            musts = [str(m.get("value", "")) for m in (reqs.get("musts") or []) if m.get("value")]
            nices = [str(n.get("value", "")) for n in (reqs.get("nices") or []) if n.get("value")]
            if musts:
                desc_sections.append("Must have: " + ", ".join(musts))
            if nices:
                desc_sections.append("Nice to have: " + ", ".join(nices))

            details_obj = detail.get("details") or {}
            if details_obj.get("description"):
                desc_sections.append(html_to_clean_text(str(details_obj["description"])))
            if reqs.get("description"):
                desc_sections.append(html_to_clean_text(str(reqs["description"])))

            basics = detail.get("basics") or {}
            ext_url = str((detail.get("apply") or {}).get("url") or "").strip()
            if ext_url.startswith("http"):
                ats_t, ats_s = detect_ats_from_url(ext_url)
                if ats_t and company.lower() in companies_map:
                    companies_map[company.lower()].ats_type = ats_t
                    companies_map[company.lower()].ats_slug = ats_s or ""
                    companies_map[company.lower()].career_url = ext_url
                apply_url = ext_url
            elif basics.get("companyUrl"):
                c_url = str(basics["companyUrl"])
                if company.lower() in companies_map:
                    companies_map[company.lower()].domain = _extract_domain(c_url)
                    companies_map[company.lower()].career_url = c_url

        return JobPosting(
            external_id=pid,
            source_name="No Fluff Jobs",
            company_name=company,
            job_title=title,
            location=location,
            apply_url=apply_url,
            description_text="\n\n".join(s for s in desc_sections if s) or title,
            published_at=normalize_published_at(item.get("posted") or item.get("renewed")),
            experience_level=exp_level,
            salary=salary,
            is_remote=is_remote,
            trust_source_poland=True,
        )

    results = await asyncio.gather(*[_fetch_nfj_detail(it) for it in raw_postings[:50]], return_exceptions=True)
    jobs = [r for r in results if isinstance(r, JobPosting)]
    return jobs, list(companies_map.values())


# ----------------------------------------------------------------------
# 5. Pracuj.pl
# ----------------------------------------------------------------------


def _extract_next_data(html_text: str) -> Optional[Dict[str, Any]]:
    if not html_text:
        return None
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html_text, re.DOTALL)
    if not m:
        return None
    try:
        return json.loads(m.group(1))
    except json.JSONDecodeError:
        return None


def _find_offers_recursive(node: Any, out: List[Dict[str, Any]]) -> None:
    if isinstance(node, dict):
        if "jobTitle" in node and ("companyName" in node or "employerName" in node):
            out.append(node)
            return
        for val in node.values():
            _find_offers_recursive(val, out)
    elif isinstance(node, list):
        for item in node:
            _find_offers_recursive(item, out)


async def scrape_pracuj_pl(
    client: AsyncHttpClient,
    urls: Optional[List[str]] = None,
) -> Tuple[List[JobPosting], List[DiscoveredCompany]]:
    """Scrape Pracuj.pl & IT.Pracuj.pl via embedded Next.js state + offer details."""
    targets = urls or [
        "https://it.pracuj.pl/praca?et=17&its=backend,fullstack,devops,big-data-science,testing",
        "https://www.pracuj.pl/praca/english;kw",
    ]
    raw_offers: List[Dict[str, Any]] = []
    for url in targets:
        html_text = await client.get_text(url)
        if not html_text:
            continue
        nd = _extract_next_data(html_text)
        if nd:
            _find_offers_recursive(nd, raw_offers)

    companies_map: Dict[str, DiscoveredCompany] = {}
    dedup_offers: Dict[str, Dict[str, Any]] = {}
    for item in raw_offers:
        title = str(item.get("jobTitle", "")).strip()
        company = str(item.get("companyName") or item.get("employerName") or "").strip()
        if not title or not company:
            continue
        companies_map[company.lower()] = DiscoveredCompany(name=company)
        oid = str(item.get("groupId") or item.get("offerId") or f"{company}:{title}")
        dedup_offers.setdefault(oid, item)

    async def _fetch_pracuj_detail(oid: str, item: Dict[str, Any]) -> Optional[JobPosting]:
        title = str(item.get("jobTitle", "")).strip()
        company = str(item.get("companyName") or item.get("employerName") or "").strip()
        offers_sub = item.get("offers") or [{}]
        first_offer = offers_sub[0] if isinstance(offers_sub, list) and offers_sub else {}
        offer_url = str(first_offer.get("offerAbsoluteUri") or item.get("offerAbsoluteUri") or "")
        location = str(
            first_offer.get("displayWorkplace")
            or item.get("displayWorkplace")
            or "Poland"
        ).strip()
        salary = str(item.get("salaryDisplayText") or "").strip()
        pub = normalize_published_at(item.get("lastPublicated"))
        exp_levels = item.get("positionLevels") or []
        exp = ", ".join(str(x) for x in exp_levels) if isinstance(exp_levels, list) else str(exp_levels)
        desc = html_to_clean_text(str(item.get("jobDescription") or title))

        if offer_url:
            detail_html = await client.get_text(offer_url)
            if detail_html:
                jp_ld = _extract_jsonld_from_page(detail_html, offer_url, "Pracuj.pl", company)
                if jp_ld and len(jp_ld.description_text) > len(desc):
                    desc = jp_ld.description_text
                else:
                    dsoup = BeautifulSoup(detail_html, BS_HTML_PARSER)
                    sections = dsoup.select("[data-test='section-responsibilities'], [data-test='section-requirements'], [data-test='section-offered']")
                    if sections:
                        desc = "\n\n".join(html_to_clean_text(str(s)) for s in sections)

        if not offer_url:
            offer_url = "https://www.pracuj.pl/praca"

        return JobPosting(
            external_id=oid,
            source_name="Pracuj.pl",
            company_name=company,
            job_title=title,
            location=location,
            apply_url=offer_url,
            description_text=desc,
            published_at=pub,
            experience_level=exp,
            salary=salary,
            is_remote="zdal" in location.lower() or "remote" in location.lower(),
            trust_source_poland=True,
        )

    results = await asyncio.gather(
        *[_fetch_pracuj_detail(oid, it) for oid, it in list(dedup_offers.items())[:40]],
        return_exceptions=True,
    )
    jobs = [r for r in results if isinstance(r, JobPosting)]
    return jobs, list(companies_map.values())


# ----------------------------------------------------------------------
# 6. TheProtocol.it
# ----------------------------------------------------------------------


async def scrape_theprotocol(
    client: AsyncHttpClient,
) -> Tuple[List[JobPosting], List[DiscoveredCompany]]:
    """Scrape TheProtocol.it IT job board via Next.js data & offer pages."""
    url = "https://theprotocol.it/filtry/english;lang"
    html_text = await client.get_text(url)
    if not html_text:
        html_text = await client.get_text("https://theprotocol.it/")
    if not html_text:
        return [], []

    nd = _extract_next_data(html_text)
    raw_offers: List[Dict[str, Any]] = []
    if nd:
        _find_protocol_offers(nd, raw_offers)

    companies_map: Dict[str, DiscoveredCompany] = {}
    jobs: List[JobPosting] = []

    async def _process_tp(item: Dict[str, Any]) -> Optional[JobPosting]:
        title = str(item.get("title") or item.get("jobTitle") or "").strip()
        company = str(item.get("employer") or item.get("companyName") or "").strip()
        if not title or not company:
            return None
        companies_map[company.lower()] = DiscoveredCompany(name=company)
        slug = str(item.get("offerUrlName") or item.get("id") or "")
        offer_url = f"https://theprotocol.it/szczegoly/praca/{slug}" if slug and not slug.startswith("http") else (slug or "https://theprotocol.it/")
        workplaces = item.get("workplaces") or []
        cities = [str(w.get("city", "")) for w in workplaces if isinstance(w, dict) and w.get("city")]
        work_modes = [str(w).lower() for w in (item.get("workModes") or [])]
        is_remote = "remote" in " ".join(work_modes) or "zdal" in " ".join(work_modes)
        location = ", ".join(dict.fromkeys(cities)) or ("Remote Poland" if is_remote else "Poland")
        techs = [str(t) for t in (item.get("technologies") or [])]
        desc = f"Technologies: {', '.join(techs)}" if techs else title

        detail_html = await client.get_text(offer_url)
        if detail_html:
            jp = _extract_jsonld_from_page(detail_html, offer_url, "TheProtocol.it", company)
            if jp and jp.description_text:
                desc = f"{desc}\n\n{jp.description_text}" if techs else jp.description_text

        return JobPosting(
            external_id=str(item.get("id") or slug or offer_url),
            source_name="TheProtocol.it",
            company_name=company,
            job_title=title,
            location=location,
            apply_url=offer_url,
            description_text=desc,
            published_at=normalize_published_at(item.get("publicationDateUtc")),
            experience_level=", ".join(str(x) for x in (item.get("positionLevels") or [])),
            is_remote=is_remote,
            trust_source_poland=True,
        )

    results = await asyncio.gather(*[_process_tp(it) for it in raw_offers[:40]], return_exceptions=True)
    jobs = [r for r in results if isinstance(r, JobPosting)]
    return jobs, list(companies_map.values())


def _find_protocol_offers(node: Any, out: List[Dict[str, Any]]) -> None:
    if isinstance(node, dict):
        if "title" in node and ("employer" in node or "technologies" in node) and ("offerUrlName" in node or "id" in node):
            out.append(node)
            return
        for val in node.values():
            _find_protocol_offers(val, out)
    elif isinstance(node, list):
        for item in node:
            _find_protocol_offers(item, out)


# ----------------------------------------------------------------------
# 7. Bulldogjob
# ----------------------------------------------------------------------


async def scrape_bulldogjob(
    client: AsyncHttpClient,
) -> Tuple[List[JobPosting], List[DiscoveredCompany]]:
    """Scrape Bulldogjob Poland IT listings."""
    url = "https://bulldogjob.pl/companies/jobs/s/order,published,desc"
    html_text = await client.get_text(url)
    if not html_text:
        return [], []

    soup = BeautifulSoup(html_text, BS_HTML_PARSER)
    job_links: List[str] = []
    for a in soup.select("a[href*='/companies/jobs/']"):
        href = str(a.get("href", "")).strip()
        if "/companies/jobs/" in href and "/s/" not in href and not href.endswith("/companies/jobs"):
            full = urljoin("https://bulldogjob.pl", href)
            if full not in job_links:
                job_links.append(full)

    companies_map: Dict[str, DiscoveredCompany] = {}

    # Also parse __NEXT_DATA__ if present
    nd = _extract_next_data(html_text)
    if nd:
        _collect_bulldog_companies(nd, companies_map)

    async def _fetch_bd_job(jurl: str) -> Optional[JobPosting]:
        page = await client.get_text(jurl)
        if not page:
            return None
        jp = _extract_jsonld_from_page(page, jurl, "Bulldogjob", "")
        if jp and jp.company_name:
            companies_map[jp.company_name.lower()] = DiscoveredCompany(name=jp.company_name)
            jp.trust_source_poland = True
            return jp
        psoup = BeautifulSoup(page, BS_HTML_PARSER)
        h1 = psoup.find("h1")
        title = h1.get_text(" ", strip=True) if h1 else ""
        if not title:
            return None
        comp_el = psoup.select_one("h2, a[href*='/companies/profiles/']")
        company = comp_el.get_text(" ", strip=True) if comp_el else "Unknown"
        if company != "Unknown":
            companies_map[company.lower()] = DiscoveredCompany(name=company)
        main = psoup.find("main") or psoup.body
        return JobPosting(
            external_id=jurl,
            source_name="Bulldogjob",
            company_name=company,
            job_title=title,
            location="Poland",
            apply_url=jurl,
            description_text=html_to_clean_text(str(main)) if main else title,
            is_remote="remote" in (title + (main.get_text() if main else "")).lower(),
            trust_source_poland=True,
        )

    results = await asyncio.gather(*[_fetch_bd_job(u) for u in job_links[:35]], return_exceptions=True)
    jobs = [r for r in results if isinstance(r, JobPosting)]
    return jobs, list(companies_map.values())


def _collect_bulldog_companies(node: Any, out: Dict[str, DiscoveredCompany]) -> None:
    if isinstance(node, dict):
        comp = node.get("company")
        if isinstance(comp, dict) and comp.get("name"):
            cname = str(comp["name"]).strip()
            out[cname.lower()] = DiscoveredCompany(name=cname)
        for v in node.values():
            _collect_bulldog_companies(v, out)
    elif isinstance(node, list):
        for item in node:
            _collect_bulldog_companies(item, out)


def _extract_jsonld_from_page(
    html_text: str,
    page_url: str,
    source_name: str,
    default_company: str,
) -> Optional[JobPosting]:
    soup = BeautifulSoup(html_text, BS_HTML_PARSER)
    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        job = _parse_jsonld_text(script.string or "", page_url, source_name, default_company)
        if job:
            return job
    return None


JOB_BOARD_SCRAPERS: Dict[
    str,
    Callable[[AsyncHttpClient], Coroutine[Any, Any, Tuple[List[JobPosting], List[DiscoveredCompany]]]],
] = {
    "linkedin": scrape_linkedin_guest,
    "indeed": scrape_indeed_pl,
    "justjoinit": scrape_justjoin,
    "nofluffjobs": scrape_nofluffjobs,
    "pracuj": scrape_pracuj_pl,
    "theprotocol": scrape_theprotocol,
    "bulldogjob": scrape_bulldogjob,
}


async def scrape_all_job_boards(
    client: AsyncHttpClient,
    enabled_boards: Optional[List[str]] = None,
) -> Tuple[List[JobPosting], List[DiscoveredCompany], int]:
    """Run all configured job board scrapers concurrently and aggregate jobs + discovered companies."""
    selected = (
        {b.lower(): fn for b, fn in JOB_BOARD_SCRAPERS.items() if b.lower() in enabled_boards}
        if enabled_boards
        else JOB_BOARD_SCRAPERS
    )
    tasks = {name: asyncio.create_task(fn(client)) for name, fn in selected.items()}
    all_jobs: List[JobPosting] = []
    all_companies: Dict[str, DiscoveredCompany] = {}
    errors = 0

    results = await asyncio.gather(*tasks.values(), return_exceptions=True)
    for name, res in zip(tasks.keys(), results):
        if isinstance(res, Exception):
            errors += 1
            logger.warning("Job board scraper '%s' failed: %s", name, res)
            continue
        jobs, companies = res
        logger.info("Board '%s': scraped %d jobs, discovered %d companies", name, len(jobs), len(companies))
        all_jobs.extend(jobs)
        for comp in companies:
            key = comp.name.lower()
            existing = all_companies.get(key)
            if existing is None or (existing.ats_type == "generic" and comp.ats_type != "generic"):
                all_companies[key] = comp

    return all_jobs, list(all_companies.values()), errors
