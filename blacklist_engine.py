"""Language detector, Polish-requirement regex filter, location & custom ban engine."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

try:
    from langdetect import DetectorFactory, LangDetectException, detect

    DetectorFactory.seed = 42
    _HAS_LANGDETECT = True
except ImportError:
    _HAS_LANGDETECT = False

logger = logging.getLogger(__name__)

POLISH_CHARS_RE = re.compile(r"[ąćęłńóśźżĄĆĘŁŃÓŚŹŻ]")

POLISH_STOPWORDS = {
    "oraz", "jest", "jako", "praca", "pracy", "pracę", "wymagania", "oferujemy",
    "doświadczenie", "znajomość", "stanowisko", "umiejętności", "wynagrodzenie",
    "zespół", "zespole", "projektów", "rozwiązania", "naszym", "twoje", "będziesz",
    "aplikuj", "więcej", "dla", "przy", "lub", "który", "która", "możliwość",
}

ENGLISH_STOPWORDS = {
    "the", "and", "with", "for", "you", "will", "our", "your", "team", "work",
    "experience", "requirements", "responsibilities", "skills", "engineering",
    "software", "develop", "build", "using", "about", "role", "position", "benefits",
}

# Patterns that explicitly require Polish language proficiency (even inside English postings)
POLISH_REQUIRED_PATTERNS: List[re.Pattern[str]] = [
    re.compile(
        r"\bpolish\s+(?:language\s+)?(?:is\s+)?(?:required|mandatory|must|essential|necessary|needed)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:fluent|native|proficient|advanced|business|working|communicative|very\s+good)\s+(?:knowledge\s+of\s+|command\s+of\s+|in\s+)?polish\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bpolish\s*(?:\(|:|at\s+level\s+|level\s*)?\s*(?:b2|c1|c2|native|fluent|ojczysty)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bmust\s+(?:speak|know|write|read)\s+polish\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:speak|speaking|written\s+and\s+spoken)\s+polish\s+(?:is\s+)?(?:required|mandatory|a\s+must)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:only\s+)?polish\s+speakers?\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:język|j\.?)\s*polski\s*(?:-\s*)?(?:wymagany|konieczny|obowiązkowy|biegły|c1|c2|b2)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:wymagana|biegła|bardzo\s+dobra|komunikatywna)\s+znajomość\s+(?:języka|j\.)\s*polskiego\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\blanguages?\s*:\s*[^.\n]*\bpolish\b(?![^.\n]*(?:nice\s+to\s+have|plus|optional|bonus|asset))",
        re.IGNORECASE,
    ),
]

# Phrases indicating Polish is strictly optional/bonus (prevent false positives)
POLISH_OPTIONAL_PATTERNS: List[re.Pattern[str]] = [
    re.compile(r"\bpolish\s+(?:is\s+)?(?:a\s+)?(?:plus|bonus|asset|advantage|nice\s+to\s+have|optional|not\s+required)\b", re.IGNORECASE),
    re.compile(r"\bno\s+polish\s+(?:is\s+)?required\b", re.IGNORECASE),
    re.compile(r"\bpolish\s+not\s+required\b", re.IGNORECASE),
]

# Strongly non-Poland locations to reject unless Poland / Remote EMEA / EU is explicitly stated
NON_POLAND_EXCLUSIVE_TOKENS = [
    "us only", "usa only", "united states only", "canada only", "uk only",
    "united kingdom only", "india only", "latam", "apac", "san francisco",
    "new york", "austin, tx", "seattle, wa", "bangalore", "hyderabad",
    "berlin only", "munich only", "london only", "australia", "singapore",
]

POLAND_CORE_TOKENS = [
    "poland", "polska", "warsaw", "warszawa", "krakow", "kraków",
    "wroclaw", "wrocław", "gdansk", "gdańsk", "poznan", "poznań",
    "katowice", "lodz", "łódź", "szczecin", "lublin", "bydgoszcz",
    "bialystok", "białystok", "rzeszow", "rzeszów", "gdynia", "sopot",
    "trojmiasto", "trójmiasto", "tricity", "gliwice", "torun", "toruń",
    "olsztyn", "kielce", "opole", "zielona gora", "zielona góra",
    "bielsko-biala", "bielsko-biała", "silesia", "śląsk",
    "remote emea", "remote eu", "remote europe", "remote poland",
    "emea remote", "eu remote", "europe remote", "anywhere in eu",
]


@dataclass
class FilterDecision:
    """Result of evaluating a job against language, Polish requirement, location, and blacklist rules."""

    allowed: bool
    reason: str
    language: str
    polish_required: bool
    location_relevant: bool


def detect_language(text: str) -> str:
    """Detect primary language ('en', 'pl', etc.) reliably using heuristics + langdetect."""
    sample = (text or "").strip()
    if len(sample) < 20:
        return "unknown"

    words = set(re.findall(r"[a-ząćęłńóśźż]{2,}", sample.lower()))
    pl_hits = len(words & POLISH_STOPWORDS)
    en_hits = len(words & ENGLISH_STOPWORDS)
    pl_diacritics = len(POLISH_CHARS_RE.findall(sample))

    # Strong deterministic heuristic first
    if pl_diacritics >= 6 and pl_hits >= 2:
        return "pl"
    if pl_hits >= 4 and pl_hits > en_hits:
        return "pl"
    if en_hits >= 5 and pl_diacritics <= 2:
        return "en"

    if _HAS_LANGDETECT:
        try:
            lang = detect(sample[:3000])
            return str(lang)
        except LangDetectException:
            pass

    if en_hits >= pl_hits and en_hits > 0:
        return "en"
    if pl_hits > en_hits:
        return "pl"
    return "unknown"


def requires_polish_language(title: str, description: str) -> bool:
    """Return True if the posting requires Polish proficiency."""
    combined = f"{title}\n{description}"
    for line in combined.splitlines():
        if "polish" not in line.lower() and "polsk" not in line.lower():
            continue
        if any(opt.search(line) for opt in POLISH_OPTIONAL_PATTERNS):
            continue
        if any(req.search(line) for req in POLISH_REQUIRED_PATTERNS):
            return True

    # Also catch multi-line phrasing across whole text when not negated
    if any(req.search(combined) for req in POLISH_REQUIRED_PATTERNS):
        if not any(opt.search(combined) for opt in POLISH_OPTIONAL_PATTERNS):
            return True
    return False


def check_poland_relevance(
    location: str,
    title: str = "",
    description: str = "",
    extra_keywords: Optional[Sequence[str]] = None,
    trust_source_poland: bool = False,
) -> Tuple[bool, bool]:
    """
    Determine whether a job is relevant to Poland/EMEA/EU Remote.
    Returns (is_relevant, is_remote).
    """
    loc_lower = (location or "").lower()
    title_lower = (title or "").lower()
    desc_head = (description or "")[:1500].lower()

    is_remote = any(
        tok in f"{loc_lower} {title_lower}"
        for tok in ("remote", "zdalnie", "zdalna", "home office", "work from home", "anywhere")
    )

    tokens = list(POLAND_CORE_TOKENS)
    if extra_keywords:
        tokens.extend(k.lower() for k in extra_keywords if k.strip())

    # Direct match in location or title
    if any(tok in loc_lower for tok in tokens) or any(tok in title_lower for tok in tokens):
        return True, is_remote

    # Check ", PL" or standalone "PL" country code in location
    if re.search(r"(?:^|[\s,(/])pl(?:$|[\s,)/])", loc_lower):
        return True, is_remote

    # Reject explicit non-Poland locations when Poland isn't mentioned
    if any(bad in loc_lower for bad in NON_POLAND_EXCLUSIVE_TOKENS):
        return False, is_remote

    # Polish job boards default to Poland when location is blank/remote
    if trust_source_poland and (not loc_lower or is_remote or "poland" in desc_head or "polska" in desc_head):
        return True, is_remote

    # Check top of description for Poland / Warsaw / Krakow / Remote EMEA / Remote EU
    if any(tok in desc_head for tok in tokens):
        return True, is_remote

    # Generic "Remote" without region: check if explicitly restricted outside EU
    if is_remote:
        if any(bad in desc_head for bad in NON_POLAND_EXCLUSIVE_TOKENS):
            return False, True
        if any(tok in desc_head for tok in ("worldwide", "global", "anywhere", "emea", "europe", "eu ", "cet", "cest")):
            return True, True

    return False, is_remote


class BlacklistEngine:
    """Evaluates jobs against language rules, Polish requirement regex, location, and DB blacklists."""

    def __init__(self, poland_keywords: Optional[List[str]] = None) -> None:
        self.poland_keywords = poland_keywords or []

    def evaluate(
        self,
        *,
        source_name: str,
        company_name: str,
        job_title: str,
        location: str,
        apply_url: str,
        description_text: str,
        is_remote: bool,
        experience_level: str,
        user_filters: Dict[str, Any],
        blacklist_rules: Sequence[Dict[str, Any]],
        trust_source_poland: bool = False,
    ) -> FilterDecision:
        """Run full filtering pipeline on a job posting."""
        combined_text = f"{job_title}\n{description_text}"
        lang = detect_language(combined_text)
        polish_req = requires_polish_language(job_title, description_text)

        loc_ok, detected_remote = check_poland_relevance(
            location=location,
            title=job_title,
            description=description_text,
            extra_keywords=self.poland_keywords,
            trust_source_poland=trust_source_poland,
        )
        effective_remote = is_remote or detected_remote

        if not loc_ok:
            return FilterDecision(
                allowed=False,
                reason=f"Location not relevant to Poland/EMEA: {location or 'unspecified'}",
                language=lang,
                polish_required=polish_req,
                location_relevant=False,
            )

        if user_filters.get("remote_only") and not effective_remote:
            return FilterDecision(
                allowed=False,
                reason="Filtered by remote_only preference",
                language=lang,
                polish_required=polish_req,
                location_relevant=True,
            )

        if user_filters.get("english_only", True) and lang not in ("en", "unknown"):
            return FilterDecision(
                allowed=False,
                reason=f"Non-English job posting detected (lang={lang})",
                language=lang,
                polish_required=polish_req,
                location_relevant=True,
            )

        if user_filters.get("block_polish_required", True) and polish_req:
            return FilterDecision(
                allowed=False,
                reason="Polish language proficiency required",
                language=lang,
                polish_required=True,
                location_relevant=True,
            )

        # Experience level filter (if user selected specific levels)
        allowed_levels = [lvl.lower() for lvl in user_filters.get("experience_levels", []) if lvl]
        if allowed_levels and experience_level:
            exp_low = experience_level.lower()
            if not any(lvl in exp_low for lvl in allowed_levels):
                return FilterDecision(
                    allowed=False,
                    reason=f"Experience level '{experience_level}' not in {allowed_levels}",
                    language=lang,
                    polish_required=polish_req,
                    location_relevant=True,
                )

        # Enabled sources filter
        enabled_sources = [s.lower() for s in user_filters.get("enabled_sources", []) if s]
        if enabled_sources and source_name.lower() not in enabled_sources:
            return FilterDecision(
                allowed=False,
                reason=f"Source '{source_name}' disabled in user filters",
                language=lang,
                polish_required=polish_req,
                location_relevant=True,
            )

        # Include keywords filter (if specified, at least one must match)
        include_kws = [k.strip().lower() for k in user_filters.get("include_keywords", []) if k.strip()]
        if include_kws:
            haystack = f"{company_name} {job_title} {description_text}".lower()
            if not any(kw in haystack for kw in include_kws):
                return FilterDecision(
                    allowed=False,
                    reason="Missing required include_keywords",
                    language=lang,
                    polish_required=polish_req,
                    location_relevant=True,
                )

        # Exclude keywords from user_filters
        exclude_kws = [k.strip().lower() for k in user_filters.get("exclude_keywords", []) if k.strip()]
        if exclude_kws:
            haystack = f"{job_title} {description_text}".lower()
            for kw in exclude_kws:
                if kw in haystack:
                    return FilterDecision(
                        allowed=False,
                        reason=f"Matched excluded keyword: {kw}",
                        language=lang,
                        polish_required=polish_req,
                        location_relevant=True,
                    )

        # Dynamic DB blacklist rules
        for rule in blacklist_rules:
            if not rule.get("is_active", 1):
                continue
            rtype = str(rule.get("rule_type", "")).lower()
            pattern = str(rule.get("pattern", ""))
            is_regex = bool(rule.get("is_regex", 0))
            if not pattern:
                continue

            if rtype == "company":
                target = company_name
            elif rtype == "title":
                target = job_title
            elif rtype == "location":
                target = location
            elif rtype == "domain":
                target = apply_url
            else:
                target = f"{company_name} {job_title} {description_text}"

            if self._matches(pattern, target, is_regex):
                return FilterDecision(
                    allowed=False,
                    reason=f"Blacklisted ({rtype}): {pattern}",
                    language=lang,
                    polish_required=polish_req,
                    location_relevant=True,
                )

        return FilterDecision(
            allowed=True,
            reason="",
            language=lang,
            polish_required=polish_req,
            location_relevant=True,
        )

    @staticmethod
    def _matches(pattern: str, target: str, is_regex: bool) -> bool:
        if not target:
            return False
        if is_regex:
            try:
                return bool(re.search(pattern, target, re.IGNORECASE))
            except re.error:
                return pattern.lower() in target.lower()
        return pattern.lower() in target.lower()
