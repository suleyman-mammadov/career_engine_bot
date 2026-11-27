# 🇵🇱 Poland Job Hunter Pro — System Architecture & Mechanics Guide

> **High-Concurrency Asynchronous Job Discovery, Multi-Stage NLP/CV Filtering, Cascading Google X-Ray Referral Discovery, and Human-Paced Local Chrome CDP Outreach.**

**Poland Job Hunter Pro** is a production-grade Python automation platform engineered to continuously monitor thousands of company career portals and Polish/international job boards, score matched positions against a candidate's CV, identify warm referral contacts across five prioritized diaspora/peer tiers, and execute human-paced LinkedIn outreach—all while maintaining strict architectural isolation to protect account integrity.

<img src="docs/architecture-3d.svg" width="100%"/>


## Table of Contents

1. [High-Level System Architecture](#1-high-level-system-architecture)

2. [End-to-End Data Lifecycle](#2-end-to-end-data-lifecycle)

3. [Deep-Dive Module-by-Module Technical Breakdown](#3-deep-dive-module-by-module-technical-breakdown)

4. [Database Schema & Outreach State Machine](#4-database-schema--outreach-state-machine)

5. [Local Pro Admin Panel vs. Telegram Mode](#5-local-pro-admin-panel-vs-telegram-mode)

6. [Anti-Ban, Rate-Limiting & Security Safeguards Matrix](#6-anti-ban-rate-limiting--security-safeguards-matrix)

7. [Operational Runbook](#7-operational-runbook)

## 1. High-Level System Architecture

The platform is deliberately split into **two independent OS processes** coordinated through a single **SQLite database operating in Write-Ahead Logging (`WAL`) mode**:

1. **Process 1 — Core Async Engine (`main.py`):** Runs concurrently inside a single Python `asyncio` event loop hosting **Uvicorn (`FastAPI`)**, **`JobScheduler`**, and the **`aiogram 3` bot (`TelegramBotManager`)**. If `TELEGRAM_BOT_TOKEN` is left empty, Process 1 automatically boots in **Local Web Admin Mode** with full scraping, CV matching, referral discovery, and web dashboard functionality intact.

2. **Process 2 — Local Anti-Ban Outreach Worker (`outreach_worker.py`):** Runs locally on Windows and attaches via **Playwright Chrome DevTools Protocol (`CDP` at `http://localhost:9222`)** to a real, already-authenticated Google Chrome profile launched via `start_chrome_debug.bat`.

### 3D Animated Isometric Architecture

### End-to-End Component Flowchart

```
%%{init: {'theme': 'dark', 'themeVariables': { 'primaryColor': '#1e293b', 'primaryTextColor': '#f8fafc', 'primaryBorderColor': '#38bdf8', 'lineColor': '#64748b', 'secondaryColor': '#0f172a', 'tertiaryColor': '#1e1b4b'}}}%%
flowchart TD
    subgraph EXT["🌐 External Data & Search Layer"]
        ATS["9 ATS Platforms<br/>(Greenhouse, Lever, SmartRecruiters,<br/>Ashby, Workday, Teamtailor,<br/>Traffit, eRecruiter, Recruitee)"]
        BOARDS["7 Job Boards<br/>(LinkedIn Guest, Indeed PL,<br/>Just Join IT, No Fluff Jobs,<br/>Pracuj.pl, TheProtocol, Bulldogjob)"]
        GENERIC["Generic Career Pages<br/>(Schema.org JSON-LD & Sitemaps)"]
        SERPER["Serper.dev Google X-Ray API<br/>(site:linkedin.com/in/)"]
    end

    subgraph PROC1["⚡ Process 1: Core Async Engine (main.py)"]
        SEEDER["company_seeder.py<br/>CompanySeeder"]
        HTTP["scrapers/base.py<br/>AsyncHttpClient (curl_cffi chrome124)<br/>Semaphore(60) + ProxyRotator"]
        SCHED["scheduler.py<br/>JobScheduler (12m + 90s Jitter)"]
        DEDUP["Deduplication<br/>SHA-256 Job Hash +<br/>7-Day Canonical Key"]
        BL["blacklist_engine.py<br/>Poland Relevance + LangDetect +<br/>Mandatory Polish Regex + DB Rules"]
        CV["cv_matcher.py<br/>CVMatcher (0–100% Weighted Score)"]
        REF["referral_finder.py<br/>ReferralFinder (5 Cascading Tiers +<br/>Greeting Spintax)"]
        WEB["webapp.py & admin_panel.py<br/>FastAPI (/admin & /webapp/job/{id})"]
        TG["telegram_bot.py<br/>aiogram 3 (Optional Forum Topics)"]
    end

    subgraph DB["🗄️ Shared Persistence Layer"]
        SQLITE[("SQLite WAL Database<br/>(jobs.db • busy_timeout=15000)<br/>companies | jobs | blacklist_rules<br/>user_filters | saved_filters | referral_targets")]
    end

    subgraph PROC2["🛡️ Process 2: Local Outreach Worker (Windows)"]
        WORKER["outreach_worker.py<br/>Warsaw Hours (09:30–18:30 Mon–Fri)<br/>24h Caps (15 Connects / 25 DMs)"]
        CDP["Playwright CDP Bridge<br/>(http://localhost:9222)"]
        CHROME["Real Google Chrome Session<br/>(start_chrome_debug.bat)"]
    end

    SEEDER -->|"Probe Slugs & Upsert"| SQLITE
    ATS & BOARDS & GENERIC --> HTTP
    HTTP --> SCHED
    SCHED --> DEDUP --> BL --> CV
    CV -->|"Persist Matched Jobs"| SQLITE
    BOARDS -->|"Harvest Discovered Employers"| SQLITE
    SQLITE -->|"Unchecked Matched Jobs"| REF
    REF <-->|"Tier 1 → Tier 5 Queries"| SERPER
    REF -->|"Insert Unique Targets"| SQLITE

    SQLITE <--> WEB
    SQLITE <--> TG
    WEB & TG -->|"Trigger reevaluate_all_jobs()"| SCHED
    WEB & TG -->|"Queue / Skip Referrals"| SQLITE

    SQLITE <-->|"Poll Queued / Connected Targets"| WORKER
    WORKER <--> CDP <--> CHROME
    WORKER -->|"Halt + Security Alert"| TG

```

### Why External Discovery Is Isolated from Local Chrome CDP Outreach

Scraping LinkedIn directly inside an authenticated browser session—or executing automated profile searches via LinkedIn's internal Voyager API—is the fastest way to trigger account restrictions, CAPTCHA challenges, or permanent bans. **Poland Job Hunter Pro** eliminates this vector through strict architectural separation:

* **Zero Authenticated LinkedIn Search Traffic:** Candidate and referral discovery never touches LinkedIn's servers directly. Instead, `referral_finder.py` queries Google's public index via `https://google.serper.dev/search` using targeted `site:linkedin.com/in/` X-Ray dorks.

* **Single-Purpose Human-Paced Browser Automation:** The authenticated Chrome session (`start_chrome_debug.bat`) is *only* used by `outreach_worker.py` to visit specific pre-qualified profile URLs at human intervals (`65–210s` pacing), scroll naturally, send blank connection notes, and deliver follow-up messages after connection acceptance.

* **Crash & Rate-Limit Containment:** If `outreach_worker.py` encounters a LinkedIn CAPTCHA, auth wall, or weekly invitation cap, its security sentinel halts Process 2 immediately and dispatches an urgent alert while Process 1 continues discovering jobs uninterrupted.

## 2. End-to-End Data Lifecycle

Every job posting and its corresponding referral pipeline pass through **8 deterministic stages**:

### Stage 1: Company Discovery & Seeding (`company_seeder.py`)

* On startup or via CLI/UI trigger, `CompanySeeder` upserts `BASELINE_POLAND_COMPANIES`, harvests employer names and ATS links discovered during Polish job board scrapes, and generates candidate slugs (`generate_candidate_slugs`) to probe public ATS endpoints (`_probe_slugs`) for active Poland or Remote roles.

### Stage 2: Concurrent Ingestion (`scheduler.py` & `scrapers/`)

* Every `POLL_INTERVAL_MINUTES` (default `12` minutes) plus randomized jitter up to `POLL_JITTER_SECONDS` (`90` seconds), `JobScheduler.run_once()` dispatches concurrent fetch tasks across all active companies in `companies` and all 7 job boards using `AsyncHttpClient` (`curl_cffi` `chrome124` TLS impersonation, bounded by `asyncio.Semaphore(60)`).

* Raw HTML descriptions are stripped into clean, structured plain text via `html_to_clean_text`, and timestamps are standardized to UTC via `normalize_published_at`.

### Stage 3: Two-Layer Deduplication (`database.py`)

1. **Exact Posting Hash (`compute_job_hash`):** Computes a SHA-256 digest of the normalized `(company_name + job_title + canonical_url)` to drop identical re-scrapes immediately.

2. **Cross-Board Canonical Deduplication (`compute_canonical_key`):** Computes a normalized `(company + role)` key over a **7-day rolling window** so the same job posted simultaneously on a company's Greenhouse portal, LinkedIn, and Just Join IT is not duplicated as spam.

### Stage 4: Relevance, Language & Blacklist Evaluation (`blacklist_engine.py`)

Each unique job passes through four sequential gates:

1. **Poland Relevance (`check_poland_relevance`):** Verifies the location matches Polish cities (`Warsaw`/`Warszawa`, `Kraków`/`Krakow`, `Wrocław`, `Gdańsk`, `Poznań`, `Katowice`, `Łódź`, etc.) or `Remote Poland` / `Remote EU` / `Remote EMEA`.

2. **Language Detection (`detect_language`):** Uses fast character/stopword heuristics paired with `langdetect` to ensure the posting is written in English (rejecting Polish-only, German, or French postings).

3. **Mandatory Polish Requirement Filter (`requires_polish_language`):** Evaluates English job descriptions against compiled regex patterns that **block** mandatory Polish phrases (e.g., *"fluent Polish required"*, *"Polish C1/B2 mandatory"*, *"język polski wymagany"*) while **sparing** optional phrases (e.g., *"Polish is a nice to have"*, *"Polish language is a plus"*).

4. **Dynamic DB Blacklist Rules (`blacklist_rules`):** Evaluates user-defined substring and regex bans against company names, titles, and descriptions.

### Stage 5: Weighted CV Scoring (`cv_matcher.py`)

* `CVMatcher.score_job()` compares extracted job requirements against the candidate's parsed CV (`.pdf`, `.txt`, `.md`, `.json`, or `CV_SKILLS`), normalizing aliases through `SKILL_SYNONYMS` (e.g., `k8s` $\rightarrow$ `kubernetes`, `postgres` $\rightarrow$ `postgresql`) and matching target roles/seniority levels to assign a weighted **`0–100%` match score**.

### Stage 6: Persistence & Multi-Channel Delivery (`database.py`, `admin_panel.py`, `telegram_bot.py`)

* Jobs are saved to the `jobs` table (`scrape_runs` records run metrics).

* Jobs exceeding the active filter thresholds become immediately visible in the **Pro Web Admin Panel** (`/admin/jobs`) and, when `TELEGRAM_BOT_TOKEN` is configured, are routed to their corresponding **Telegram Supergroup Forum Topic** (`telegram_topics`) with a Mini App copy button (`/webapp/job/{job_id}`).

### Stage 7: 5-Tier Cascading Referral Discovery (`referral_finder.py`)

* Decoupled from Telegram via the `jobs.referral_checked_at` timestamp, `ReferralFinder` inspects matched jobs and executes Google X-Ray searches via `https://google.serper.dev/search` across **5 cascading priority tiers**:

  * **Tier 1 (`AZ`):** Azerbaijani professionals at the target company in Poland/EU.

  * **Tier 2 (`TR`):** Turkish professionals at the target company.

  * **Tier 3 (`UZ/KZ`):** Uzbek and Kazakh professionals at the target company.

  * **Tier 4 (`CIS`):** Broader CIS diaspora professionals at the target company.

  * **Tier 5 (`Peer`):** Relevant engineering/domain peers or recruiters at the company in Poland.

* **Short-Circuit Efficiency:** As soon as **`>= 3` unique new profiles** are discovered, lower tiers are skipped to conserve Serper API credits (hard-capped at **5 targets per job**). Every profile is checked against `referral_targets.linkedin_url` (`UNIQUE`) across all historical runs and paired with a personalized DM drafted using greeting spintax + `CANDIDATE_PITCH`.

### Stage 8: Human-Paced Chrome CDP Outreach (`outreach_worker.py`)

* Once a referral target is approved (`status = 'queued'`) via the Web Admin Panel or Telegram (`ref_queue:{job_id}`), Process 2 picks it up during active Warsaw business hours (`Mon–Fri 09:30–18:30 Europe/Warsaw`), visits the profile in real Chrome via CDP, sends a **blank connection request** (`Send without a note`), monitors acceptance, and delivers the personalized follow-up DM (`dm_sent`).

## 3. Deep-Dive Module-by-Module Technical Breakdown

### Configuration & Runtime Settings (`config.py` & `.env.example`)

* Built on **Pydantic `BaseSettings`**, validating environment variables at boot time and exposing typed configuration across both processes:

  * **Concurrency & Scheduling:** `CONCURRENCY_LIMIT=60`, `POLL_INTERVAL_MINUTES=12`, `POLL_JITTER_SECONDS=90`, and proxy pool rotation lists.

  * **Candidate & Search Keys:** `CV_SKILLS`, CV file paths, `SERPER_API_KEY`, and `CANDIDATE_PITCH`.

  * **Outreach Guardrails:** `CDP_URL=http://localhost:9222`, `MAX_DAILY_CONNECTS=15`, and `MAX_DAILY_DMS=25`.

### Asynchronous Persistence Layer (`database.py`)

* Wraps `aiosqlite` with connection initialization hooks executing:

  ```
  PRAGMA journal_mode=WAL;
  PRAGMA synchronous=NORMAL;
  PRAGMA busy_timeout=15000;
  
  ```

* Provides atomic async helpers for upserting companies, computing `compute_job_hash` (SHA-256) and `compute_canonical_key` (7-day cross-board window), storing scrape telemetry, and managing referral state transitions without write-lock contention between `main.py` and `outreach_worker.py`.

### Automated Company Seeder (`company_seeder.py`)

* **`CompanySeeder` class:**

  * Seeds `BASELINE_POLAND_COMPANIES` on initial setup.

  * Extracts newly encountered company names and embedded ATS career URLs harvested by `scrapers/job_boards.py`.

  * Runs `generate_candidate_slugs()` (normalizing legal suffixes like `Sp. z o.o.`, `S.A.`, `Poland`, `Tech`) and `_probe_slugs()` concurrently against public ATS JSON endpoints, registering only companies with verified active Poland/Remote openings.

  * Supports bulk onboarding via `--import-file` (`.csv` or `.json`).

### Transport, TLS Impersonation & Scraper Suite (`scrapers/`)

* **`scrapers/base.py` (`AsyncHttpClient` & `ProxyRotator`):**

  * Uses `curl_cffi.requests.AsyncSession(impersonate="chrome124")` so TLS ClientHello handshakes, cipher suites, and HTTP/2 frame fingerprints match a genuine Chrome 124 browser—bypassing TLS-level WAF blocks without headless browser overhead.

  * Enforces global concurrency via `asyncio.Semaphore(CONCURRENCY_LIMIT)` and per-domain spacing to prevent target rate-limiting.

  * `ProxyRotator` tracks proxy health and places failing endpoints into timed cooldowns while retrying transient `429`/`5xx` responses with exponential backoff + jitter.

  * Includes `html_to_clean_text()` (preserving bullet points and paragraph breaks) and `normalize_published_at()`.

* **`scrapers/ats_scrapers.py`:**

  * Native JSON/API parsers for **9 ATS platforms**: **Greenhouse**, **Lever**, **SmartRecruiters**, **Ashby**, **Workday (CXS JSON API)**, **Teamtailor**, **Traffit**, **eRecruiter**, and **Recruitee**, plus `detect_ats_from_url()` to automatically classify arbitrary career URLs.

* **`scrapers/job_boards.py`:**

  * Dedicated scrapers for **7 job boards**: **LinkedIn Guest API**, **Indeed PL**, **Just Join IT**, **No Fluff Jobs**, **Pracuj.pl**, **TheProtocol.it**, and **Bulldogjob**. Discovered employer names and external apply URLs are fed back into `companies` for future direct ATS monitoring.

* **`scrapers/generic_career.py`:**

  * Fallback crawler for custom corporate career portals: scans pages for embedded ATS iframes/links, parses structured **Schema.org `JobPosting` JSON-LD** blocks, and traverses `sitemap.xml` career routes.

### Filtering & CV Scoring Engines (`blacklist_engine.py` & `cv_matcher.py`)

* **`BlacklistEngine` (`blacklist_engine.py`):**

  * `check_poland_relevance()`: Matches Polish metropolitan regions and remote EU/EMEA/Poland indicators.

  * `detect_language()`: Combines rapid diacritic/stopword heuristics with `langdetect` classification.

  * `requires_polish_language()`: Applies precision regexes to block mandatory Polish requirements while allowing optional/bonus mentions.

  * Evaluates live substring and regex rules loaded from `blacklist_rules`.

* **`CVMatcher` (`cv_matcher.py`):**

  * Parses `.pdf`, `.txt`, `.md`, `.json`, and `CV_SKILLS`.

  * Canonicalizes technical terms via `SKILL_SYNONYMS`, infers target seniority/role alignment, and outputs a deterministic `0–100%` `score_job` score alongside matched skill highlights.

### Cascading X-Ray Referral Engine (`referral_finder.py`)

* **`ReferralFinder`:**

  * Queries `https://google.serper.dev/search` asynchronously using `httpx.AsyncClient`.

  * Iterates sequentially through **Tier 1 (AZ)** $\rightarrow$ **Tier 2 (TR)** $\rightarrow$ **Tier 3 (UZ/KZ)** $\rightarrow$ **Tier 4 (CIS)** $\rightarrow$ **Tier 5 (Peer)**, halting immediately once `>= 3` new unique profiles are found (up to a maximum of 5 per job).

  * Deduplicates globally via `linkedin_url UNIQUE` so the same person is never messaged twice across different job alerts.

  * Renders personalized outreach messages combining randomized greeting spintax with `CANDIDATE_PITCH` and job-specific context.

### Orchestration, Interfaces & Local Outreach (`scheduler.py`, `telegram_bot.py`, `webapp.py`, `admin_panel.py`, `outreach_worker.py`)

* **`JobScheduler` (`scheduler.py`):** Coordinates `run_once()` cycles, decoupled referral lookups (`referral_checked_at`), and `reevaluate_all_jobs()` whenever filters, blacklists, or CV profiles are updated.

* **`TelegramBotManager` (`telegram_bot.py`):** `aiogram 3` controller supporting Forum Topics (`/topics`), rich job cards with Mini App copy buttons, `/filters`, `/blacklist`, `/cv` (live `.pdf`/`.txt` document upload), `/referrals`, `/stats`, `/scan`, `/seed`, and inline `ref_queue:{job_id}` / `ref_skip:{job_id}` callbacks.

* **`webapp.py` & `admin_panel.py`:** FastAPI server providing the 1-click Telegram Mini App clipboard view (`/webapp/job/{job_id}`) and the 5-page **Pro Web Admin Panel** (`/admin`, `/admin/jobs`, `/admin/filters`, `/admin/referrals`, `/admin/companies`) backed by `/api/admin/*` JSON endpoints.

* **`outreach_worker.py` & `start_chrome_debug.bat`:** Attaches to real Chrome over CDP (`:9222`), enforces Warsaw business hours and rolling 24-hour caps, executes human-like reading scrolls (`5–12s`) and keystroke delays (`35–85ms/char`), sends blank invites, follows up 24h+ after connection acceptance, and halts on security walls.

* **`verify_system.py`:** Runs an 8-stage end-to-end diagnostic validating configuration, SQLite WAL pragmas, ATS scrapers, blacklist regexes, CV scoring, referral query generation, FastAPI routes, and optional Telegram connectivity.

## 4. Database Schema & Outreach State Machine

### Why SQLite WAL Mode?

Because `main.py` (Process 1) writes newly discovered jobs and referral targets continuously while `outreach_worker.py` (Process 2) concurrently reads queued targets and updates outreach states, standard SQLite rollback journals would trigger `database is locked` errors. Enabling **`PRAGMA journal_mode=WAL`** allows simultaneous non-blocking reads alongside concurrent writes, while **`PRAGMA busy_timeout=15000`** ensures any brief write contention resolves cleanly within a 15-second window.

### SQLite Table Inventory (`jobs.db`)

| Table Name | Primary Purpose | Key Columns & Constraints | 
| ----- | ----- | ----- | 
| **`companies`** | Registry of all tracked Polish & international employers and their detected ATS endpoints. | `id`, `name`, `ats_type`, `ats_slug`, `careers_url`, `is_active`, `last_scraped_at` | 
| **`jobs`** | All scraped, deduplicated, filtered, and CV-scored job postings. | `id`, `job_hash` (`UNIQUE` SHA-256), `canonical_key` (7-day dedup), `company_id`, `title`, `location`, `description`, `cv_score`, `is_filtered_out`, `referral_checked_at`, `published_at` | 
| **`blacklist_rules`** | Dynamic global and custom substring/regex rules blocking unwanted companies, titles, or keywords. | `id`, `pattern`, `rule_type` (`substring` / `regex`), `target_field`, `is_active` | 
| **`user_filters`** | Currently active global search criteria (keywords, experience level, minimum CV score, max age). | `id`, `keywords`, `experience_levels`, `min_cv_score`, `max_age_hours`, `locations` | 
| **`saved_filters`** | Named filter presets managed via `/admin/filters` that can be toggled active/inactive on demand. | `id`, `name`, `filter_payload` (JSON), `is_active`, `created_at` | 
| **`telegram_topics`** | Maps alert filter profiles to dedicated Telegram Supergroup Forum Topic thread IDs. | `id`, `topic_name`, `message_thread_id`, `filter_id` | 
| **`scrape_runs`** | Execution telemetry and audit logs for every scheduler cycle. | `id`, `started_at`, `finished_at`, `companies_checked`, `jobs_found`, `jobs_matched`, `errors` | 
| **`referral_targets`** | Discovered LinkedIn profiles, outreach state machine status, and generated DM copy. | `id`, `job_id`, `linkedin_url` (`UNIQUE`), `full_name`, `headline`, `tier`, `status`, `dm_text`, `updated_at` | 

### Referral Outreach State Machine (`referral_targets.status`)

```
%%{init: {'theme': 'dark', 'themeVariables': { 'primaryColor': '#1e293b', 'primaryTextColor': '#f8fafc', 'primaryBorderColor': '#34d399', 'lineColor': '#94a3b8'}}}%%
stateDiagram-v2
    [*] --> discovered : ReferralFinder (Serper X-Ray Tier 1–5)

    discovered --> queued : Approved in /admin/referrals<br/>or Telegram [ref_queue:{job_id}]
    discovered --> skipped : Rejected in /admin/referrals<br/>or Telegram [ref_skip:{job_id}]

    queued --> connect_sent : outreach_worker.py visits profile<br/>& clicks Connect ("Send without a note")
    queued --> failed : Profile 404 / Connect button unavailable<br/>(Security wall halts worker globally)

    connect_sent --> connected : Periodic acceptance check detects<br/>1st-degree connection & ≥24h elapsed
    connect_sent --> failed : Invite withdrawn / expired

    connected --> dm_sent : Worker types personalized DM<br/>(35–85ms/char) & sends message
    connected --> failed : Messaging restricted / error

    dm_sent --> [*]
    skipped --> [*]
    failed --> [*]

```

## 5. Local Pro Admin Panel vs. Telegram Mode

**Poland Job Hunter Pro** treats Telegram as an **optional notification and control channel**, not a hard dependency:

* **Running in Local Web Admin Mode:** When `TELEGRAM_BOT_TOKEN` is left empty in `.env`, `main.py` skips starting `TelegramBotManager` without errors while keeping `JobScheduler`, `CVMatcher`, `ReferralFinder`, and `FastAPI` running at 100% capacity.

* **Live Filter Presets & Retroactive Re-Evaluation (`/admin/filters`):**

  * Creating or activating a named preset in `saved_filters` updates `user_filters` and immediately invokes `JobScheduler.reevaluate_all_jobs()`.

  * Instead of waiting for the next scrape cycle, `reevaluate_all_jobs()` re-runs `BlacklistEngine` and `CVMatcher` across existing stored jobs in SQLite, promoting newly matching roles and triggering `ReferralFinder` on any jobs where `referral_checked_at IS NULL`.

* **Full Feature Parity & Extended Control Across 5 Web Pages:**

  * **`/admin` (Command Overview):** Live scrape run metrics, active company counts, 24h outreach quota gauges (`connects` / `DMs`), and one-click manual triggers (`Run Scan Now`, `Seed Companies`).

  * **`/admin/jobs` (Job Explorer):** Searchable, sortable job feed displaying CV match scores, matched skills, source badges, and a full-text **"About This Job"** one-click clipboard modal (mirroring the Telegram Mini App `/webapp/job/{job_id}`).

  * **`/admin/filters` (Filter & Blacklist Studio):** Manage `saved_filters` presets, upload/update CV skills, and add/toggle `blacklist_rules`.

  * **`/admin/referrals` (Referral Queue & CRM):** Inspect discovered Tier 1–5 profiles, preview/edit generated Spintax DM copy, bulk-approve (`discovered` $\rightarrow$ `queued`) or skip targets, and monitor `connect_sent` $\rightarrow$ `connected` $\rightarrow$ `dm_sent` progression.

  * **`/admin/companies` (ATS Registry):** Inspect all seeded companies, filter by ATS provider (`Greenhouse`, `Lever`, `Workday`, etc.), add custom career URLs, or toggle polling status.

## 6. Anti-Ban, Rate-Limiting & Security Safeguards Matrix

| Subsystem | Protection Mechanism | Exact Implementation & Thresholds | Threat Mitigated | 
| ----- | ----- | ----- | ----- | 
| **Scrapers (`scrapers/base.py`)** | **Browser TLS Impersonation** | `curl_cffi.requests.AsyncSession(impersonate="chrome124")` | JA3/JA4 TLS fingerprint blocking by Cloudflare, Akamai, and ATS WAFs | 
| **Scrapers (`scrapers/base.py`)** | **Bounded Concurrency & Domain Spacing** | `asyncio.Semaphore(60)` + per-domain request pacing | Burst-traffic IP bans and socket exhaustion | 
| **Scrapers (`scrapers/base.py`)** | **Proxy Cooldown & Jittered Backoff** | `ProxyRotator` quarantines failing proxies; exponential backoff + random jitter on `429`/`5xx` | Cascading failures from burned proxy IPs | 
| **Scheduler (`scheduler.py`)** | **Randomized Polling Jitter** | `POLL_INTERVAL_MINUTES=12` + `0–90s` (`POLL_JITTER_SECONDS`) random offset | Predictable cron-like traffic signatures | 
| **Profile Discovery (`referral_finder.py`)** | **External Google X-Ray Isolation** | Queries `google.serper.dev/search` (`site:linkedin.com/in/`) with 5-tier short-circuit (`>= 3` hits) | Zero automated search queries hitting LinkedIn servers | 
| **Outreach (`start_chrome_debug.bat`)** | **Real Authenticated Chrome via CDP** | Playwright connects to `http://localhost:9222` on user's genuine Windows Chrome profile | Headless browser (`navigator.webdriver`) and clean-cookie fingerprinting | 
| **Outreach (`outreach_worker.py`)** | **Warsaw Business Hours Window** | Strictly active **Monday–Friday, `09:30–18:30` `Europe/Warsaw`**; sleeps outside window | Off-hours / 24-7 inhuman bot activity flags | 
| **Outreach (`outreach_worker.py`)** | **Rolling 24h Hard Caps** | Queries `referral_targets.updated_at` over last 24h: max **`15` connects** & **`25` DMs** | LinkedIn daily/weekly invitation and messaging thresholds | 
| **Outreach (`outreach_worker.py`)** | **Human Pacing, Scroll & Keystrokes** | **`65–210s`** delay between profiles; **`5–12s`** natural profile scroll; **`35–85ms/char`** typing delay | High-velocity click/paste automation heuristics | 
| **Outreach (`outreach_worker.py`)** | **Blank Connection Invites** | Always clicks **"Send without a note"** (`connect_sent`), sending DM only after acceptance | LinkedIn's strict free-tier personalized note limits & spam filters | 
| **Outreach (`outreach_worker.py`)** | **Security Wall Sentinel** | Immediately halts worker loop + sends high-priority Telegram alert on CAPTCHA, auth wall, or limit banner | Account lockouts from continuing through security challenges | 

## 7. Operational Runbook

### Step 1: Environment Configuration (`.env`)

Copy `.env.example` to `.env` and configure your runtime parameters:

```
cp .env.example .env

```

Key variables to set in `.env`:

* **Core & Scraping:** `CONCURRENCY_LIMIT=60`, `POLL_INTERVAL_MINUTES=12`, `POLL_JITTER_SECONDS=90`, and optional `PROXY_URLS`.

* **CV & Candidate Pitch:** Place your CV file (`cv.pdf` or `cv.txt`) in the project root (or set `CV_SKILLS`) and configure `CANDIDATE_PITCH` for referral DMs.

* **Referral Search:** Set `SERPER_API_KEY` to enable 5-tier Google X-Ray profile discovery.

* **Telegram (Optional):** Set `TELEGRAM_BOT_TOKEN` and `TELEGRAM_SUPERGROUP_ID` (leave blank to run in **Local Web Admin Mode**).

* **Local Outreach Guardrails:** `CDP_URL=http://localhost:9222`, `MAX_DAILY_CONNECTS=15`, `MAX_DAILY_DMS=25`.

### Step 2: Seed Polish & International Companies

Populate the SQLite database with baseline companies and probe active ATS endpoints:

```
python company_seeder.py
# Optional bulk import from custom CSV/JSON:
python company_seeder.py --import-file data/poland_companies.csv

```

### Step 3: Verify All 8 Subsystems

Run the end-to-end diagnostic suite before starting production loops:

```
python verify_system.py

```

Confirm all 8 checks pass (Configuration, SQLite WAL pragmas, ATS scrapers, Blacklist regexes, CV Matcher, Referral X-Ray builder, FastAPI Admin endpoints, and Telegram/Local mode check).

### Step 4: Start Process 1 — Core Async Engine (`main.py`)

Launch the FastAPI server, `JobScheduler`, and optional `TelegramBotManager`:

```
python main.py

```

* Open **`http://localhost:8000/admin`** in your browser to access the **Pro Web Admin Panel**.

* Navigate to **`/admin/filters`** to activate or customize a filter preset and trigger `reevaluate_all_jobs()`.

* Review discovered referral candidates under **`/admin/referrals`** and approve (`Queue`) the contacts you want to reach out to.

### Step 5: Start Process 2 — Local Chrome CDP Outreach (`Windows`)

1. Double-click **`start_chrome_debug.bat`** (or run it from Command Prompt) to launch Google Chrome with `--remote-debugging-port=9222` using a dedicated persistent user profile directory.

2. Log into your LinkedIn account manually inside that Chrome window if not already signed in.

3. In a separate terminal, start the local outreach worker:

   ```
   python outreach_worker.py
   
   ```

4. The worker will automatically observe `Europe/Warsaw` business hours (`Mon–Fri 09:30–18:30`), enforce the `15 connects / 25 DMs` 24-hour rolling limits, process your `queued` referral targets, and deliver follow-up messages once connections are accepted.