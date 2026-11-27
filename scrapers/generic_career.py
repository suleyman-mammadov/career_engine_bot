"""Fallback generic career page scraper: embedded ATS detection, Schema.org JSON-LD, and sitemap crawler."""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from .ats_scrapers import ATS_SCRAPERS, _parse_jsonld_text, detect_ats_from_url
from .base import BS_HTML_PARSER, BS_XML_PARSER, AsyncHttpClient, JobPosting, html_to_clean_text

logger = logging.getLogger(__name__)

JOB_PATH_RE = re.compile(
    r"/(?:jobs?|careers?|oferty|praca|positions?|openings?|vacancies|rekru\w*)/",
    re.IGNORECASE,
)


async def scrape_generic_career_page(
    client: AsyncHttpClient,
    company_row: Dict[str, Any],
) -> List[JobPosting]:
    """
    Scrape a company's generic career page by:
    1. Checking for embedded/linked known ATS boards (Greenhouse, Lever, etc.)
    2. Parsing Schema.org JobPosting JSON-LD directly on the career page
    3. Checking sitemap.xml / career job links and parsing JobPosting JSON-LD or HTML
    """
    career_url = str(company_row.get("career_url", "")).strip()
    company_name = str(company_row.get("name", "")).strip()
    company_id = company_row.get("id")
    if not career_url:
        return []

    # Step 0: Check if career_url itself is a known ATS URL
    ats_type, ats_slug = detect_ats_from_url(career_url)
    if ats_type and ats_slug and ats_type in ATS_SCRAPERS:
        jobs = await ATS_SCRAPERS[ats_type](client, company_name, ats_slug, career_url)
        for j in jobs:
            j.company_id = company_id
        return jobs

    html_text = await client.get_text(career_url)
    postings: List[JobPosting] = []
    job_detail_urls: List[str] = []

    if html_text:
        soup = BeautifulSoup(html_text, BS_HTML_PARSER)

        # Step 1: Detect embedded or linked ATS boards inside iframes / anchors
        for tag in soup.select("a[href], iframe[src], script[src]"):
            ref = str(tag.get("href") or tag.get("src") or "").strip()
            if not ref:
                continue
            full_ref = urljoin(career_url, ref)
            emb_type, emb_slug = detect_ats_from_url(full_ref)
            if emb_type and emb_slug and emb_type in ATS_SCRAPERS:
                jobs = await ATS_SCRAPERS[emb_type](client, company_name, emb_slug, full_ref)
                if jobs:
                    for j in jobs:
                        j.company_id = company_id
                    return jobs

        # Step 2: Extract JSON-LD JobPosting objects directly on the career page
        for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
            job = _parse_jsonld_text(script.string or "", career_url, "Career Page", company_name)
            if job:
                job.company_id = company_id
                postings.append(job)

        # Collect likely individual job links from the career page
        base_host = urlparse(career_url).netloc.lower()
        for a in soup.select("a[href]"):
            href = str(a.get("href", "")).strip()
            if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
                continue
            full = urljoin(career_url, href)
            parsed_full = urlparse(full)
            if parsed_full.netloc.lower() != base_host:
                continue
            if JOB_PATH_RE.search(parsed_full.path) and len(parsed_full.path.strip("/").split("/")) >= 2:
                if full not in job_detail_urls and full.rstrip("/") != career_url.rstrip("/"):
                    job_detail_urls.append(full)

    # Step 3: Sitemap fallback if few/no job links found
    if not postings and len(job_detail_urls) < 5:
        sitemap_urls = await _discover_job_urls_from_sitemap(client, career_url)
        for u in sitemap_urls:
            if u not in job_detail_urls:
                job_detail_urls.append(u)

    if job_detail_urls:
        async def _fetch_job_page(jurl: str) -> Optional[JobPosting]:
            page_html = await client.get_text(jurl)
            if not page_html:
                return None
            psoup = BeautifulSoup(page_html, BS_HTML_PARSER)
            for script in psoup.find_all("script", attrs={"type": "application/ld+json"}):
                job = _parse_jsonld_text(script.string or "", jurl, "Career Page", company_name)
                if job:
                    job.company_id = company_id
                    return job
            # Clean semantic fallback if page clearly has a job heading + description
            h1 = psoup.find("h1")
            title = h1.get_text(" ", strip=True) if h1 else ""
            if not title or len(title) > 140:
                return None
            main = psoup.find("main") or psoup.find("article") or psoup.body
            desc = html_to_clean_text(str(main)) if main else ""
            if len(desc) < 120:
                return None
            return JobPosting(
                external_id=jurl,
                source_name="Career Page",
                company_name=company_name,
                job_title=title,
                location="",
                apply_url=jurl,
                description_text=desc,
                company_id=company_id,
                is_remote="remote" in (title + " " + desc[:500]).lower(),
            )

        results = await asyncio.gather(*[_fetch_job_page(u) for u in job_detail_urls[:25]], return_exceptions=True)
        for r in results:
            if isinstance(r, JobPosting):
                postings.append(r)

    return postings


async def _discover_job_urls_from_sitemap(client: AsyncHttpClient, career_url: str) -> List[str]:
    """Inspect domain sitemap.xml for career/job URLs."""
    parsed = urlparse(career_url)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    found: List[str] = []

    for sm_path in ("/sitemap.xml", "/sitemap_index.xml", "/careers/sitemap.xml"):
        xml_text = await client.get_text(origin + sm_path)
        if not xml_text or "<urlset" not in xml_text and "<sitemapindex" not in xml_text:
            continue
        soup = BeautifulSoup(xml_text, BS_XML_PARSER)
        for loc in soup.find_all("loc"):
            u = loc.get_text(strip=True)
            if JOB_PATH_RE.search(u):
                if u.endswith(".xml"):
                    sub_xml = await client.get_text(u)
                    if sub_xml:
                        sub_soup = BeautifulSoup(sub_xml, BS_XML_PARSER)
                        for sub_loc in sub_soup.find_all("loc"):
                            su = sub_loc.get_text(strip=True)
                            if JOB_PATH_RE.search(su):
                                found.append(su)
                else:
                    found.append(u)
            if len(found) >= 30:
                break
        if found:
            break
    return found[:30]
