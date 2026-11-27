"""Unified entrypoint running the job scheduler, aiogram 3 bot, and FastAPI Mini App concurrently."""

from __future__ import annotations

import asyncio
import logging
import signal
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import List

import uvicorn

from blacklist_engine import BlacklistEngine
from company_seeder import CompanySeeder
from config import Settings, get_settings
from cv_matcher import CVMatcher
from database import Database
from referral_finder import ReferralFinder
from scheduler import JobScheduler
from scrapers.base import AsyncHttpClient
from telegram_bot import TelegramBotManager
from webapp import create_app


def configure_logging(settings: Settings) -> None:
    """Configure console and rotating file logging."""
    log_path = Path(settings.log_file)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    level = getattr(logging, settings.log_level.upper(), logging.INFO)

    formatter = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    root = logging.getLogger()
    root.setLevel(level)
    root.handlers.clear()

    stream_handler = logging.StreamHandler(sys.stdout)
    stream_handler.setFormatter(formatter)
    root.addHandler(stream_handler)

    file_handler = RotatingFileHandler(
        log_path,
        maxBytes=10 * 1024 * 1024,
        backupCount=5,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    root.addHandler(file_handler)


async def seed_default_blacklists(db: Database, settings: Settings) -> None:
    """Ensure .env default company/keyword blacklists exist in SQLite."""
    for comp in settings.default_blacklist_companies:
        await db.add_blacklist_rule("company", comp, reason="Default .env blacklist")
    for kw in settings.default_blacklist_keywords:
        await db.add_blacklist_rule("keyword", kw, reason="Default .env blacklist")


async def run_application() -> None:
    """Boot and coordinate Database, HTTP Client, FastAPI, aiogram Bot, and JobScheduler."""
    settings = get_settings()
    configure_logging(settings)
    logger = logging.getLogger("main")

    db = Database(settings.database_path)
    await db.connect()
    await seed_default_blacklists(db, settings)

    # Sync initial min_cv_match_score from .env if not overridden
    filters = await db.get_all_filters()
    if "min_cv_score" not in filters:
        await db.set_filter("min_cv_score", settings.min_cv_match_score)

    cv_matcher = CVMatcher(
        cv_file_path=settings.cv_file_path,
        env_skills=settings.cv_skills,
    )
    blacklist_engine = BlacklistEngine(poland_keywords=settings.poland_location_keywords)
    http_client = AsyncHttpClient(
        concurrency=settings.concurrency_limit,
        timeout_seconds=settings.request_timeout_seconds,
        max_retries=settings.max_retries,
        impersonate=settings.impersonate_browser,
        proxies=settings.proxy_list,
    )
    await http_client.start()

    seeder = CompanySeeder(db=db, client=http_client)
    referral_finder = ReferralFinder(db=db, settings=settings)

    scheduler_ref: List[JobScheduler] = []

    async def _manual_scan() -> dict:
        return await scheduler_ref[0].run_once()

    async def _manual_seed() -> dict:
        return await seeder.run_full_seed(probe_limit=150)

    bot_manager = TelegramBotManager(
        settings=settings,
        db=db,
        cv_matcher=cv_matcher,
        trigger_scan_cb=_manual_scan,
        trigger_seed_cb=_manual_seed,
    )
    scheduler = JobScheduler(
        settings=settings,
        db=db,
        http_client=http_client,
        cv_matcher=cv_matcher,
        blacklist_engine=blacklist_engine,
        notifier=bot_manager,
        seeder=seeder,
        referral_finder=referral_finder,
    )
    scheduler_ref.append(scheduler)

    fastapi_app = create_app(
        db=db,
        settings=settings,
        cv_matcher=cv_matcher,
        scheduler=scheduler,
        seeder=seeder,
        referral_finder=referral_finder,
    )
    uvicorn_config = uvicorn.Config(
        app=fastapi_app,
        host=settings.webapp_host,
        port=settings.webapp_port,
        log_level=settings.log_level.lower(),
        access_log=False,
    )
    uvicorn_server = uvicorn.Server(uvicorn_config)
    uvicorn_server.install_signal_handlers = lambda: None  # type: ignore[method-assign]

    stop_event = asyncio.Event()

    def _request_shutdown() -> None:
        logger.info("Shutdown signal received. Stopping services...")
        stop_event.set()
        scheduler.stop()
        uvicorn_server.should_exit = True

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _request_shutdown)
        except NotImplementedError:
            # Windows event loop does not implement add_signal_handler
            signal.signal(sig, lambda *_: _request_shutdown())

    tasks = [
        asyncio.create_task(uvicorn_server.serve(), name="fastapi_webapp"),
        asyncio.create_task(scheduler.start_loop(), name="job_scheduler"),
        asyncio.create_task(bot_manager.start_polling(), name="telegram_bot"),
    ]

    display_host = "127.0.0.1" if settings.webapp_host in ("0.0.0.0", "::") else settings.webapp_host
    logger.info(
        "Poland Job Hunter started | Admin Panel: http://%s:%d/admin | Concurrency=%d | Interval=%dm",
        display_host,
        settings.webapp_port,
        settings.concurrency_limit,
        settings.poll_interval_minutes,
    )

    try:
        await stop_event.wait()
    finally:
        scheduler.stop()
        uvicorn_server.should_exit = True
        await bot_manager.stop()
        for t in tasks:
            if not t.done():
                t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await http_client.close()
        await db.close()
        logger.info("Poland Job Hunter shut down cleanly.")


if __name__ == "__main__":
    try:
        asyncio.run(run_application())
    except KeyboardInterrupt:
        pass
