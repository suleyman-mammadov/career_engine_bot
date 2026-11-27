"""ATS scrapers: Greenhouse, Lever, SmartRecruiters, Ashby, Workday, Teamtailor, Traffit, eRecruiter, Recruitee."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any, Callable, Coroutine, Dict, List, Optional, Tuple
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from .base import (
    BS_HTML_PARSER,
    BS_XML_PARSER,
    AsyncHttpClient,
    JobPosting,
    html_to_clean_text,
    normalize_published_at,
)

logger = logging.getLogger(__name__)


def detect_ats_from_url(url: str) -> Tuple[Optional[str], Optional[str]]:
    """Infer (ats_type, ats_slug) from a career or job application URL."""
    if not url:
        return None, None
    parsed = urlparse(url.strip())
    host = parsed.netloc.lower()
    path_parts = [p for p in parsed.path.split("/") if p]

    if "greenhouse.io" in host and path_parts:
        slug = path_parts[0]
        if slug not in ("embed", "job_app"):
            return "greenhouse", slug

    if "lever.co" in host and path_parts:
        return "lever", path_parts[0]

    if "smartrecruiters.com" in host and path_parts:
        return "smartrecruiters", path_parts[0]

    if "ashbyhq.com" in host and path_parts:
        return "ashby", path_parts[0]

    if "myworkdayjobs.com" in host:
        # e.g., https://company.wd5.myworkdayjobs.com/en-US/ExternalCareerSite
        host_parts = host.split(".")
        if len(host_parts) >= 3:
            tenant = host_parts[0]
            wd_cluster = host_parts[1]
            site = ""
            for part in path_parts:
                if re.fullmatch(r"[a-z]{2}(-[A-Z]{2})?", part):
                    continue
                site = part
                break
            if tenant and wd_cluster and site:
                return "workday", f"{tenant}|{wd_cluster}|{site}"

    if "teamtailor.com" in host:
        slug = host.split(".")[0]
        if slug and slug not in ("www", "career", "jobs"):
            return "teamtailor", slug

    if "traffit.com" in host:
        slug = host.split(".")[0]
        if slug and slug not in ("www", "app"):
            return "traffit", slug

    if "erecruiter.pl" in host:
        slug = host.split(".")[0]
        if slug and slug not in ("www", "system", "sk"):
            return "erecruiter", slug
        return "erecruiter", url

    if "recruitee.com" in host:
        slug = host.split(".")[0]
        if slug and slug != "www":
            return "recruitee", slug

    return None, None


# ----------------------------------------------------------------------
# Individual ATS Implementations
# ----------------------------------------------------------------------


async def scrape_greenhouse(
    client: AsyncHttpClient,
    company_name: str,
    slug: str,
    career_url: str = "",
) -> List[JobPosting]:
    url = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"
    data = await client.get_json(url)
    if not data or not isinstance(data, dict):
        return []

    postings: List[JobPosting] = []
    for item in data.get("jobs", []):
        job_id = str(item.get("id", ""))
        title = str(item.get("title", "")).strip()
        if not title:
            continue
        loc_obj = item.get("location") or {}
        location = str(loc_obj.get("name", "")).strip()
        if not location and item.get("offices"):
            location = ", ".join(str(o.get("name", "")) for o in item["offices"] if o.get("name"))
        content_html = str(item.get("content", "") or "")
        desc = html_to_clean_text(content_html)
        apply_url = str(item.get("absolute_url", "")).strip() or career_url
        pub = normalize_published_at(item.get("first_published") or item.get("updated_at"))
        is_remote = "remote" in location.lower() or "remote" in title.lower()
        postings.append(
            JobPosting(
                external_id=job_id or apply_url,
                source_name="Greenhouse",
                company_name=company_name,
                job_title=title,
                location=location,
                apply_url=apply_url,
                description_text=desc,
                published_at=pub,
                is_remote=is_remote,
            )
        )
    return postings


async def scrape_lever(
    client: AsyncHttpClient,
    company_name: str,
    slug: str,
    career_url: str = "",
) -> List[JobPosting]:
    url = f"https://api.lever.co/v0/postings/{slug}?mode=json"
    data = await client.get_json(url)
    if not isinstance(data, list):
        return []

    postings: List[JobPosting] = []
    for item in data:
        job_id = str(item.get("id", ""))
        title = str(item.get("text", "")).strip()
        if not title:
            continue
        cats = item.get("categories") or {}
        location = str(cats.get("location", "")).strip()
        workplace = str(item.get("workplaceType", "")).lower()
        is_remote = workplace == "remote" or "remote" in location.lower()

        sections: List[str] = []
        if item.get("descriptionPlain"):
            sections.append(str(item["descriptionPlain"]).strip())
        elif item.get("description"):
            sections.append(html_to_clean_text(str(item["description"])))

        for lst in item.get("lists", []) or []:
            heading = str(lst.get("text", "")).strip()
            content = html_to_clean_text(str(lst.get("content", "")))
            if heading and content:
                sections.append(f"{heading}\n{content}")
            elif content:
                sections.append(content)

        if item.get("additionalPlain"):
            sections.append(str(item["additionalPlain"]).strip())

        apply_url = str(item.get("hostedUrl") or item.get("applyUrl") or career_url).strip()
        pub = normalize_published_at(item.get("createdAt"))
        postings.append(
            JobPosting(
                external_id=job_id or apply_url,
                source_name="Lever",
                company_name=company_name,
                job_title=title,
                location=location,
                apply_url=apply_url,
                description_text="\n\n".join(s for s in sections if s),
                published_at=pub,
                experience_level=str(cats.get("commitment", "")),
                is_remote=is_remote,
            )
        )
    return postings


async def scrape_smartrecruiters(
    client: AsyncHttpClient,
    company_name: str,
    slug: str,
    career_url: str = "",
) -> List[JobPosting]:
    list_url = f"https://api.smartrecruiters.com/v1/companies/{slug}/postings?limit=100"
    data = await client.get_json(list_url)
    if not data or not isinstance(data, dict):
        return []

    raw_items = data.get("content", []) or []
    # Pre-filter Poland/Remote items when possible before fetching details
    candidates: List[Dict[str, Any]] = []
    for item in raw_items:
        loc = item.get("location") or {}
        country = str(loc.get("country", "")).lower()
        city = str(loc.get("city", "")).lower()
        remote = bool(loc.get("remote"))
        if country in ("pl", "poland", "") or remote or "poland" in city or "warsaw" in city or "krak" in city:
            candidates.append(item)

    async def _fetch_detail(item: Dict[str, Any]) -> Optional[JobPosting]:
        pid = str(item.get("id", ""))
        title = str(item.get("name", "")).strip()
        if not pid or not title:
            return None
        loc = item.get("location") or {}
        parts = [str(loc.get("city", "")).strip(), str(loc.get("country", "")).strip().upper()]
        location = ", ".join(p for p in parts if p)
        if loc.get("remote") and "remote" not in location.lower():
            location = f"{location} (Remote)".strip()

        detail_url = f"https://api.smartrecruiters.com/v1/companies/{slug}/postings/{pid}"
        detail = await client.get_json(detail_url)
        desc_parts: List[str] = []
        apply_url = f"https://jobs.smartrecruiters.com/{slug}/{pid}"
        exp_level = ""
        if isinstance(detail, dict):
            apply_url = str(detail.get("applyUrl") or detail.get("postingUrl") or apply_url)
            exp_obj = detail.get("experienceLevel") or {}
            exp_level = str(exp_obj.get("label", ""))
            job_ad = (detail.get("jobAd") or {}).get("sections") or {}
            for sec_key in ("companyDescription", "jobDescription", "qualifications", "additionalInformation"):
                sec = job_ad.get(sec_key) or {}
                sec_title = str(sec.get("title", "")).strip()
                sec_text = html_to_clean_text(str(sec.get("text", "")))
                if sec_text:
                    desc_parts.append(f"{sec_title}\n{sec_text}" if sec_title else sec_text)

        return JobPosting(
            external_id=pid,
            source_name="SmartRecruiters",
            company_name=company_name,
            job_title=title,
            location=location,
            apply_url=apply_url,
            description_text="\n\n".join(desc_parts) or title,
            published_at=normalize_published_at(item.get("releasedDate")),
            experience_level=exp_level,
            is_remote=bool(loc.get("remote")),
        )

    results = await asyncio.gather(*[_fetch_detail(it) for it in candidates[:50]], return_exceptions=True)
    return [r for r in results if isinstance(r, JobPosting)]


async def scrape_ashby(
    client: AsyncHttpClient,
    company_name: str,
    slug: str,
    career_url: str = "",
) -> List[JobPosting]:
    url = f"https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true"
    data = await client.get_json(url)
    if not data or not isinstance(data, dict):
        return []

    postings: List[JobPosting] = []
    for item in data.get("jobs", []) or []:
        title = str(item.get("title", "")).strip()
        if not title:
            continue
        job_id = str(item.get("id", ""))
        location = str(item.get("location", "")).strip()
        is_remote = bool(item.get("isRemote")) or "remote" in location.lower()
        desc = str(item.get("descriptionPlain") or "").strip()
        if not desc and item.get("descriptionHtml"):
            desc = html_to_clean_text(str(item["descriptionHtml"]))
        apply_url = str(item.get("jobUrl") or item.get("applyUrl") or career_url).strip()
        salary = ""
        comp = item.get("compensation") or {}
        if comp.get("compensationTierSummary"):
            salary = str(comp["compensationTierSummary"])
        postings.append(
            JobPosting(
                external_id=job_id or apply_url,
                source_name="Ashby",
                company_name=company_name,
                job_title=title,
                location=location,
                apply_url=apply_url,
                description_text=desc,
                published_at=normalize_published_at(item.get("publishedAt")),
                salary=salary,
                is_remote=is_remote,
            )
        )
    return postings


async def scrape_workday(
    client: AsyncHttpClient,
    company_name: str,
    slug: str,
    career_url: str = "",
) -> List[JobPosting]:
    """Scrape Workday CXS endpoint. Slug format: 'tenant|wd5|site' or full myworkdayjobs URL."""
    tenant, wd_cluster, site = "", "", ""
    if "|" in slug:
        parts = slug.split("|", 2)
        if len(parts) == 3:
            tenant, wd_cluster, site = parts
    elif "myworkdayjobs.com" in (slug or career_url):
        _, parsed_slug = detect_ats_from_url(slug if "http" in slug else career_url)
        if parsed_slug and "|" in parsed_slug:
            tenant, wd_cluster, site = parsed_slug.split("|", 2)

    if not (tenant and wd_cluster and site):
        return []

    base_host = f"https://{tenant}.{wd_cluster}.myworkdayjobs.com"
    api_url = f"{base_host}/wday/cxs/{tenant}/{site}/jobs"
    payload = {"appliedFacets": {}, "limit": 20, "offset": 0, "searchText": "Poland"}
    data = await client.post_json(
        api_url,
        json_body=payload,
        headers={"Origin": base_host, "Referer": f"{base_host}/{site}"},
    )
    if not data or not isinstance(data, dict):
        return []

    raw_jobs = data.get("jobPostings", []) or []

    async def _fetch_wd_detail(item: Dict[str, Any]) -> Optional[JobPosting]:
        title = str(item.get("title", "")).strip()
        ext_path = str(item.get("externalPath", "")).strip()
        if not title or not ext_path:
            return None
        location = str(item.get("locationsText", "")).strip()
        detail_url = f"{base_host}/wday/cxs/{tenant}/{site}{ext_path}"
        detail = await client.get_json(detail_url, headers={"Referer": f"{base_host}/{site}"})
        desc = title
        apply_url = f"{base_host}/{site}{ext_path}"
        pub = normalize_published_at(item.get("postedOn"))
        if isinstance(detail, dict):
            info = detail.get("jobPostingInfo") or {}
            desc = html_to_clean_text(str(info.get("jobDescription", ""))) or title
            apply_url = str(info.get("externalUrl") or apply_url)
            pub = normalize_published_at(info.get("startDate") or item.get("postedOn"))
            if info.get("location"):
                location = str(info["location"])

        return JobPosting(
            external_id=ext_path,
            source_name="Workday",
            company_name=company_name,
            job_title=title,
            location=location,
            apply_url=apply_url,
            description_text=desc,
            published_at=pub,
            is_remote="remote" in location.lower() or "remote" in title.lower(),
        )

    results = await asyncio.gather(*[_fetch_wd_detail(j) for j in raw_jobs[:20]], return_exceptions=True)
    return [r for r in results if isinstance(r, JobPosting)]


async def scrape_recruitee(
    client: AsyncHttpClient,
    company_name: str,
    slug: str,
    career_url: str = "",
) -> List[JobPosting]:
    url = f"https://{slug}.recruitee.com/api/offers/"
    data = await client.get_json(url)
    if not data or not isinstance(data, dict):
        return []

    postings: List[JobPosting] = []
    for item in data.get("offers", []) or []:
        title = str(item.get("title", "")).strip()
        if not title:
            continue
        offer_id = str(item.get("id", ""))
        location = str(item.get("location", "")).strip()
        country = str(item.get("country", "")).strip()
        if country and country.lower() not in location.lower():
            location = f"{location}, {country}".strip(", ")
        desc = html_to_clean_text(
            f"{item.get('description', '')}\n{item.get('requirements', '')}"
        )
        apply_url = str(item.get("careers_url") or item.get("careers_apply_url") or career_url).strip()
        postings.append(
            JobPosting(
                external_id=offer_id or apply_url,
                source_name="Recruitee",
                company_name=company_name,
                job_title=title,
                location=location,
                apply_url=apply_url,
                description_text=desc,
                published_at=normalize_published_at(item.get("published_at") or item.get("created_at")),
                experience_level=str(item.get("experience_code", "")),
                is_remote=bool(item.get("remote")) or "remote" in location.lower(),
            )
        )
    return postings


async def scrape_teamtailor(
    client: AsyncHttpClient,
    company_name: str,
    slug: str,
    career_url: str = "",
) -> List[JobPosting]:
    base_url = career_url.rstrip("/") if career_url and "teamtailor" in career_url else f"https://{slug}.teamtailor.com"
    # Teamtailor boards expose RSS (/jobs.rss) or HTML job links with JSON-LD per job
    rss_text = await client.get_text(f"{base_url}/jobs.rss")
    job_urls: List[str] = []
    if rss_text and "<item>" in rss_text:
        soup = BeautifulSoup(rss_text, BS_XML_PARSER)
        for item in soup.find_all("item"):
            link = item.find("link")
            if link and link.text:
                job_urls.append(link.text.strip())
    else:
        html_text = await client.get_text(f"{base_url}/jobs")
        if html_text:
            soup = BeautifulSoup(html_text, BS_HTML_PARSER)
            for a in soup.select("a[href*='/jobs/']"):
                href = str(a.get("href", "")).strip()
                if re.search(r"/jobs/\d+", href):
                    full = urljoin(base_url, href)
                    if full not in job_urls:
                        job_urls.append(full)

    if not job_urls:
        return []

    async def _fetch_tt_job(jurl: str) -> Optional[JobPosting]:
        html_page = await client.get_text(jurl)
        if not html_page:
            return None
        return _extract_jsonld_job_from_html(html_page, jurl, "Teamtailor", company_name)

    results = await asyncio.gather(*[_fetch_tt_job(u) for u in job_urls[:25]], return_exceptions=True)
    return [r for r in results if isinstance(r, JobPosting)]


async def scrape_traffit(
    client: AsyncHttpClient,
    company_name: str,
    slug: str,
    career_url: str = "",
) -> List[JobPosting]:
    base = career_url.rstrip("/") if career_url and "traffit" in career_url else f"https://{slug}.traffit.com"
    # Traffit public career API endpoint
    api_url = f"{base}/public/job_posts/published"
    data = await client.get_json(api_url)
    postings: List[JobPosting] = []

    items = data if isinstance(data, list) else (data.get("data", []) if isinstance(data, dict) else [])
    if items:
        for item in items:
            opts = item.get("options") or {}
            title = str(item.get("advert_name") or item.get("name") or opts.get("job_title") or "").strip()
            if not title:
                continue
            jid = str(item.get("id", ""))
            loc_raw = item.get("location") or opts.get("job_location") or ""
            if isinstance(loc_raw, dict):
                location = str(loc_raw.get("locality") or loc_raw.get("city") or "")
            elif isinstance(loc_raw, list):
                location = ", ".join(str(x) for x in loc_raw)
            else:
                location = str(loc_raw)

            desc_parts: List[str] = []
            for key in ("advert_content", "description", "requirements", "responsibilities", "benefits"):
                val = item.get(key) or opts.get(key)
                if val:
                    desc_parts.append(html_to_clean_text(str(val)))
            apply_url = str(item.get("url") or f"{base}/public/an/{jid}")
            postings.append(
                JobPosting(
                    external_id=jid or apply_url,
                    source_name="Traffit",
                    company_name=company_name,
                    job_title=title,
                    location=location or "Poland",
                    apply_url=apply_url,
                    description_text="\n\n".join(p for p in desc_parts if p) or title,
                    published_at=normalize_published_at(item.get("published_at") or item.get("valid_from")),
                    is_remote="remote" in (location + title).lower() or "zdal" in (location + title).lower(),
                    trust_source_poland=True,
                )
            )
        return postings

    # HTML fallback for custom Traffit portals
    html_text = await client.get_text(base)
    if not html_text:
        return []
    soup = BeautifulSoup(html_text, BS_HTML_PARSER)
    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        job = _parse_jsonld_text(script.string or "", base, "Traffit", company_name)
        if job:
            job.trust_source_poland = True
            postings.append(job)
    return postings


async def scrape_erecruiter(
    client: AsyncHttpClient,
    company_name: str,
    slug: str,
    career_url: str = "",
) -> List[JobPosting]:
    target_url = career_url if career_url else (
        slug if slug.startswith("http") else f"https://{slug}.erecruiter.pl"
    )
    html_text = await client.get_text(target_url)
    if not html_text:
        return []

    soup = BeautifulSoup(html_text, BS_HTML_PARSER)
    job_links: List[str] = []
    for a in soup.select("a[href]"):
        href = str(a.get("href", "")).strip()
        if "erecruiter.pl/Offer.aspx" in href or "oid=" in href.lower() or "/offer/" in href.lower():
            full = urljoin(target_url, href)
            if full not in job_links:
                job_links.append(full)

    postings: List[JobPosting] = []
    # Also inspect inline JSON-LD if present on listing page
    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        parsed = _parse_jsonld_text(script.string or "", target_url, "eRecruiter", company_name)
        if parsed:
            parsed.trust_source_poland = True
            postings.append(parsed)

    async def _fetch_offer(offer_url: str) -> Optional[JobPosting]:
        page = await client.get_text(offer_url)
        if not page:
            return None
        jp = _extract_jsonld_job_from_html(page, offer_url, "eRecruiter", company_name)
        if jp:
            jp.trust_source_poland = True
            return jp
        offer_soup = BeautifulSoup(page, BS_HTML_PARSER)
        h1 = offer_soup.find("h1")
        title = h1.get_text(" ", strip=True) if h1 else ""
        if not title:
            return None
        main = offer_soup.find(id=re.compile(r"offer|content|description", re.I)) or offer_soup.body
        desc = html_to_clean_text(str(main)) if main else title
        return JobPosting(
            external_id=offer_url,
            source_name="eRecruiter",
            company_name=company_name,
            job_title=title,
            location="Poland",
            apply_url=offer_url,
            description_text=desc,
            trust_source_poland=True,
        )

    if job_links:
        results = await asyncio.gather(*[_fetch_offer(u) for u in job_links[:25]], return_exceptions=True)
        for r in results:
            if isinstance(r, JobPosting):
                postings.append(r)
    return postings


# ----------------------------------------------------------------------
# JSON-LD Helpers
# ----------------------------------------------------------------------


def _parse_jsonld_text(
    raw_json: str,
    page_url: str,
    source_name: str,
    default_company: str,
) -> Optional[JobPosting]:
    if not raw_json or not raw_json.strip():
        return None
    try:
        data = json.loads(raw_json)
    except json.JSONDecodeError:
        return None

    items = data if isinstance(data, list) else [data]
    expanded: List[Dict[str, Any]] = []
    for item in items:
        if isinstance(item, dict):
            if "@graph" in item and isinstance(item["@graph"], list):
                expanded.extend(g for g in item["@graph"] if isinstance(g, dict))
            else:
                expanded.append(item)

    for obj in expanded:
        otype = obj.get("@type", "")
        types = [t.lower() for t in otype] if isinstance(otype, list) else [str(otype).lower()]
        if "jobposting" not in types:
            continue
        title = str(obj.get("title", "")).strip()
        if not title:
            continue
        org = obj.get("hiringOrganization") or {}
        comp_name = (
            str(org.get("name", "")).strip() if isinstance(org, dict) else default_company
        ) or default_company

        location_parts: List[str] = []
        job_loc = obj.get("jobLocation")
        locs = job_loc if isinstance(job_loc, list) else ([job_loc] if job_loc else [])
        for loc in locs:
            if isinstance(loc, dict):
                addr = loc.get("address") or {}
                if isinstance(addr, dict):
                    for key in ("addressLocality", "addressRegion", "addressCountry"):
                        val = addr.get(key)
                        if isinstance(val, dict):
                            val = val.get("name")
                        if val:
                            location_parts.append(str(val))
        is_remote = str(obj.get("jobLocationType", "")).upper() == "TELECOMMUTE"
        location = ", ".join(dict.fromkeys(location_parts))
        if is_remote and "remote" not in location.lower():
            location = f"{location} (Remote)".strip()

        desc = html_to_clean_text(str(obj.get("description", "")))
        apply_url = str(obj.get("url") or page_url).strip()
        pub = normalize_published_at(obj.get("datePosted"))
        return JobPosting(
            external_id=str(obj.get("identifier", {}).get("value", "") if isinstance(obj.get("identifier"), dict) else apply_url) or apply_url,
            source_name=source_name,
            company_name=comp_name,
            job_title=title,
            location=location,
            apply_url=apply_url,
            description_text=desc or title,
            published_at=pub,
            is_remote=is_remote,
        )
    return None


def _extract_jsonld_job_from_html(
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


ATS_SCRAPERS: Dict[
    str,
    Callable[[AsyncHttpClient, str, str, str], Coroutine[Any, Any, List[JobPosting]]],
] = {
    "greenhouse": scrape_greenhouse,
    "lever": scrape_lever,
    "smartrecruiters": scrape_smartrecruiters,
    "ashby": scrape_ashby,
    "workday": scrape_workday,
    "teamtailor": scrape_teamtailor,
    "traffit": scrape_traffit,
    "erecruiter": scrape_erecruiter,
    "recruitee": scrape_recruitee,
}


async def scrape_company_ats(
    client: AsyncHttpClient,
    company_row: Dict[str, Any],
) -> List[JobPosting]:
    """Dispatch scraping for a company record based on its ATS type."""
    ats_type = str(company_row.get("ats_type", "generic")).lower()
    slug = str(company_row.get("ats_slug", "")).strip()
    name = str(company_row.get("name", "")).strip()
    career_url = str(company_row.get("career_url", "")).strip()
    company_id = company_row.get("id")

    scraper = ATS_SCRAPERS.get(ats_type)
    if scraper is None or (not slug and not career_url):
        return []

    jobs = await scraper(client, name, slug, career_url)
    for job in jobs:
        job.company_id = company_id
    return jobs
