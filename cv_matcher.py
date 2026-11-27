"""CV Parser (PDF/TXT/MD/JSON) and weighted skill/role matching engine."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set, Tuple

logger = logging.getLogger(__name__)

# Canonical skill -> list of regex aliases (case-insensitive)
SKILL_SYNONYMS: Dict[str, List[str]] = {
    "Python": [r"\bpython\b", r"\bpython3\b"],
    "FastAPI": [r"\bfastapi\b"],
    "Django": [r"\bdjango\b", r"\bdrf\b"],
    "Flask": [r"\bflask\b"],
    "Asyncio": [r"\basyncio\b", r"\baiohttp\b"],
    "Pydantic": [r"\bpydantic\b"],
    "SQLAlchemy": [r"\bsqlalchemy\b"],
    "Go": [r"\bgolang\b", r"\bgo\b"],
    "Java": [r"\bjava\b", r"\bspring\s*boot\b", r"\bspring\b"],
    "Kotlin": [r"\bkotlin\b"],
    "C#": [r"\bc#", r"\b\.net\b", r"\basp\.net\b", r"\bdotnet\b"],
    "C++": [r"\bc\+\+\b", r"\bcpp\b"],
    "Rust": [r"\brust\b"],
    "TypeScript": [r"\btypescript\b", r"\bts\b"],
    "JavaScript": [r"\bjavascript\b", r"\bjs\b", r"\bes6\b"],
    "Node.js": [r"\bnode\.?js\b", r"\bnestjs\b", r"\bexpress\.?js\b"],
    "React": [r"\breact(?:\.js)?\b", r"\bnext\.?js\b"],
    "Angular": [r"\bangular\b"],
    "Vue.js": [r"\bvue(?:\.js)?\b", r"\bnuxt\b"],
    "SQL": [r"\bsql\b"],
    "PostgreSQL": [r"\bpostgres(?:ql)?\b", r"\bpsql\b"],
    "MySQL": [r"\bmysql\b", r"\bmariadb\b"],
    "MongoDB": [r"\bmongodb\b", r"\bmongo\b"],
    "Redis": [r"\bredis\b"],
    "Elasticsearch": [r"\belasticsearch\b", r"\bopensearch\b"],
    "Kafka": [r"\bkafka\b", r"\bconfluent\b"],
    "RabbitMQ": [r"\brabbitmq\b", r"\bamqp\b"],
    "Celery": [r"\bcelery\b"],
    "Docker": [r"\bdocker\b", r"\bcontainers?\b"],
    "Kubernetes": [r"\bkubernetes\b", r"\bk8s\b", r"\bhelm\b"],
    "Terraform": [r"\bterraform\b", r"\bopentofu\b", r"\biac\b"],
    "Ansible": [r"\bansible\b"],
    "AWS": [r"\baws\b", r"\bamazon web services\b", r"\bec2\b", r"\beks\b", r"\blambda\b", r"\bs3\b"],
    "GCP": [r"\bgcp\b", r"\bgoogle cloud\b", r"\bgke\b", r"\bbigquery\b"],
    "Azure": [r"\bazure\b", r"\baks\b"],
    "CI/CD": [r"\bci/cd\b", r"\bgithub actions\b", r"\bgitlab ci\b", r"\bjenkins\b"],
    "Linux": [r"\blinux\b", r"\bubuntu\b", r"\bbash\b"],
    "Git": [r"\bgit\b", r"\bgithub\b", r"\bgitlab\b"],
    "REST API": [r"\brest(?:ful)?\s*api\b", r"\bopenapi\b", r"\bswagger\b"],
    "GraphQL": [r"\bgraphql\b"],
    "gRPC": [r"\bgrpc\b", r"\bprotobuf\b"],
    "Microservices": [r"\bmicroservices?\b", r"\bdistributed systems?\b"],
    "PyTorch": [r"\bpytorch\b"],
    "TensorFlow": [r"\btensorflow\b", r"\bkeras\b"],
    "Scikit-Learn": [r"\bscikit-learn\b", r"\bsklearn\b"],
    "Pandas": [r"\bpandas\b"],
    "NumPy": [r"\bnumpy\b"],
    "LLM / GenAI": [r"\bllm\b", r"\bgenerative ai\b", r"\bgenai\b", r"\brag\b", r"\blangchain\b", r"\bopenai\b"],
    "Spark": [r"\bspark\b", r"\bpyspark\b"],
    "Airflow": [r"\bairflow\b"],
    "dbt": [r"\bdbt\b"],
    "Snowflake": [r"\bsnowflake\b"],
    "Databricks": [r"\bdatabricks\b"],
    "Playwright": [r"\bplaywright\b"],
    "Selenium": [r"\bselenium\b"],
    "Pytest": [r"\bpytest\b", r"\bunit testing\b"],
    "Prometheus": [r"\bprometheus\b", r"\bgrafana\b", r"\bobservability\b"],
    "Security": [r"\bowasp\b", r"\bcybersecurity\b", r"\bappsec\b", r"\boauth2\b", r"\bjwt\b"],
    "Scrum / Agile": [r"\bagile\b", r"\bscrum\b", r"\bjira\b"],
}

ROLE_KEYWORDS: Dict[str, List[str]] = {
    "backend": ["backend", "back-end", "python developer", "python engineer", "api engineer", "server-side"],
    "fullstack": ["fullstack", "full-stack", "full stack"],
    "frontend": ["frontend", "front-end", "react developer", "angular", "ui engineer"],
    "data_ai": ["data engineer", "data scientist", "machine learning", "ml engineer", "ai engineer", "analytics engineer"],
    "devops_cloud": ["devops", "sre", "site reliability", "platform engineer", "cloud engineer", "infrastructure"],
    "qa": ["qa", "quality assurance", "sdet", "test automation", "automation engineer"],
    "mobile": ["android", "ios", "mobile", "flutter", "react native"],
    "product_management": ["product manager", "product owner", "project manager", "scrum master"],
}

SENIORITY_ORDER: Dict[str, int] = {
    "intern": 0,
    "junior": 1,
    "mid": 2,
    "senior": 3,
    "lead": 4,
    "principal": 5,
}

COMPILED_SKILL_PATTERNS: Dict[str, List[re.Pattern[str]]] = {
    skill: [re.compile(pat, re.IGNORECASE) for pat in patterns]
    for skill, patterns in SKILL_SYNONYMS.items()
}


@dataclass
class CVProfile:
    """Structured representation of candidate's CV and target skills."""

    skills: List[str] = field(default_factory=list)
    custom_keywords: List[str] = field(default_factory=list)
    roles: List[str] = field(default_factory=list)
    seniority: str = "mid"
    raw_text: str = ""


@dataclass
class CVMatchResult:
    """Scored match result for a job posting against the candidate CV."""

    score: float
    matched_skills: List[str]
    missing_skills: List[str]
    detected_role: str
    detected_seniority: str


def extract_skills_from_text(text: str, extra_skills: Optional[Iterable[str]] = None) -> List[str]:
    """Extract canonical skills detected in arbitrary text."""
    if not text:
        return []
    found: List[str] = []
    for canonical, patterns in COMPILED_SKILL_PATTERNS.items():
        if any(p.search(text) for p in patterns):
            found.append(canonical)
    if extra_skills:
        lower_text = text.lower()
        for custom in extra_skills:
            cleaned = custom.strip()
            if not cleaned or cleaned in found:
                continue
            pattern = re.compile(rf"(?<!\w){re.escape(cleaned.lower())}(?!\w)", re.IGNORECASE)
            if pattern.search(lower_text):
                found.append(cleaned)
    return found


def detect_role(text: str) -> str:
    """Detect primary engineering/tech role category from title or CV text."""
    lower = (text or "").lower()
    best_role = "software"
    best_hits = 0
    for role, kws in ROLE_KEYWORDS.items():
        hits = sum(1 for kw in kws if kw in lower)
        if hits > best_hits:
            best_hits = hits
            best_role = role
    return best_role


def detect_seniority(text: str) -> str:
    """Detect seniority tier from title or CV text."""
    lower = (text or "").lower()
    if any(tok in lower for tok in ("staff", "principal", "distinguished", "architect")):
        return "principal"
    if any(tok in lower for tok in ("lead", "tech lead", "team lead", "head of", "manager")):
        return "lead"
    if any(tok in lower for tok in ("senior", "sr.", "sr ", "expert")):
        return "senior"
    if any(tok in lower for tok in ("mid", "regular", "intermediate", "ii")):
        return "mid"
    if any(tok in lower for tok in ("junior", "jr.", "jr ", "entry", "graduate")):
        return "junior"
    if any(tok in lower for tok in ("intern", "internship", "trainee", "staż", "praktyk")):
        return "intern"
    return "mid"


class CVMatcher:
    """Loads candidate CV from PDF/TXT/JSON + env skills and scores jobs."""

    def __init__(self, cv_file_path: str = "cv.pdf", env_skills: Optional[List[str]] = None) -> None:
        self.cv_file_path = cv_file_path
        self.env_skills = [s.strip() for s in (env_skills or []) if s.strip()]
        self.profile = CVProfile()
        self.reload()

    def reload(self) -> CVProfile:
        """Load or reload CV profile from disk and env fallback."""
        raw_text = ""
        parsed_skills: List[str] = []
        parsed_roles: List[str] = []
        parsed_seniority = "mid"
        path = Path(self.cv_file_path)

        if path.exists() and path.is_file():
            suffix = path.suffix.lower()
            try:
                if suffix == ".pdf":
                    raw_text = self._read_pdf(path)
                elif suffix == ".json":
                    data = json.loads(path.read_text(encoding="utf-8"))
                    if isinstance(data, dict):
                        parsed_skills.extend(str(x) for x in data.get("skills", []))
                        parsed_roles.extend(str(x) for x in data.get("roles", []))
                        if data.get("seniority"):
                            parsed_seniority = str(data["seniority"]).lower()
                        raw_text = str(data.get("summary", "")) + "\n" + json.dumps(data)
                    else:
                        raw_text = json.dumps(data)
                else:
                    raw_text = path.read_text(encoding="utf-8", errors="ignore")
            except Exception as exc:
                logger.warning("Failed to parse CV file %s: %s", path, exc)
        else:
            # Also check fallback cv.txt / cv.json if default cv.pdf does not exist
            for fallback_name in ("cv.txt", "cv.md", "cv.json"):
                fb = Path(fallback_name)
                if fb.exists() and fb.is_file():
                    try:
                        raw_text = fb.read_text(encoding="utf-8", errors="ignore")
                        break
                    except Exception:
                        pass

        detected_from_cv = extract_skills_from_text(raw_text, extra_skills=self.env_skills)
        merged_skills: List[str] = []
        seen_lower: Set[str] = set()

        for skill in list(parsed_skills) + list(detected_from_cv) + list(self.env_skills):
            canonical = self._canonicalize_skill(skill)
            key = canonical.lower()
            if canonical and key not in seen_lower:
                seen_lower.add(key)
                merged_skills.append(canonical)

        if not parsed_roles and raw_text:
            parsed_roles = [detect_role(raw_text)]
        if raw_text and parsed_seniority == "mid":
            parsed_seniority = detect_seniority(raw_text)

        custom_keywords = [
            s for s in merged_skills if s not in COMPILED_SKILL_PATTERNS
        ]
        self.profile = CVProfile(
            skills=merged_skills,
            custom_keywords=custom_keywords,
            roles=parsed_roles,
            seniority=parsed_seniority,
            raw_text=raw_text,
        )
        logger.info(
            "Loaded CV profile: %d skills, roles=%s, seniority=%s",
            len(self.profile.skills),
            self.profile.roles,
            self.profile.seniority,
        )
        return self.profile

    def update_skills(self, skills: List[str]) -> CVProfile:
        """Update custom/env skills dynamically and reload profile."""
        self.env_skills = [s.strip() for s in skills if s.strip()]
        return self.reload()

    @staticmethod
    def _canonicalize_skill(skill: str) -> str:
        s = skill.strip()
        if not s:
            return ""
        for canonical, patterns in COMPILED_SKILL_PATTERNS.items():
            if s.lower() == canonical.lower() or any(p.fullmatch(s) for p in patterns):
                return canonical
        return s

    @staticmethod
    def _read_pdf(path: Path) -> str:
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        chunks: List[str] = []
        for page in reader.pages:
            text = page.extract_text() or ""
            if text:
                chunks.append(text)
        return "\n".join(chunks)

    def score_job(
        self,
        job_title: str,
        description_text: str,
        experience_level: str = "",
    ) -> CVMatchResult:
        """Compute weighted 0-100 CV match score and matched/missing skills."""
        combined = f"{job_title}\n{description_text}"
        job_skills = extract_skills_from_text(combined, extra_skills=self.profile.custom_keywords)
        title_skills = extract_skills_from_text(job_title, extra_skills=self.profile.custom_keywords)

        candidate_skills_lower = {s.lower(): s for s in self.profile.skills}
        job_skill_set = {s.lower(): s for s in job_skills}
        title_skill_set = {s.lower() for s in title_skills}

        matched_skills: List[str] = []
        missing_skills: List[str] = []

        for js_low, js_canon in job_skill_set.items():
            if js_low in candidate_skills_lower:
                matched_skills.append(js_canon)
            else:
                missing_skills.append(js_canon)

        # Also check direct substring matches for candidate skills not in standard taxonomy
        lower_combined = combined.lower()
        matched_lower = {m.lower() for m in matched_skills}
        for cs_low, cs_canon in candidate_skills_lower.items():
            if cs_low not in matched_lower:
                pat = re.compile(rf"(?<!\w){re.escape(cs_low)}(?!\w)", re.IGNORECASE)
                if pat.search(lower_combined):
                    matched_skills.append(cs_canon)
                    matched_lower.add(cs_low)

        detected_role = detect_role(job_title)
        detected_seniority = detect_seniority(f"{job_title} {experience_level}")

        if not self.profile.skills:
            # Neutral baseline when candidate has not configured CV skills yet
            return CVMatchResult(
                score=50.0,
                matched_skills=matched_skills,
                missing_skills=missing_skills[:10],
                detected_role=detected_role,
                detected_seniority=detected_seniority,
            )

        # Weighted skill scoring:
        # 1. Job skill coverage (how many of the job's required/listed skills the candidate has)
        # 2. Candidate core skill overlap (rewarding jobs that match multiple core skills)
        # 3. Title skill bonus (e.g., "Senior Python Engineer" when candidate has Python)
        if job_skill_set:
            job_coverage = len(matched_skills) / max(len(job_skill_set), 1)
        else:
            job_coverage = 0.0

        candidate_depth = min(len(matched_skills) / min(max(len(self.profile.skills), 1), 8), 1.0)
        title_hits = sum(1 for t in title_skill_set if t in candidate_skills_lower)
        title_bonus = min(title_hits * 10.0, 20.0)

        role_bonus = 10.0 if detected_role in self.profile.roles else 0.0

        # Seniority alignment bonus / slight mismatch penalty
        cand_lvl = SENIORITY_ORDER.get(self.profile.seniority, 2)
        job_lvl = SENIORITY_ORDER.get(detected_seniority, 2)
        lvl_diff = abs(cand_lvl - job_lvl)
        seniority_adj = 5.0 if lvl_diff == 0 else (0.0 if lvl_diff == 1 else -8.0)

        raw_score = (
            (job_coverage * 48.0)
            + (candidate_depth * 27.0)
            + title_bonus
            + role_bonus
            + seniority_adj
        )
        # Ensure jobs with zero skill matches stay low
        if not matched_skills and not title_hits:
            raw_score = min(raw_score, 12.0)

        final_score = round(max(0.0, min(100.0, raw_score)), 1)

        return CVMatchResult(
            score=final_score,
            matched_skills=sorted(matched_skills),
            missing_skills=sorted(missing_skills)[:10],
            detected_role=detected_role,
            detected_seniority=detected_seniority,
        )
