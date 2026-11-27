"""Scrapers package for Poland Job Hunter."""

from .ats_scrapers import ATS_SCRAPERS, detect_ats_from_url, scrape_company_ats
from .base import (
    AsyncHttpClient,
    DiscoveredCompany,
    JobPosting,
    ProxyRotator,
    html_to_clean_text,
    normalize_published_at,
)
from .generic_career import scrape_generic_career_page
from .job_boards import JOB_BOARD_SCRAPERS, scrape_all_job_boards

__all__ = [
    "ATS_SCRAPERS",
    "AsyncHttpClient",
    "DiscoveredCompany",
    "JOB_BOARD_SCRAPERS",
    "JobPosting",
    "ProxyRotator",
    "detect_ats_from_url",
    "html_to_clean_text",
    "normalize_published_at",
    "scrape_all_job_boards",
    "scrape_company_ats",
    "scrape_generic_career_page",
]
