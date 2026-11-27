"""Application configuration powered by Pydantic Settings."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


DEFAULT_POLAND_LOCATIONS: List[str] = [
    "Poland",
    "Polska",
    "Warsaw",
    "Warszawa",
    "Kraków",
    "Krakow",
    "Wrocław",
    "Wroclaw",
    "Gdańsk",
    "Gdansk",
    "Poznań",
    "Poznan",
    "Katowice",
    "Łódź",
    "Lodz",
    "Szczecin",
    "Lublin",
    "Bydgoszcz",
    "Białystok",
    "Bialystok",
    "Rzeszów",
    "Rzeszow",
    "Gdynia",
    "Sopot",
    "Trójmiasto",
    "Tricity",
    "Bielsko-Biała",
    "Gliwice",
    "Toruń",
    "Torun",
    "Olsztyn",
    "Kielce",
    "Opole",
    "Zielona Góra",
    "Remote EMEA",
    "Remote EU",
    "Remote Europe",
    "Remote Poland",
    "Remote - Poland",
    "EMEA Remote",
    "EU Remote",
]


class Settings(BaseSettings):
    """Global settings loaded from environment variables and .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Telegram settings
    telegram_bot_token: str = Field(default="", description="Telegram Bot API token")
    telegram_chat_id: str = Field(default="", description="Target chat or supergroup ID")
    telegram_admin_ids: List[int] = Field(default_factory=list)
    telegram_topics_enabled: bool = Field(default=True)

    # WebApp / Mini App settings
    webapp_host: str = Field(default="0.0.0.0")
    webapp_port: int = Field(default=8080, ge=1, le=65535)
    webapp_public_url: str = Field(default="")

    # Database settings
    database_path: str = Field(default="data/poland_jobs.db")

    # CV & matching settings
    cv_file_path: str = Field(default="cv.pdf")
    cv_skills: List[str] = Field(default_factory=list)
    min_cv_match_score: float = Field(default=25.0, ge=0.0, le=100.0)

    # Filtering defaults
    require_english_only: bool = Field(default=True)
    block_polish_required: bool = Field(default=True)
    poland_location_keywords: List[str] = Field(
        default_factory=lambda: list(DEFAULT_POLAND_LOCATIONS)
    )
    default_blacklist_companies: List[str] = Field(default_factory=list)
    default_blacklist_keywords: List[str] = Field(default_factory=list)

    # Scraper & concurrency settings
    concurrency_limit: int = Field(default=60, ge=1, le=250)
    poll_interval_minutes: int = Field(default=12, ge=1, le=120)
    poll_jitter_seconds: int = Field(default=90, ge=0, le=600)
    request_timeout_seconds: int = Field(default=20, ge=5, le=120)
    max_retries: int = Field(default=3, ge=0, le=10)
    impersonate_browser: str = Field(default="chrome124")
    proxy_list: List[str] = Field(default_factory=list)
    company_batch_size: int = Field(default=0, ge=0)

    # Company seeder settings
    auto_seed_on_startup: bool = Field(default=True)
    seeder_interval_hours: int = Field(default=24, ge=1, le=168)

    # Logging
    log_level: str = Field(default="INFO")
    log_file: str = Field(default="logs/poland_job_hunter.log")

    # LinkedIn Referral Discovery & Outreach settings
    referral_discovery_enabled: bool = Field(default=True)
    serper_api_key: str = Field(default="")
    candidate_pitch: str = Field(
        default="3+ years of IT/SQL/Python experience and full Polish work authorization"
    )
    cdp_url: str = Field(default="http://localhost:9222")
    max_daily_connects: int = Field(default=15, ge=1, le=50)
    max_daily_dms: int = Field(default=25, ge=1, le=100)

    @field_validator(
        "cv_skills",
        "poland_location_keywords",
        "default_blacklist_companies",
        "default_blacklist_keywords",
        "proxy_list",
        mode="before",
    )
    @classmethod
    def _split_csv_strings(cls, value: object) -> List[str]:
        if value is None:
            return []
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        if isinstance(value, (list, tuple, set)):
            return [str(item).strip() for item in value if str(item).strip()]
        return []

    @field_validator("telegram_admin_ids", mode="before")
    @classmethod
    def _split_admin_ids(cls, value: object) -> List[int]:
        if value is None or value == "":
            return []
        if isinstance(value, int):
            return [value]
        if isinstance(value, str):
            result: List[int] = []
            for part in value.split(","):
                cleaned = part.strip()
                if cleaned.lstrip("-").isdigit():
                    result.append(int(cleaned))
            return result
        if isinstance(value, (list, tuple, set)):
            return [int(x) for x in value]
        return []

    @property
    def db_path_obj(self) -> Path:
        return Path(self.database_path)

    @property
    def normalized_webapp_url(self) -> str:
        return self.webapp_public_url.rstrip("/")

    @property
    def has_https_webapp(self) -> bool:
        return self.normalized_webapp_url.startswith("https://")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
