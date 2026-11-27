"""Core scraping primitives: JobPosting model, clean HTML-to-text, ProxyRotator, curl_cffi AsyncHttpClient."""

from __future__ import annotations

import asyncio
import html as html_lib
import logging
import random
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from bs4 import BeautifulSoup, NavigableString, Tag
from curl_cffi.requests import AsyncSession

try:
    import lxml  # noqa: F401

    BS_HTML_PARSER = "lxml"
    BS_XML_PARSER = "xml"
except ImportError:
    BS_HTML_PARSER = "html.parser"
    BS_XML_PARSER = "html.parser"

logger = logging.getLogger(__name__)


@dataclass
class JobPosting:
    """Normalized representation of a scraped job posting."""

    external_id: str
    source_name: str
    company_name: str
    job_title: str
    location: str
    apply_url: str
    description_text: str
    published_at: str = ""
    experience_level: str = ""
    salary: str = ""
    is_remote: bool = False
    company_id: Optional[int] = None
    trust_source_poland: bool = False


@dataclass
class DiscoveredCompany:
    """Company metadata discovered dynamically while scraping job boards."""

    name: str
    domain: str = ""
    ats_type: str = "generic"
    ats_slug: str = ""
    career_url: str = ""
    priority: int = 100


def html_to_clean_text(raw_html: str) -> str:
    """Convert HTML job descriptions into clean, readable plain text preserving bullets & line breaks."""
    if not raw_html:
        return ""
    unescaped = html_lib.unescape(raw_html)
    # Fast path if already plain text without HTML tags
    if "<" not in unescaped or ">" not in unescaped:
        lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in unescaped.splitlines()]
        return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()

    soup = BeautifulSoup(unescaped, BS_HTML_PARSER)
    for tag in soup(["script", "style", "noscript", "svg", "iframe"]):
        tag.decompose()

    output_lines: List[str] = []

    def _walk(node: Any, in_list: bool = False) -> None:
        if isinstance(node, NavigableString):
            text = re.sub(r"\s+", " ", str(node))
            if text.strip():
                if output_lines and not output_lines[-1].endswith("\n") and not output_lines[-1].endswith("• "):
                    output_lines[-1] += (" " if output_lines[-1] and not output_lines[-1].endswith(" ") else "") + text.strip()
                else:
                    output_lines.append(text.strip())
            return

        if not isinstance(node, Tag):
            return

        name = node.name.lower()
        if name == "br":
            output_lines.append("")
            return

        if name in ("h1", "h2", "h3", "h4", "h5", "h6"):
            text = re.sub(r"\s+", " ", node.get_text(" ", strip=True))
            if text:
                output_lines.append("")
                output_lines.append(text)
                output_lines.append("")
            return

        if name == "li":
            text = re.sub(r"\s+", " ", node.get_text(" ", strip=True))
            if text:
                output_lines.append(f"• {text}")
            return

        if name in ("p", "div", "section", "article", "tr"):
            before = len(output_lines)
            for child in node.children:
                _walk(child, in_list=in_list)
            if len(output_lines) > before and output_lines[-1] != "":
                output_lines.append("")
            return

        if name in ("ul", "ol"):
            output_lines.append("")
            for child in node.children:
                _walk(child, in_list=True)
            output_lines.append("")
            return

        for child in node.children:
            _walk(child, in_list=in_list)

    body = soup.body or soup
    _walk(body)

    cleaned = "\n".join(line.rstrip() for line in output_lines)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def normalize_published_at(value: Any) -> str:
    """Normalize timestamps (epoch seconds/ms, ISO strings, relative dates) to UTC ISO-8601."""
    if value is None or value == "":
        return ""

    if isinstance(value, (int, float)):
        ts = float(value)
        if ts > 1e12:
            ts /= 1000.0
        try:
            return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
        except (OverflowError, OSError, ValueError):
            return ""

    text = str(value).strip()
    if not text:
        return ""

    if text.isdigit():
        return normalize_published_at(int(text))

    # Relative time expressions ("2 hours ago", "just now", "dzisiaj", "3 days ago")
    lower = text.lower()
    now = datetime.now(timezone.utc)
    if any(tok in lower for tok in ("just now", "today", "dzisiaj", "przed chwilą", "teraz")):
        return now.isoformat()
    if "yesterday" in lower or "wczoraj" in lower:
        return (now - timedelta(days=1)).isoformat()

    rel_match = re.search(r"(\d+)\s+(minute|min|hour|hr|day|week|month|godzin|dni|dzień|minut)", lower)
    if rel_match:
        qty = int(rel_match.group(1))
        unit = rel_match.group(2)
        if unit.startswith(("min",)):
            return (now - timedelta(minutes=qty)).isoformat()
        if unit.startswith(("hour", "hr", "godzin")):
            return (now - timedelta(hours=qty)).isoformat()
        if unit.startswith(("day", "dn", "dzie")):
            return (now - timedelta(days=qty)).isoformat()
        if unit.startswith("week"):
            return (now - timedelta(weeks=qty)).isoformat()
        if unit.startswith("month"):
            return (now - timedelta(days=qty * 30)).isoformat()

    # Standard ISO-8601 and common date formats
    iso_candidate = text.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(iso_candidate)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat()
    except ValueError:
        pass

    for fmt in (
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d",
        "%d.%m.%Y",
        "%d/%m/%Y",
        "%a, %d %b %Y %H:%M:%S %z",
        "%a, %d %b %Y %H:%M:%S %Z",
    ):
        try:
            dt = datetime.strptime(text, fmt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc).isoformat()
        except ValueError:
            continue
    return text


class ProxyRotator:
    """Thread/async-safe round-robin proxy rotator with temporary cooldown on failing proxies."""

    def __init__(self, proxies: Optional[List[str]] = None) -> None:
        self._proxies = [p.strip() for p in (proxies or []) if p.strip()]
        self._idx = 0
        self._cooldowns: Dict[str, float] = {}
        self._lock = asyncio.Lock()

    @property
    def has_proxies(self) -> bool:
        return bool(self._proxies)

    async def next_proxy(self) -> Optional[str]:
        if not self._proxies:
            return None
        async with self._lock:
            now = time.monotonic()
            for _ in range(len(self._proxies)):
                candidate = self._proxies[self._idx % len(self._proxies)]
                self._idx += 1
                if self._cooldowns.get(candidate, 0.0) <= now:
                    return candidate
            # All proxies are in cooldown; return least-recently penalized
            return min(self._proxies, key=lambda p: self._cooldowns.get(p, 0.0))

    async def report_failure(self, proxy: Optional[str], cooldown_seconds: float = 90.0) -> None:
        if not proxy:
            return
        async with self._lock:
            self._cooldowns[proxy] = time.monotonic() + cooldown_seconds

    async def report_success(self, proxy: Optional[str]) -> None:
        if not proxy:
            return
        async with self._lock:
            self._cooldowns.pop(proxy, None)


class AsyncHttpClient:
    """TLS-impersonated async HTTP client built on curl_cffi with semaphore concurrency & backoff."""

    def __init__(
        self,
        concurrency: int = 60,
        timeout_seconds: int = 20,
        max_retries: int = 3,
        impersonate: str = "chrome124",
        proxies: Optional[List[str]] = None,
    ) -> None:
        self.semaphore = asyncio.Semaphore(concurrency)
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self.impersonate = impersonate
        self.proxy_rotator = ProxyRotator(proxies)
        self._session: Optional[AsyncSession] = None
        self._domain_last_req: Dict[str, float] = {}

    async def start(self) -> None:
        if self._session is None:
            self._session = AsyncSession(
                impersonate=self.impersonate,
                timeout=self.timeout_seconds,
                max_clients=200,
                allow_redirects=True,
                verify=True,
            )

    async def close(self) -> None:
        if self._session is not None:
            await self._session.close()
            self._session = None

    async def __aenter__(self) -> "AsyncHttpClient":
        await self.start()
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        await self.close()

    @property
    def session(self) -> AsyncSession:
        if self._session is None:
            raise RuntimeError("AsyncHttpClient not started. Call await client.start() first.")
        return self._session

    async def _gentle_domain_spacing(self, url: str) -> None:
        host = urlparse(url).netloc.lower()
        now = time.monotonic()
        last = self._domain_last_req.get(host, 0.0)
        elapsed = now - last
        if elapsed < 0.08:
            await asyncio.sleep(random.uniform(0.05, 0.15))
        self._domain_last_req[host] = time.monotonic()

    async def request(
        self,
        method: str,
        url: str,
        *,
        headers: Optional[Dict[str, str]] = None,
        params: Optional[Dict[str, Any]] = None,
        json_body: Any = None,
        data: Any = None,
        timeout: Optional[int] = None,
        retries: Optional[int] = None,
    ) -> Optional[Any]:
        """Execute an HTTP request with concurrency limiting, proxy rotation, and exponential backoff."""
        if self._session is None:
            await self.start()

        attempts = (retries if retries is not None else self.max_retries) + 1
        req_timeout = timeout or self.timeout_seconds
        default_headers = {
            "Accept-Language": "en-US,en;q=0.9,pl;q=0.8",
            "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
        }
        if headers:
            default_headers.update(headers)

        for attempt in range(attempts):
            proxy = await self.proxy_rotator.next_proxy()
            proxies_arg = {"http": proxy, "https": proxy} if proxy else None
            try:
                async with self.semaphore:
                    await self._gentle_domain_spacing(url)
                    response = await self.session.request(
                        method=method.upper(),
                        url=url,
                        headers=default_headers,
                        params=params,
                        json=json_body,
                        data=data,
                        proxies=proxies_arg,
                        timeout=req_timeout,
                    )

                status = response.status_code
                if status in (200, 201, 202):
                    await self.proxy_rotator.report_success(proxy)
                    return response

                if status in (404, 410):
                    return response

                if status in (403, 429, 500, 502, 503, 504):
                    await self.proxy_rotator.report_failure(proxy)
                    if attempt + 1 >= attempts:
                        return response
                    retry_after = response.headers.get("Retry-After")
                    if retry_after and retry_after.isdigit():
                        delay = min(float(retry_after), 30.0)
                    else:
                        delay = min((2 ** attempt) * 0.9 + random.uniform(0.2, 1.2), 20.0)
                    await asyncio.sleep(delay)
                    continue

                return response
            except Exception as exc:
                await self.proxy_rotator.report_failure(proxy)
                if attempt + 1 >= attempts:
                    logger.debug("HTTP %s %s failed after %d attempts: %s", method, url, attempts, exc)
                    return None
                delay = min((2 ** attempt) * 0.8 + random.uniform(0.2, 1.0), 15.0)
                await asyncio.sleep(delay)
        return None

    async def get_json(
        self,
        url: str,
        *,
        headers: Optional[Dict[str, str]] = None,
        params: Optional[Dict[str, Any]] = None,
        timeout: Optional[int] = None,
    ) -> Optional[Any]:
        req_headers = {"Accept": "application/json"}
        if headers:
            req_headers.update(headers)
        resp = await self.request("GET", url, headers=req_headers, params=params, timeout=timeout)
        if resp is None or resp.status_code != 200:
            return None
        try:
            return resp.json()
        except Exception:
            return None

    async def post_json(
        self,
        url: str,
        *,
        json_body: Any,
        headers: Optional[Dict[str, str]] = None,
        timeout: Optional[int] = None,
    ) -> Optional[Any]:
        req_headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if headers:
            req_headers.update(headers)
        resp = await self.request("POST", url, headers=req_headers, json_body=json_body, timeout=timeout)
        if resp is None or resp.status_code not in (200, 201):
            return None
        try:
            return resp.json()
        except Exception:
            return None

    async def get_text(
        self,
        url: str,
        *,
        headers: Optional[Dict[str, str]] = None,
        params: Optional[Dict[str, Any]] = None,
        timeout: Optional[int] = None,
    ) -> Optional[str]:
        resp = await self.request("GET", url, headers=headers, params=params, timeout=timeout)
        if resp is None or resp.status_code != 200:
            return None
        return resp.text
