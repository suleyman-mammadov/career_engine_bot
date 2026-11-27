"""aiogram 3 Telegram bot: Forum Topics, interactive filter builder, blacklist UI, CV manager, and job cards."""

from __future__ import annotations

import asyncio
import html
import logging
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest, TelegramRetryAfter
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    WebAppInfo,
)

from config import Settings
from cv_matcher import CVMatcher, detect_role
from database import Database
from referral_finder import build_referral_keyboard, format_referral_alert

logger = logging.getLogger(__name__)

TOPIC_DEFINITIONS: List[Dict[str, str]] = [
    {"key": "high_match", "name": "🔥 High Match (75%+)"},
    {"key": "it_dev", "name": "💻 Software & Backend"},
    {"key": "data_ai", "name": "📊 Data & AI"},
    {"key": "devops_cloud", "name": "☁️ DevOps & Cloud"},
    {"key": "remote", "name": "🌍 Remote Poland/EMEA"},
    {"key": "referrals", "name": "🤝 Referral Targets"},
    {"key": "all", "name": "📋 All Poland Jobs"},
]


class FilterStates(StatesGroup):
    waiting_include_keywords = State()
    waiting_exclude_keywords = State()


class BlacklistStates(StatesGroup):
    waiting_rule_value = State()


def format_job_card(job: Dict[str, Any]) -> str:
    """Format a job record into a clean HTML Telegram message under 4096 chars."""
    title = html.escape(str(job.get("job_title", "Untitled Role")))
    company = html.escape(str(job.get("company_name", "Unknown Company")))
    location = html.escape(str(job.get("location") or "Poland"))
    exp = html.escape(str(job.get("experience_level") or "Unspecified"))
    salary = html.escape(str(job.get("salary") or "Not disclosed"))
    source = html.escape(str(job.get("source_name", "")))
    published = html.escape(str(job.get("published_at") or job.get("discovered_at") or "")[:19].replace("T", " "))
    score = float(job.get("cv_match_score", 0.0))
    skills = job.get("matched_skills") or []
    if isinstance(skills, str):
        skills = [s.strip() for s in skills.split(",") if s.strip()]
    skills_str = ", ".join(html.escape(str(s)) for s in skills[:10]) if skills else "General match"

    remote_tag = " | 🌍 Remote" if job.get("is_remote") else ""
    desc = str(job.get("description_text", "")).strip()
    preview_limit = 900
    preview = desc[:preview_limit].rstrip()
    if len(desc) > preview_limit:
        preview += "..."
    escaped_preview = html.escape(preview)

    card = (
        f"🏢 <b>{company}</b>\n"
        f"💼 <b>{title}</b>\n\n"
        f"📍 <b>Location:</b> {location}{remote_tag}\n"
        f"🎯 <b>CV Match:</b> <b>{score:.1f}%</b>\n"
        f"🛠 <b>Matched Skills:</b> {skills_str}\n"
        f"📊 <b>Level:</b> {exp} | 💰 <b>Salary:</b> {salary}\n"
        f"🕒 <b>Published (UTC):</b> {published or 'N/A'}\n"
        f"🔎 <b>Source:</b> {source}\n\n"
        f"📝 <b>About this job:</b>\n"
        f"<blockquote>{escaped_preview}</blockquote>"
    )
    return card[:4090]


def resolve_topic_key(job: Dict[str, Any]) -> str:
    """Determine which Forum Topic a job belongs to."""
    score = float(job.get("cv_match_score", 0.0))
    if score >= 75.0:
        return "high_match"

    role = detect_role(str(job.get("job_title", "")))
    if role == "data_ai":
        return "data_ai"
    if role == "devops_cloud":
        return "devops_cloud"
    if job.get("is_remote"):
        return "remote"
    if role in ("backend", "fullstack", "frontend", "qa", "mobile", "software"):
        return "it_dev"
    return "all"


class TelegramBotManager:
    """Manages aiogram 3 Bot, interactive commands, Topics routing, and rate-limited alerts."""

    def __init__(
        self,
        settings: Settings,
        db: Database,
        cv_matcher: CVMatcher,
        trigger_scan_cb: Optional[Callable[[], Awaitable[Dict[str, Any]]]] = None,
        trigger_seed_cb: Optional[Callable[[], Awaitable[Dict[str, int]]]] = None,
    ) -> None:
        self.settings = settings
        self.db = db
        self.cv_matcher = cv_matcher
        self.trigger_scan_cb = trigger_scan_cb
        self.trigger_seed_cb = trigger_seed_cb

        self.bot: Optional[Bot] = None
        tok = settings.telegram_bot_token.strip()
        if tok and ":" in tok and not tok.startswith("1234567890:"):
            self.bot = Bot(
                token=tok,
                default=DefaultBotProperties(parse_mode=ParseMode.HTML),
            )

        self.dp = Dispatcher(storage=MemoryStorage())
        self.router = Router()
        self._register_handlers()
        self.dp.include_router(self.router)
        self._send_lock = asyncio.Lock()

    def _is_admin(self, user_id: Optional[int]) -> bool:
        if not self.settings.telegram_admin_ids:
            return True
        return user_id in self.settings.telegram_admin_ids

    def build_job_keyboard(self, job: Dict[str, Any]) -> InlineKeyboardMarkup:
        """Build inline action buttons for a job alert card."""
        job_id = int(job["id"])
        apply_url = str(job.get("apply_url", "https://justjoin.it"))

        if self.settings.has_https_webapp:
            copy_btn = InlineKeyboardButton(
                text="📋 Copy Full Text",
                web_app=WebAppInfo(url=f"{self.settings.normalized_webapp_url}/webapp/job/{job_id}"),
            )
        else:
            copy_btn = InlineKeyboardButton(
                text="📋 Copy Full Text",
                callback_data=f"job:full:{job_id}",
            )

        rows: List[List[InlineKeyboardButton]] = [
            [
                InlineKeyboardButton(text="🔗 Apply Now", url=apply_url),
                copy_btn,
            ],
            [
                InlineKeyboardButton(text="🚫 Ban Company", callback_data=f"job:ban_co:{job_id}"),
            ],
        ]
        return InlineKeyboardMarkup(inline_keyboard=rows)

    async def ensure_topics(self) -> Dict[str, int]:
        """Create or verify Telegram Forum Topics in the configured supergroup."""
        if not self.bot or not self.settings.telegram_chat_id or not self.settings.telegram_topics_enabled:
            return {}

        existing = await self.db.get_topics_map()
        for tdef in TOPIC_DEFINITIONS:
            key = tdef["key"]
            if key in existing:
                continue
            try:
                topic = await self.bot.create_forum_topic(
                    chat_id=self.settings.telegram_chat_id,
                    name=tdef["name"],
                )
                await self.db.upsert_topic(key, tdef["name"], topic.message_thread_id)
                existing[key] = topic.message_thread_id
                await asyncio.sleep(0.35)
            except TelegramBadRequest as exc:
                logger.info("Forum topics unavailable for chat %s (%s). Using flat messages.", self.settings.telegram_chat_id, exc)
                break
            except Exception as exc:
                logger.warning("Failed creating topic %s: %s", key, exc)
                break
        return existing

    async def send_job_alert(self, job: Dict[str, Any]) -> Optional[int]:
        """Send a single job alert card to Telegram with rate-limit safety."""
        if not self.bot or not self.settings.telegram_chat_id:
            logger.debug("Telegram bot token/chat_id not configured; skipping send for job %s", job.get("id"))
            return None

        topics = await self.db.get_topics_map() if self.settings.telegram_topics_enabled else {}
        topic_key = resolve_topic_key(job)
        thread_id = topics.get(topic_key) or topics.get("all")

        text = format_job_card(job)
        keyboard = self.build_job_keyboard(job)

        async with self._send_lock:
            for attempt in range(3):
                try:
                    msg = await self.bot.send_message(
                        chat_id=self.settings.telegram_chat_id,
                        text=text,
                        reply_markup=keyboard,
                        message_thread_id=thread_id,
                        disable_web_page_preview=True,
                    )
                    await self.db.mark_job_notified(int(job["id"]), msg.message_id, thread_id)
                    await asyncio.sleep(0.45)  # Respect Telegram group flood limits
                    return msg.message_id
                except TelegramRetryAfter as exc:
                    wait_s = float(exc.retry_after) + 1.0
                    logger.warning("Telegram flood limit; sleeping %.1fs", wait_s)
                    await asyncio.sleep(wait_s)
                except TelegramBadRequest as exc:
                    if thread_id is not None and "thread" in str(exc).lower():
                        thread_id = None
                        continue
                    logger.warning("Telegram BadRequest sending job %s: %s", job.get("id"), exc)
                    return None
                except Exception as exc:
                    logger.warning("Failed sending job %s to Telegram (attempt %d): %s", job.get("id"), attempt + 1, exc)
                    await asyncio.sleep(1.5)
        return None

    async def send_referral_alert(
        self,
        job_data: Dict[str, Any],
        targets: List[Dict[str, Any]],
        thread_id: Optional[int] = None,
    ) -> Optional[int]:
        """Send discovered LinkedIn referral targets with Queue/Skip inline controls."""
        if not self.bot or not self.settings.telegram_chat_id or not targets:
            return None

        topics = await self.db.get_topics_map() if self.settings.telegram_topics_enabled else {}
        target_thread = topics.get("referrals") or thread_id or topics.get("all")

        text = format_referral_alert(job_data, targets)
        keyboard = build_referral_keyboard(str(job_data.get("job_id") or "N/A"))

        async with self._send_lock:
            for attempt in range(3):
                try:
                    msg = await self.bot.send_message(
                        chat_id=self.settings.telegram_chat_id,
                        text=text,
                        reply_markup=keyboard,
                        message_thread_id=target_thread,
                        disable_web_page_preview=True,
                    )
                    await asyncio.sleep(0.45)
                    return msg.message_id
                except TelegramRetryAfter as exc:
                    await asyncio.sleep(float(exc.retry_after) + 1.0)
                except TelegramBadRequest as exc:
                    if target_thread is not None and "thread" in str(exc).lower():
                        target_thread = None
                        continue
                    logger.warning("Telegram BadRequest sending referral alert: %s", exc)
                    return None
                except Exception as exc:
                    logger.warning("Failed sending referral alert (attempt %d): %s", attempt + 1, exc)
                    await asyncio.sleep(1.5)
        return None

    # ------------------------------------------------------------------
    # Command & Callback Registration
    # ------------------------------------------------------------------

    def _register_handlers(self) -> None:
        r = self.router

        @r.message(Command("start", "help"))
        async def cmd_start(message: Message) -> None:
            stats = await self.db.get_stats()
            await message.answer(
                "🇵🇱 <b>Poland Job Hunter</b> is active!\n\n"
                f"🏢 Tracked Companies: <b>{stats['active_companies']}</b>\n"
                f"💼 Discovered Jobs: <b>{stats['total_jobs']}</b> (Matched: <b>{stats['matched_jobs']}</b>)\n\n"
                "<b>Commands:</b>\n"
                "/filters — Interactive filter & threshold builder\n"
                "/blacklist — Manage banned companies, keywords & regexes\n"
                "/cv — View/update your CV skills or upload PDF/TXT\n"
                "/stats — System & scraper telemetry\n"
                "/scan — Trigger an immediate scrape cycle\n"
                "/seed — Run automated company discovery seeder\n"
                "/referrals — View LinkedIn referral outreach queue & daily caps\n"
                "/topics — Initialize/refresh Forum Topics"
            )

        @r.message(Command("stats"))
        async def cmd_stats(message: Message) -> None:
            stats = await self.db.get_stats()
            ats_lines = "\n".join(
                f"  • <code>{html.escape(k)}</code>: {v}"
                for k, v in list(stats.get("companies_by_ats", {}).items())[:10]
            ) or "  • None yet"
            last = stats.get("last_run")
            last_str = (
                f"{last.get('status')} at {str(last.get('finished_at') or last.get('started_at'))[:19]} "
                f"(+{last.get('jobs_matched', 0)} matched)"
                if last
                else "No runs yet"
            )
            await message.answer(
                "📊 <b>System Telemetry</b>\n\n"
                f"🏢 Active Companies: <b>{stats['active_companies']}</b> / {stats['total_companies']}\n"
                f"📦 By ATS:\n{ats_lines}\n\n"
                f"💼 Total Jobs Stored: <b>{stats['total_jobs']}</b>\n"
                f"✅ Total Matched: <b>{stats['matched_jobs']}</b>\n"
                f"📨 Notified Today: <b>{stats['notified_today']}</b> (Discovered Today: {stats['jobs_today']})\n"
                f"🚫 Active Blacklist Rules: <b>{stats['blacklist_count']}</b>\n"
                f"⏱ Last Scrape: <code>{html.escape(last_str)}</code>"
            )

        @r.message(Command("filters"))
        async def cmd_filters(message: Message) -> None:
            if not self._is_admin(message.from_user.id if message.from_user else None):
                await message.answer("⛔ Unauthorized.")
                return
            text, kb = await self._render_filters_ui()
            await message.answer(text, reply_markup=kb)

        @r.callback_query(F.data.startswith("flt:"))
        async def cb_filters(callback: CallbackQuery, state: FSMContext) -> None:
            if not self._is_admin(callback.from_user.id):
                await callback.answer("Unauthorized", show_alert=True)
                return
            action = callback.data.split(":", 1)[1]
            filters = await self.db.get_all_filters()

            if action == "toggle_remote":
                await self.db.set_filter("remote_only", not bool(filters.get("remote_only")))
            elif action == "toggle_pl_req":
                await self.db.set_filter("block_polish_required", not bool(filters.get("block_polish_required", True)))
            elif action == "toggle_en":
                await self.db.set_filter("english_only", not bool(filters.get("english_only", True)))
            elif action == "toggle_pause":
                await self.db.set_filter("alerts_paused", not bool(filters.get("alerts_paused", False)))
            elif action.startswith("score:"):
                val = float(action.split(":")[1])
                await self.db.set_filter("min_cv_score", val)
            elif action == "set_include":
                await state.set_state(FilterStates.waiting_include_keywords)
                await callback.message.answer(
                    "Send comma-separated <b>required include keywords</b> (or type <code>clear</code> to reset):"
                )
                await callback.answer()
                return
            elif action == "set_exclude":
                await state.set_state(FilterStates.waiting_exclude_keywords)
                await callback.message.answer(
                    "Send comma-separated <b>exclude keywords</b> (or type <code>clear</code> to reset):"
                )
                await callback.answer()
                return

            text, kb = await self._render_filters_ui()
            await callback.message.edit_text(text, reply_markup=kb)
            await callback.answer("Filter updated")

        @r.message(FilterStates.waiting_include_keywords)
        async def fsm_include_kws(message: Message, state: FSMContext) -> None:
            raw = (message.text or "").strip()
            kws = [] if raw.lower() == "clear" else [k.strip() for k in raw.split(",") if k.strip()]
            await self.db.set_filter("include_keywords", kws)
            await state.clear()
            text, kb = await self._render_filters_ui()
            await message.answer(f"✅ Include keywords updated.\n\n{text}", reply_markup=kb)

        @r.message(FilterStates.waiting_exclude_keywords)
        async def fsm_exclude_kws(message: Message, state: FSMContext) -> None:
            raw = (message.text or "").strip()
            kws = [] if raw.lower() == "clear" else [k.strip() for k in raw.split(",") if k.strip()]
            await self.db.set_filter("exclude_keywords", kws)
            await state.clear()
            text, kb = await self._render_filters_ui()
            await message.answer(f"✅ Exclude keywords updated.\n\n{text}", reply_markup=kb)

        @r.message(Command("blacklist"))
        async def cmd_blacklist(message: Message) -> None:
            if not self._is_admin(message.from_user.id if message.from_user else None):
                await message.answer("⛔ Unauthorized.")
                return
            text, kb = await self._render_blacklist_ui()
            await message.answer(text, reply_markup=kb)

        @r.callback_query(F.data.startswith("bl:"))
        async def cb_blacklist(callback: CallbackQuery, state: FSMContext) -> None:
            if not self._is_admin(callback.from_user.id):
                await callback.answer("Unauthorized", show_alert=True)
                return
            parts = callback.data.split(":")
            action = parts[1]
            if action == "add" and len(parts) == 3:
                rule_type = parts[2]
                await state.update_data(rule_type=rule_type)
                await state.set_state(BlacklistStates.waiting_rule_value)
                hint = "regex pattern" if rule_type == "title_regex" else f"{rule_type} pattern"
                await callback.message.answer(f"Send the <b>{html.escape(hint)}</b> to blacklist:")
                await callback.answer()
                return
            if action == "del" and len(parts) == 3 and parts[2].isdigit():
                await self.db.remove_blacklist_rule(int(parts[2]))
                text, kb = await self._render_blacklist_ui()
                await callback.message.edit_text(text, reply_markup=kb)
                await callback.answer("Rule deleted")
                return

        @r.message(BlacklistStates.waiting_rule_value)
        async def fsm_blacklist_val(message: Message, state: FSMContext) -> None:
            data = await state.get_data()
            raw_type = str(data.get("rule_type", "keyword"))
            pattern = (message.text or "").strip()
            await state.clear()
            if not pattern:
                await message.answer("❌ Empty pattern ignored.")
                return
            is_regex = raw_type == "title_regex"
            rule_type = "title" if is_regex else raw_type
            await self.db.add_blacklist_rule(rule_type=rule_type, pattern=pattern, is_regex=is_regex, reason="Bot UI")
            text, kb = await self._render_blacklist_ui()
            await message.answer(f"✅ Added blacklist rule.\n\n{text}", reply_markup=kb)

        @r.callback_query(F.data.startswith("job:"))
        async def cb_job_action(callback: CallbackQuery) -> None:
            parts = callback.data.split(":")
            if len(parts) != 3 or not parts[2].isdigit():
                await callback.answer("Invalid job action", show_alert=True)
                return
            action, job_id = parts[1], int(parts[2])
            job = await self.db.get_job_by_id(job_id)
            if not job:
                await callback.answer("Job not found in DB", show_alert=True)
                return

            if action == "ban_co":
                if not self._is_admin(callback.from_user.id):
                    await callback.answer("Unauthorized", show_alert=True)
                    return
                company = str(job.get("company_name", "")).strip()
                await self.db.add_blacklist_rule("company", company, reason="1-click card ban")
                await callback.answer(f"Banned {company}", show_alert=True)
                return

            if action == "full":
                full_text = (
                    f"{job.get('job_title', '')} — {job.get('company_name', '')}\n"
                    f"Location: {job.get('location', 'Poland')}\n"
                    f"Apply: {job.get('apply_url', '')}\n\n"
                    f"{job.get('description_text', '')}"
                )
                chunks = [full_text[i : i + 3800] for i in range(0, len(full_text), 3800)] or ["No description."]
                for chunk in chunks[:4]:
                    await callback.message.answer(f"<pre>{html.escape(chunk)}</pre>")
                await callback.answer("Sent full copyable text")

        @r.callback_query(F.data.startswith("ref_queue:"))
        async def cb_ref_queue(callback: CallbackQuery) -> None:
            if not self._is_admin(callback.from_user.id):
                await callback.answer("Unauthorized", show_alert=True)
                return
            job_id = callback.data.split(":", 1)[1]
            updated = await self.db.update_referral_status_by_job(
                job_id=job_id,
                to_status="queued",
                allowed_from_statuses=("discovered",),
            )
            await callback.answer(f"Queued {updated} profile(s) for auto-connect!", show_alert=False)
            if callback.message:
                try:
                    await callback.message.edit_reply_markup(
                        reply_markup=InlineKeyboardMarkup(
                            inline_keyboard=[
                                [
                                    InlineKeyboardButton(
                                        text=f"✅ Queued ({updated} targets)",
                                        callback_data="ref_noop:queued",
                                    )
                                ]
                            ]
                        )
                    )
                except TelegramBadRequest:
                    pass

        @r.callback_query(F.data.startswith("ref_skip:"))
        async def cb_ref_skip(callback: CallbackQuery) -> None:
            if not self._is_admin(callback.from_user.id):
                await callback.answer("Unauthorized", show_alert=True)
                return
            job_id = callback.data.split(":", 1)[1]
            updated = await self.db.update_referral_status_by_job(
                job_id=job_id,
                to_status="skipped",
                allowed_from_statuses=("discovered", "queued"),
            )
            await callback.answer(f"Skipped {updated} profile(s).", show_alert=False)
            if callback.message:
                try:
                    await callback.message.edit_reply_markup(
                        reply_markup=InlineKeyboardMarkup(
                            inline_keyboard=[
                                [
                                    InlineKeyboardButton(
                                        text=f"❌ Skipped ({updated} targets)",
                                        callback_data="ref_noop:skipped",
                                    )
                                ]
                            ]
                        )
                    )
                except TelegramBadRequest:
                    pass

        @r.callback_query(F.data.startswith("ref_noop:"))
        async def cb_ref_noop(callback: CallbackQuery) -> None:
            await callback.answer("Action already recorded.")

        @r.message(Command("referrals"))
        async def cmd_referrals(message: Message) -> None:
            if not self._is_admin(message.from_user.id if message.from_user else None):
                await message.answer("⛔ Unauthorized.")
                return
            ref_stats = await self.db.get_referral_stats()
            connects_24h = await self.db.count_referral_actions_last_24h(["connect_sent"])
            dms_24h = await self.db.count_referral_actions_last_24h(["dm_sent"])
            await message.answer(
                "🤝 <b>LinkedIn Referral Pipeline</b>\n\n"
                f"🔍 Discovered: <b>{ref_stats.get('discovered', 0)}</b>\n"
                f"⏳ Queued: <b>{ref_stats.get('queued', 0)}</b>\n"
                f"📨 Connect Sent: <b>{ref_stats.get('connect_sent', 0)}</b>\n"
                f"🔗 Connected: <b>{ref_stats.get('connected', 0)}</b>\n"
                f"💬 DM Sent: <b>{ref_stats.get('dm_sent', 0)}</b>\n"
                f"⏭ Skipped: <b>{ref_stats.get('skipped', 0)}</b> | ❌ Failed: <b>{ref_stats.get('failed', 0)}</b>\n\n"
                f"🛡 <b>24h Outreach Caps:</b>\n"
                f"• Connects: <b>{connects_24h}</b> / {self.settings.max_daily_connects}\n"
                f"• Follow-up DMs: <b>{dms_24h}</b> / {self.settings.max_daily_dms}"
            )

        @r.message(Command("cv"))
        async def cmd_cv(message: Message) -> None:
            if not self._is_admin(message.from_user.id if message.from_user else None):
                await message.answer("⛔ Unauthorized.")
                return
            text = (message.text or "").strip()
            if text.lower().startswith("/cv set "):
                raw_skills = text[8:].strip()
                skills = [s.strip() for s in raw_skills.split(",") if s.strip()]
                profile = self.cv_matcher.update_skills(skills)
                await message.answer(
                    f"✅ Updated CV skills ({len(profile.skills)} total):\n"
                    f"<code>{html.escape(', '.join(profile.skills))}</code>"
                )
                return

            p = self.cv_matcher.profile
            await message.answer(
                "📄 <b>Current CV Profile</b>\n\n"
                f"🎯 <b>Detected Roles:</b> {html.escape(', '.join(p.roles) or 'software')}\n"
                f"📈 <b>Seniority:</b> {html.escape(p.seniority)}\n"
                f"🛠 <b>Skills ({len(p.skills)}):</b>\n"
                f"<code>{html.escape(', '.join(p.skills) or 'None configured')}</code>\n\n"
                "💡 Update skills anytime with:\n"
                "<code>/cv set Python, FastAPI, Docker, AWS, PostgreSQL</code>\n"
                "Or send a <b>.pdf</b> / <b>.txt</b> CV file in this chat!"
            )

        @r.message(F.document)
        async def handle_cv_upload(message: Message) -> None:
            if not self._is_admin(message.from_user.id if message.from_user else None):
                return
            doc = message.document
            if not doc or not doc.file_name:
                return
            fname = doc.file_name.lower()
            if not fname.endswith((".pdf", ".txt", ".md", ".json")):
                return
            if not self.bot:
                return
            dest = Path(self.settings.cv_file_path)
            if dest.suffix.lower() != Path(fname).suffix.lower():
                dest = Path(f"cv{Path(fname).suffix.lower()}")
            file_info = await self.bot.get_file(doc.file_id)
            if file_info.file_path:
                await self.bot.download_file(file_info.file_path, destination=str(dest))
                self.cv_matcher.cv_file_path = str(dest)
                profile = self.cv_matcher.reload()
                await message.answer(
                    f"✅ CV loaded from <code>{html.escape(dest.name)}</code>!\n"
                    f"Extracted <b>{len(profile.skills)}</b> skills: "
                    f"<code>{html.escape(', '.join(profile.skills[:20]))}</code>"
                )

        @r.message(Command("scan"))
        async def cmd_scan(message: Message) -> None:
            if not self._is_admin(message.from_user.id if message.from_user else None):
                await message.answer("⛔ Unauthorized.")
                return
            if not self.trigger_scan_cb:
                await message.answer("⚠ Scheduler callback not bound.")
                return
            await message.answer("🔍 Starting immediate Poland job scan across companies & boards...")
            asyncio.create_task(self._run_scan_and_report(message))

        @r.message(Command("seed"))
        async def cmd_seed(message: Message) -> None:
            if not self._is_admin(message.from_user.id if message.from_user else None):
                await message.answer("⛔ Unauthorized.")
                return
            if not self.trigger_seed_cb:
                await message.answer("⚠ Seeder callback not bound.")
                return
            await message.answer("🌱 Running automated Poland company seeder & ATS prober...")
            asyncio.create_task(self._run_seed_and_report(message))

        @r.message(Command("topics"))
        async def cmd_topics(message: Message) -> None:
            if not self._is_admin(message.from_user.id if message.from_user else None):
                await message.answer("⛔ Unauthorized.")
                return
            topics = await self.ensure_topics()
            if topics:
                lines = "\n".join(f"• <code>{k}</code> → thread <code>{v}</code>" for k, v in topics.items())
                await message.answer(f"✅ Forum Topics ready:\n{lines}")
            else:
                await message.answer("ℹ️ Forum Topics not created (ensure chat is a Supergroup with Topics enabled).")

    async def _run_scan_and_report(self, message: Message) -> None:
        try:
            summary = await self.trigger_scan_cb()  # type: ignore[misc]
            await message.answer(
                "✅ <b>Manual Scan Completed</b>\n"
                f"• Companies Checked: <b>{summary.get('companies_checked', 0)}</b>\n"
                f"• Discovered: <b>{summary.get('jobs_discovered', 0)}</b>\n"
                f"• Matched: <b>{summary.get('jobs_matched', 0)}</b>\n"
                f"• Alerts Sent: <b>{summary.get('jobs_notified', 0)}</b>"
            )
        except Exception as exc:
            await message.answer(f"❌ Scan failed: <code>{html.escape(str(exc))}</code>")

    async def _run_seed_and_report(self, message: Message) -> None:
        try:
            summary = await self.trigger_seed_cb()  # type: ignore[misc]
            await message.answer(
                "✅ <b>Company Seeder Completed</b>\n"
                f"• Baseline: <b>{summary.get('baseline_upserted', 0)}</b>\n"
                f"• Boards Discovered: <b>{summary.get('boards_upserted', 0)}</b>\n"
                f"• ATS Probed: <b>{summary.get('ats_probed', 0)}</b>\n"
                f"• Total Active Companies: <b>{summary.get('total_active_companies', 0)}</b>"
            )
        except Exception as exc:
            await message.answer(f"❌ Seeder failed: <code>{html.escape(str(exc))}</code>")

    async def _render_filters_ui(self) -> tuple[str, InlineKeyboardMarkup]:
        f = await self.db.get_all_filters()
        inc = ", ".join(f.get("include_keywords") or []) or "None"
        exc = ", ".join(f.get("exclude_keywords") or []) or "None"
        text = (
            "⚙️ <b>Interactive Filter Settings</b>\n\n"
            f"🎯 Min CV Match: <b>{f.get('min_cv_score', 25.0)}%</b>\n"
            f"🌍 Remote Only: <b>{'ON' if f.get('remote_only') else 'OFF'}</b>\n"
            f"🇵🇱 Block Polish-Required: <b>{'ON' if f.get('block_polish_required', True) else 'OFF'}</b>\n"
            f"🇬🇧 English Only: <b>{'ON' if f.get('english_only', True) else 'OFF'}</b>\n"
            f"🔔 Alerts Status: <b>{'PAUSED' if f.get('alerts_paused') else 'ACTIVE'}</b>\n"
            f"➕ Include Keywords: <code>{html.escape(inc)}</code>\n"
            f"➖ Exclude Keywords: <code>{html.escape(exc)}</code>"
        )
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(text="0%", callback_data="flt:score:0"),
                    InlineKeyboardButton(text="25%", callback_data="flt:score:25"),
                    InlineKeyboardButton(text="40%", callback_data="flt:score:40"),
                    InlineKeyboardButton(text="60%", callback_data="flt:score:60"),
                    InlineKeyboardButton(text="75%", callback_data="flt:score:75"),
                ],
                [
                    InlineKeyboardButton(
                        text=f"Remote Only: {'✅' if f.get('remote_only') else '❌'}",
                        callback_data="flt:toggle_remote",
                    ),
                    InlineKeyboardButton(
                        text=f"No Polish Req: {'✅' if f.get('block_polish_required', True) else '❌'}",
                        callback_data="flt:toggle_pl_req",
                    ),
                ],
                [
                    InlineKeyboardButton(
                        text=f"English Only: {'✅' if f.get('english_only', True) else '❌'}",
                        callback_data="flt:toggle_en",
                    ),
                    InlineKeyboardButton(
                        text=f"Alerts: {'⏸ Paused' if f.get('alerts_paused') else '▶️ Active'}",
                        callback_data="flt:toggle_pause",
                    ),
                ],
                [
                    InlineKeyboardButton(text="➕ Set Include KWs", callback_data="flt:set_include"),
                    InlineKeyboardButton(text="➖ Set Exclude KWs", callback_data="flt:set_exclude"),
                ],
            ]
        )
        return text, kb

    async def _render_blacklist_ui(self) -> tuple[str, InlineKeyboardMarkup]:
        rules = await self.db.list_blacklist_rules(active_only=True)
        lines = []
        del_buttons: List[List[InlineKeyboardButton]] = []
        for rule in rules[:12]:
            rx = " [regex]" if rule.get("is_regex") else ""
            lines.append(
                f"• #{rule['id']} [<code>{html.escape(rule['rule_type'])}</code>{rx}] "
                f"<code>{html.escape(rule['pattern'])}</code>"
            )
            del_buttons.append(
                [
                    InlineKeyboardButton(
                        text=f"🗑 Remove #{rule['id']}: {str(rule['pattern'])[:22]}",
                        callback_data=f"bl:del:{rule['id']}",
                    )
                ]
            )
        body = "\n".join(lines) if lines else "No active blacklist rules."
        text = f"🚫 <b>Blacklist Rules ({len(rules)} active)</b>\n\n{body}"
        add_rows = [
            [
                InlineKeyboardButton(text="➕ Ban Company", callback_data="bl:add:company"),
                InlineKeyboardButton(text="➕ Ban Keyword", callback_data="bl:add:keyword"),
            ],
            [
                InlineKeyboardButton(text="➕ Ban Title", callback_data="bl:add:title"),
                InlineKeyboardButton(text="➕ Title Regex", callback_data="bl:add:title_regex"),
            ],
        ]
        return text, InlineKeyboardMarkup(inline_keyboard=add_rows + del_buttons)

    async def start_polling(self) -> None:
        """Start aiogram polling loop if bot token is configured."""
        if not self.bot:
            logger.warning("TELEGRAM_BOT_TOKEN not configured; Telegram bot polling disabled.")
            return
        await self.ensure_topics()
        logger.info("Starting Telegram bot polling...")
        await self.dp.start_polling(self.bot, handle_signals=False)

    async def stop(self) -> None:
        if self.bot:
            try:
                await self.dp.stop_polling()
            except Exception:
                pass
            await self.bot.session.close()
