"""Part 2: Anti-Ban Local Chrome CDP Outreach Worker (runs on Windows against real Chrome)."""

from __future__ import annotations

import argparse
import asyncio
import html
import logging
import random
import signal
import sys
from datetime import datetime, time as dt_time, timedelta, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, Dict, Optional

import httpx
from playwright.async_api import Browser, BrowserContext, Page, async_playwright

from config import Settings, get_settings
from database import Database

try:
    from zoneinfo import ZoneInfo

    WARSAW_TZ = ZoneInfo("Europe/Warsaw")
except Exception:
    WARSAW_TZ = timezone(timedelta(hours=1))  # Fallback CET if tzdata is absent

logger = logging.getLogger("outreach_worker")

ACTIVE_START = dt_time(9, 30)
ACTIVE_END = dt_time(18, 30)

SECURITY_URL_MARKERS = (
    "/login",
    "/uas/login",
    "/checkpoint/challenge",
    "/checkpoint/lg/",
    "/authwall",
)

SECURITY_TEXT_MARKERS = (
    "let's do a quick security check",
    "verify you're human",
    "verify you are human",
    "reached the weekly invitation limit",
    "you've reached the weekly limit",
    "sign in to linkedin",
    "join linkedin",
    "security verification",
    "unusual activity",
)


class LinkedInSecurityHalt(RuntimeError):
    """Raised when LinkedIn presents a CAPTCHA, auth wall, or rate-limit warning."""


def configure_worker_logging(settings: Settings) -> None:
    log_path = Path("logs/outreach_worker.log")
    log_path.parent.mkdir(parents=True, exist_ok=True)
    level = getattr(logging, settings.log_level.upper(), logging.INFO)
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s", "%Y-%m-%d %H:%M:%S")

    root = logging.getLogger()
    root.setLevel(level)
    root.handlers.clear()

    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    root.addHandler(sh)

    fh = RotatingFileHandler(log_path, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8")
    fh.setFormatter(fmt)
    root.addHandler(fh)


def is_within_active_hours(now_warsaw: Optional[datetime] = None) -> bool:
    """Return True only Mon-Fri between 09:30 and 18:30 Europe/Warsaw time."""
    now = now_warsaw or datetime.now(WARSAW_TZ)
    if now.weekday() >= 5:  # Saturday=5, Sunday=6
        return False
    current_t = now.timetz().replace(tzinfo=None)
    return ACTIVE_START <= current_t <= ACTIVE_END


def seconds_until_next_active_window(now_warsaw: Optional[datetime] = None) -> float:
    """Calculate seconds until next Mon-Fri 09:30 Europe/Warsaw active window."""
    now = now_warsaw or datetime.now(WARSAW_TZ)
    if is_within_active_hours(now):
        return 0.0

    candidate_date = now.date()
    if now.weekday() < 5 and now.timetz().replace(tzinfo=None) > ACTIVE_END:
        candidate_date += timedelta(days=1)

    while candidate_date.weekday() >= 5:
        candidate_date += timedelta(days=1)

    next_open = datetime.combine(candidate_date, ACTIVE_START, tzinfo=WARSAW_TZ)
    delta = (next_open - now).total_seconds()
    return max(delta, 60.0)


async def send_telegram_warning(settings: Settings, reason: str) -> None:
    """Send an immediate high-priority warning alert to Telegram when outreach halts."""
    token = settings.telegram_bot_token.strip()
    chat_id = settings.telegram_chat_id.strip()
    if not token or not chat_id or ":" not in token:
        logger.warning("Cannot send Telegram warning alert (missing token/chat_id): %s", reason)
        return

    msg = (
        "🚨 <b>LinkedIn Outreach Worker HALTED</b>\n\n"
        f"⚠️ <b>Reason:</b> <code>{html.escape(reason)}</code>\n"
        "🛡 Outreach has been paused immediately to protect your LinkedIn account.\n"
        "Please inspect Chrome (`C:\\ChromeDebugProfile`) manually before restarting."
    )
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                url,
                json={"chat_id": chat_id, "text": msg, "parse_mode": "HTML"},
            )
            if resp.status_code != 200:
                logger.warning("Telegram warning API failed (%d): %s", resp.status_code, resp.text[:200])
    except Exception as exc:
        logger.warning("Failed delivering Telegram warning alert: %s", exc)


class ChromeOutreachWorker:
    """Connects to real Chrome via CDP and performs paced, human-like two-step outreach."""

    def __init__(
        self,
        settings: Settings,
        db: Database,
        ignore_hours: bool = False,
    ) -> None:
        self.settings = settings
        self.db = db
        self.ignore_hours = ignore_hours
        self._stop_event = asyncio.Event()

    def stop(self) -> None:
        self._stop_event.set()

    async def _sleep_interruptible(self, seconds: float) -> bool:
        """Sleep up to `seconds`, returning False if stop was requested."""
        try:
            await asyncio.wait_for(self._stop_event.wait(), timeout=max(0.1, seconds))
            return False
        except asyncio.TimeoutError:
            return True

    async def _human_scroll_reading(self, page: Page) -> None:
        """Simulate human reading: 2-3 smooth scroll increments over 5 to 12 seconds."""
        increments = random.choice([2, 3])
        total_duration = random.uniform(5.0, 12.0)
        per_step_sleep = total_duration / increments
        for _ in range(increments):
            scroll_px = random.randint(240, 560)
            await page.evaluate(f"window.scrollBy({{top: {scroll_px}, behavior: 'smooth'}});")
            await asyncio.sleep(per_step_sleep * random.uniform(0.8, 1.2))
        await page.evaluate("window.scrollTo({top: 0, behavior: 'smooth'});")
        await asyncio.sleep(random.uniform(0.8, 1.8))

    async def _check_security_walls(self, page: Page) -> None:
        """Raise LinkedInSecurityHalt if CAPTCHA, auth wall, or invitation limit is detected."""
        current_url = (page.url or "").lower()
        for marker in SECURITY_URL_MARKERS:
            if marker in current_url:
                raise LinkedInSecurityHalt(f"Redirected to security/auth URL: {page.url}")

        try:
            body_text = (await page.locator("body").inner_text(timeout=4000)).lower()
        except Exception:
            body_text = ""

        for phrase in SECURITY_TEXT_MARKERS:
            if phrase in body_text:
                raise LinkedInSecurityHalt(f"Detected LinkedIn security/limit banner: '{phrase}'")

        captcha_frames = await page.locator("iframe[src*='captcha'], iframe[src*='arkose']").count()
        if captcha_frames > 0:
            raise LinkedInSecurityHalt("Detected CAPTCHA / Arkose challenge iframe on LinkedIn")

    async def _open_profile_tab(self, context: BrowserContext, url: str) -> Page:
        """Open a new tab in the existing Chrome context and load the LinkedIn profile safely."""
        page = await context.new_page()
        await page.goto(url, wait_until="domcontentloaded", timeout=45000)
        await asyncio.sleep(random.uniform(2.0, 4.0))
        await self._check_security_walls(page)
        await self._human_scroll_reading(page)
        await self._check_security_walls(page)
        return page

    # ------------------------------------------------------------------
    # Step 1: Check Accepted Connections & Send Follow-Up DM
    # ------------------------------------------------------------------

    async def _process_accepted_connection(
        self,
        context: BrowserContext,
        target: Dict[str, Any],
    ) -> bool:
        """Check if a connect_sent profile accepted; if so, send personalized DM."""
        target_id = int(target["id"])
        li_url = str(target["linkedin_url"])
        dm_text = str(target.get("message_text") or "").strip()
        if not dm_text:
            logger.warning("Target #%d (%s) missing message_text; marking skipped.", target_id, li_url)
            await self.db.update_referral_target_status(target_id, "skipped")
            return False

        page: Optional[Page] = None
        try:
            page = await self._open_profile_tab(context, li_url)
            main_section = page.locator("main").first

            # Check if still Pending or not yet connected (Connect button still visible)
            pending_btn = main_section.locator("button:has-text('Pending')").first
            if await pending_btn.count() > 0 and await pending_btn.is_visible():
                logger.info("Target #%d (%s) is still Pending.", target_id, target.get("full_name"))
                return False

            # Primary Message button (exclude locked InMail buttons if possible)
            msg_btn = main_section.locator("button:has-text('Message')").first
            if await msg_btn.count() == 0 or not await msg_btn.is_visible():
                logger.info("Target #%d (%s): primary Message button not visible yet.", target_id, target.get("full_name"))
                return False

            # Confirm 1st-degree badge or absence of Connect in More menu before assuming acceptance
            degree_badge = main_section.locator("span.dist-value, span:has-text('1st')").first
            is_first_degree = (await degree_badge.count() > 0) and ("1st" in (await degree_badge.inner_text()).lower())
            connect_btn = main_section.locator("button:has-text('Connect')").first
            has_connect = await connect_btn.count() > 0 and await connect_btn.is_visible()
            if has_connect and not is_first_degree:
                logger.info("Target #%d (%s): still shows Connect (not accepted).", target_id, target.get("full_name"))
                return False

            # Connection accepted!
            await self.db.update_referral_target_status(target_id, "connected")
            logger.info("Target #%d (%s) accepted connection! Opening DM box...", target_id, target.get("full_name"))

            await msg_btn.click()
            await asyncio.sleep(random.uniform(1.5, 3.0))
            await self._check_security_walls(page)

            # Reject InMail upsell modal if LinkedIn opened Premium InMail prompt instead of DM
            inmail_upsell = page.locator("text=/Try Premium|InMail credits/i").first
            if await inmail_upsell.count() > 0 and await inmail_upsell.is_visible():
                logger.info("Target #%d (%s): Message button triggered InMail upsell (not 1st-degree).", target_id, target.get("full_name"))
                await self.db.update_referral_target_status(target_id, "connect_sent")
                return False

            textbox = page.locator("div.msg-form__contenteditable[role='textbox'], div[role='textbox'][contenteditable='true']").last
            await textbox.wait_for(state="visible", timeout=10000)
            await textbox.click()
            await asyncio.sleep(random.uniform(0.5, 1.2))

            # Human-paced character typing (35-85ms per char)
            await textbox.type(dm_text, delay=random.randint(35, 85))
            await asyncio.sleep(random.uniform(1.0, 2.2))

            send_btn = page.locator("button.msg-form__send-button, button[type='submit']:has-text('Send')").last
            await send_btn.wait_for(state="visible", timeout=8000)
            if await send_btn.is_enabled():
                await send_btn.click()
                await asyncio.sleep(random.uniform(2.0, 3.5))
                await self._check_security_walls(page)
                await self.db.update_referral_target_status(target_id, "dm_sent")
                logger.info("DM sent successfully to #%d (%s)", target_id, target.get("full_name"))
                return True

            logger.warning("Send button remained disabled for #%d (%s)", target_id, target.get("full_name"))
            return False
        except LinkedInSecurityHalt:
            raise
        except Exception as exc:
            logger.warning("Error checking/messaging #%d (%s): %s", target_id, li_url, exc)
            return False
        finally:
            if page is not None:
                try:
                    await page.close()
                except Exception:
                    pass

    # ------------------------------------------------------------------
    # Step 2: Send Blank Connection Request to Oldest Queued Profile
    # ------------------------------------------------------------------

    async def _process_queued_connect(
        self,
        context: BrowserContext,
        target: Dict[str, Any],
    ) -> bool:
        """Visit a queued profile and send a BLANK connection request."""
        target_id = int(target["id"])
        li_url = str(target["linkedin_url"])
        full_name = str(target.get("full_name") or li_url)
        page: Optional[Page] = None

        try:
            page = await self._open_profile_tab(context, li_url)
            main_section = page.locator("main").first

            # Check if already Pending
            pending_btn = main_section.locator("button:has-text('Pending')").first
            if await pending_btn.count() > 0 and await pending_btn.is_visible():
                logger.info("Profile #%d (%s) is already Pending; marking connect_sent.", target_id, full_name)
                await self.db.update_referral_target_status(target_id, "connect_sent")
                return False

            # Check primary Connect button first
            clicked_connect = False
            primary_connect = main_section.locator("button.artdeco-button--primary:has-text('Connect'), button:has-text('Connect')").first
            if await primary_connect.count() > 0 and await primary_connect.is_visible():
                await primary_connect.click()
                clicked_connect = True
            else:
                # Fallback: check inside "More" dropdown menu
                more_btn = main_section.locator("button[aria-label*='More actions'], button:has-text('More')").first
                if await more_btn.count() > 0 and await more_btn.is_visible():
                    await more_btn.click()
                    await asyncio.sleep(random.uniform(0.8, 1.6))
                    dropdown_connect = page.locator(
                        "div.artdeco-dropdown__content--is-open [role='button']:has-text('Connect'), "
                        "div.artdeco-dropdown__content--is-open li:has-text('Connect'), "
                        "div.artdeco-dropdown__content [aria-label*='Invite'][aria-label*='connect']"
                    ).first
                    if await dropdown_connect.count() > 0 and await dropdown_connect.is_visible():
                        await dropdown_connect.click()
                        clicked_connect = True

            if not clicked_connect:
                logger.warning("Connect button not found for #%d (%s); marking skipped.", target_id, full_name)
                await self.db.update_referral_target_status(target_id, "skipped")
                return False

            await asyncio.sleep(random.uniform(1.2, 2.5))
            await self._check_security_walls(page)

            # Send BLANK request: click "Send without a note" (or "Send" if modal presents it directly)
            send_no_note = page.locator(
                "button[aria-label='Send without a note'], "
                "button:has-text('Send without a note')"
            ).first
            if await send_no_note.count() > 0 and await send_no_note.is_visible():
                await send_no_note.click()
            else:
                generic_send = page.locator(
                    "div[role='dialog'] button:has-text('Send'), "
                    "button[aria-label='Send invitation']"
                ).first
                if await generic_send.count() > 0 and await generic_send.is_visible():
                    await generic_send.click()

            await asyncio.sleep(random.uniform(1.5, 2.8))
            await self._check_security_walls(page)
            await self.db.update_referral_target_status(target_id, "connect_sent")
            logger.info("Sent BLANK connection request to #%d (%s) [%s]", target_id, full_name, li_url)
            return True

        except LinkedInSecurityHalt:
            raise
        except Exception as exc:
            logger.warning("Failed sending connection request to #%d (%s): %s", target_id, li_url, exc)
            await self.db.update_referral_target_status(target_id, "failed")
            return False
        finally:
            if page is not None:
                try:
                    await page.close()
                except Exception:
                    pass

    # ------------------------------------------------------------------
    # Worker Cycle & Main Loop
    # ------------------------------------------------------------------

    async def run_cycle(self, context: BrowserContext) -> Dict[str, int]:
        """Run one outreach cycle respecting 24h hard caps and human pacing."""
        actions = {"dms_sent": 0, "connects_sent": 0}

        # Step A: Check accepted connections (>= 24h old) and send follow-up DMs
        dms_24h = await self.db.count_referral_actions_last_24h(["dm_sent"])
        if dms_24h < self.settings.max_daily_dms:
            candidates = await self.db.get_accepted_check_candidates(min_age_hours=24, limit=10)
            for candidate in candidates:
                if self._stop_event.is_set():
                    break
                if dms_24h >= self.settings.max_daily_dms:
                    logger.info("Daily DM hard cap (%d) reached.", self.settings.max_daily_dms)
                    break
                sent = await self._process_accepted_connection(context, candidate)
                if sent:
                    dms_24h += 1
                    actions["dms_sent"] += 1
                delay = random.uniform(65.0, 210.0)
                logger.info("Human pacing sleep: %.1fs before next profile...", delay)
                if not await self._sleep_interruptible(delay):
                    return actions
        else:
            logger.info("Daily DM hard cap (%d/%d) reached; skipping DM checks.", dms_24h, self.settings.max_daily_dms)

        # Step B: Send blank connection request to oldest queued profile
        connects_24h = await self.db.count_referral_actions_last_24h(["connect_sent"])
        while connects_24h < self.settings.max_daily_connects and not self._stop_event.is_set():
            if not self.ignore_hours and not is_within_active_hours():
                logger.info("Outside active Warsaw business hours; stopping cycle.")
                break
            queued = await self.db.get_oldest_queued_referral()
            if not queued:
                break
            sent = await self._process_queued_connect(context, queued)
            if sent:
                connects_24h += 1
                actions["connects_sent"] += 1
            delay = random.uniform(65.0, 210.0)
            logger.info("Human pacing sleep: %.1fs before next profile...", delay)
            if not await self._sleep_interruptible(delay):
                break

        return actions

    async def run(self, once: bool = False) -> None:
        """Main worker loop connecting to real Chrome over CDP."""
        async with async_playwright() as p:
            while not self._stop_event.is_set():
                if not self.ignore_hours and not is_within_active_hours():
                    wait_s = seconds_until_next_active_window()
                    logger.info(
                        "Outside active hours (Mon-Fri 09:30-18:30 Europe/Warsaw). Sleeping %.1f min...",
                        wait_s / 60.0,
                    )
                    if once:
                        break
                    await self._sleep_interruptible(min(wait_s, 1800.0))
                    continue

                browser: Optional[Browser] = None
                try:
                    logger.info("Connecting to local Chrome via CDP: %s", self.settings.cdp_url)
                    browser = await p.chromium.connect_over_cdp(self.settings.cdp_url)
                    if not browser.contexts:
                        raise RuntimeError(
                            "Connected to Chrome CDP, but no default browser context was found. "
                            "Ensure Chrome was launched via start_chrome_debug.bat."
                        )
                    context = browser.contexts[0]
                    summary = await self.run_cycle(context)
                    logger.info("Outreach cycle summary: %s", summary)
                except LinkedInSecurityHalt as sec_exc:
                    logger.critical("SECURITY HALT: %s", sec_exc)
                    await send_telegram_warning(self.settings, str(sec_exc))
                    self.stop()
                    break
                except Exception as exc:
                    logger.error("Outreach cycle error (will retry next cycle): %s", exc)
                finally:
                    if browser is not None:
                        try:
                            await browser.close()
                        except Exception:
                            pass

                if once:
                    break
                idle_wait = random.uniform(300.0, 600.0)
                logger.info("Cycle complete. Next check in %.1f min.", idle_wait / 60.0)
                await self._sleep_interruptible(idle_wait)


async def _main() -> None:
    parser = argparse.ArgumentParser(description="Anti-Ban Local Chrome CDP LinkedIn Outreach Worker")
    parser.add_argument("--once", action="store_true", help="Run a single outreach cycle and exit")
    parser.add_argument(
        "--ignore-hours",
        action="store_true",
        help="Bypass Mon-Fri 09:30-18:30 Europe/Warsaw guard for manual testing",
    )
    args = parser.parse_args()

    settings = get_settings()
    configure_worker_logging(settings)

    db = Database(settings.database_path)
    await db.connect()

    worker = ChromeOutreachWorker(settings=settings, db=db, ignore_hours=args.ignore_hours)

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, worker.stop)
        except NotImplementedError:
            signal.signal(sig, lambda *_: worker.stop())

    try:
        await worker.run(once=args.once)
    finally:
        await db.close()


if __name__ == "__main__":
    try:
        asyncio.run(_main())
    except KeyboardInterrupt:
        pass
