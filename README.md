# AI-Driven Job Hunter

Personal **single-user** job-hunting pipeline built for simplicity, low operating cost, and minimal infrastructure. It collects vacancies from RSS feeds and IMAP alert emails, filters out obvious noise deterministically, scores remaining matches against a single candidate profile with Gemini, and pushes high-score alerts to Telegram.

> **Status:** Core batch worker pipeline is working end-to-end (Phases 0–4). PostgreSQL DB integration tests, web CRUD/API endpoints, and Telegram webhook callback handling (`Applied` / `Skip`) are not built yet.

## What's Working

- **Ingestion:** `dou.ua` and `djinni.co` RSS feeds + IMAP inbox parsing for LinkedIn, Work.ua, and Robota.ua email alerts.
- **Dedup & Prefilter:** Canonical URL + hash deduplication (`90`-day window) and rule-based pre-filtering before any LLM call.
- **AI Scoring:** Batch Gemini scoring (`BatchResponse` structured output) with few-shot calibration examples, `tenacity` retries, and support for either Vertex AI (ADC / GitHub Actions OIDC) or Gemini API key.
- **Telegram Alerts:** Formatted HTML cards (`4096`-char safe) with direct vacancy links and `Applied` / `Skip` inline buttons, `429 retry_after` handling, and a `24h` scoring window so lowering the threshold later doesn't spam old vacancies.
- **Scheduled Worker:** GitHub Actions cron + manual `workflow_dispatch` (`no_mark_seen` option) gated by `WORKER_CRON_ENABLED` so scheduled runs stay off until explicitly enabled.

## Tech Stack

- **Python 3.12**, `uv`, `ruff`, `mypy` (`strict`), `pytest`, `semgrep`
- **Database:** PostgreSQL (local Docker or Supabase), SQLAlchemy 2.0 (async), `asyncpg`, Alembic
- **Integrations:** `google-genai` (Gemini API / Vertex AI), Telegram Bot API, `httpx`, `imaplib`

## Project Structure

```text
src/job_hunter/
├── ai/             # Gemini scorer, prompts, structured output schemas
├── core/           # pydantic-settings config, logging, retry helpers
├── db/             # Async session, ORM models, repositories, seed
├── notifications/  # Telegram HTML formatter & alert sender
├── schemas/        # Normalized RawVacancy schema
├── services/       # PipelineService, Prefilter, VacancyService
├── sources/        # DOU/Djinni RSS + IMAP email parsers
├── web/            # Planned CRUD API & Telegram webhook (stubbed)
└── worker/         # CLI entrypoint (`python -m job_hunter.worker`)
```

## Local Setup & Run

```bash
cp .env.example .env
# Fill DB_URL, IMAP_*, Telegram credentials, and either Vertex AI (GCP_PROJECT + USE_VERTEXAI=true) or API_KEY

uv sync --dev
docker compose up -d              # or point DB_URL directly to Supabase PostgreSQL
uv run alembic upgrade head
uv run python -m job_hunter.db.seed
```

Run one worker cycle locally without marking IMAP messages as `\Seen`:

```bash
uv run python -m job_hunter.worker --no-mark-seen
```

## Checks

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv run pytest
semgrep scan --config p/python --config p/security-audit --config p/secrets --error --metrics=off .
```
