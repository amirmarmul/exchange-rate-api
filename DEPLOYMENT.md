# Production Deployment & Operations Guide

Everything you need to know to run and operate the Exchange Rate API in
production.

## 🌐 Live

- **Base URL:** https://exchange-rate-api-amir-marmuls-projects-ecacadbf.vercel.app
- **API root:** `/api/v1/`
- **Interactive docs:** `/swagger/` · `/redoc/`
- **Admin:** `/admin/`

## Architecture

The production stack is **serverless** and runs entirely on free tiers:

```
        GitHub push to `master`
                 │  (auto-deploy)
                 ▼
        ┌──────────────────┐
        │  Vercel Function │   Django (config.wsgi) as a serverless function
        │  (Fluid compute) │   — HTTPS + custom domain automatic
        └────────┬─────────┘
                 │
        ┌────────┴──────────────┐
        ▼                       ▼
  ┌───────────┐          ┌────────────┐
  │   Neon    │          │  Upstash   │
  │ Postgres  │          │   Redis    │   cache + rate-limit counters
  └───────────┘          └────────────┘
```

| Layer | Provider | Free tier |
|-------|----------|-----------|
| Compute / hosting | **Vercel** (Hobby) | 100 GB bandwidth, 1M invocations/mo. *Non-commercial* |
| Database | **Neon** Postgres | 0.5 GB, 100 CU-h/mo, no expiry |
| Cache / throttle store | **Upstash** Redis | 256 MB, 500k commands/mo |
| Email (transactional) | **Mailtrap** (Sandbox) | See [Email](#email) |

> **Important — Vercel is serverless, not Docker.** Vercel *ignores* the
> `Dockerfile` / `docker-compose.yml` / `entrypoint.sh` in this repo (those are
> for local dev only). It runs `config/wsgi.py` as a function. That has three
> consequences baked into the config: (1) the DB and cache **must** be external
> (sqlite can't persist on serverless), (2) migrations run in the **build step**
> not on container start, and (3) background work runs via **Vercel Cron**, not a
> worker process.

## Deploy flow

Deployment is automatic: **push to `master` → Vercel builds & deploys.** The
build is driven by `buildCommand` in `vercel.json`:

```
pip install -r requirements.txt
  && python manage.py collectstatic --noinput
  && DATABASE_URL=${DATABASE_URL_UNPOOLED:-$DATABASE_URL} python manage.py migrate --noinput
  && python manage.py ensure_admin
```

So every deploy: installs deps → collects static → **runs migrations** → ensures
the admin user exists. All steps are idempotent and safe to run on every deploy.

## Environment variables

Set in **Vercel → Settings → Environment Variables** (Production):

| Variable | Required | Purpose |
|----------|----------|---------|
| `SECRET_KEY` | ✅ | Django cryptographic signing key (use a fresh strong value) |
| `DEBUG` | ✅ | `False` in production |
| `ALLOWED_HOSTS` | ✅ | `.vercel.app` (+ any custom domain) |
| `DATABASE_URL` | ✅ | Neon **pooled** connection string (`...-pooler...`, `?sslmode=require`) — used at runtime |
| `DATABASE_URL_UNPOOLED` | optional | Neon **direct** (non-pooled) string; used only by the build's `migrate` step. Falls back to `DATABASE_URL` if unset (pooled migrate works too). |
| `REDIS_URL` | ✅ | Upstash Redis URL (`rediss://...`) — cache + throttling |
| `CRON_SECRET` | ✅ | Shared secret protecting the snapshot cron endpoint |
| `EMAIL_HOST` | ✅ (for email) | SMTP host. When unset, email falls back to console (logs only) |
| `EMAIL_PORT` | optional | Default `587` |
| `EMAIL_USE_TLS` | optional | Default `True` |
| `EMAIL_HOST_USER` / `EMAIL_HOST_PASSWORD` | ✅ (for email) | SMTP credentials |
| `DEFAULT_FROM_EMAIL` | recommended | From address on outgoing mail |
| `ADMIN_EMAIL` / `ADMIN_PASSWORD` | bootstrap only | Create the first superuser (see [Admin](#admin)). Remove `ADMIN_PASSWORD` after first success. |

> **After changing any env var you must Redeploy** — Vercel only picks up env
> changes on a new build (Deployments → ⋯ → Redeploy).

## Database (Neon Postgres)

- Runtime uses the **pooled** connection (`DATABASE_URL`); `CONN_MAX_AGE=0` is set
  deliberately — on serverless every invocation is a fresh process, so persistent
  connections would just exhaust Neon's connection limit. Pooling is handled by
  Neon's pooler, not Django.
- Migrations run automatically in the build. To run one manually against prod,
  pull the env locally (`vercel env pull`) and `python manage.py migrate`.

## Cache & rate limiting (Upstash Redis)

- Backs both the 1-hour rates cache and the DRF throttle counters.
- **Tiers:** guest **10 req/hr** (no key) · Starter **100 req/hr** (with
  `X-API-Key`). Exceeding a tier returns `429`.

## Cron (daily rate snapshots)

- `vercel.json` registers a **daily** cron (00:00 UTC) that hits
  `POST /api/v1/internal/capture-snapshot/` with `Authorization: Bearer <CRON_SECRET>`.
- This persists one `RateSnapshot` per currency per day, which powers
  `GET /api/v1/rates/history/`. History stays empty until the first capture runs.
- **Run it manually** (e.g. to seed history today):
  ```bash
  curl -X POST "$BASE_URL/api/v1/internal/capture-snapshot/" \
       -H "Authorization: Bearer $CRON_SECRET"
  ```
- Note: Vercel **Hobby** crons run at most **once per day** — which matches this
  daily job.

## Email

Currently wired to **Mailtrap Sandbox** (`sandbox.smtp.mailtrap.io`): verification
/ magic-link emails are **captured in the Mailtrap virtual inbox, not delivered to
real users.** Good for testing the flow.

**To deliver to real users:** switch to Mailtrap **Email Sending**
(`live.smtp.mailtrap.io`), which requires verifying a sending **domain** (SPF/DKIM
DNS records). Then update `EMAIL_HOST` + credentials + `DEFAULT_FROM_EMAIL` (an
address at the verified domain) and redeploy.

Email is sent synchronously inside the register/login request — fine for MVP
volume (well under Vercel's 60s function limit). If latency becomes an issue,
switch to an API email backend (e.g. `django-anymail`).

## Admin

The first superuser is bootstrapped by the idempotent `ensure_admin` management
command (run in the build), driven by `ADMIN_EMAIL` / `ADMIN_PASSWORD`.

- Log in at `/admin/` using the **email as the username**.
- The command **never resets an existing user's password**, so changing the
  password via `/admin/` survives future deploys.
- **After the admin exists, remove `ADMIN_PASSWORD`** from Vercel env (the hashed
  password is safe in the DB; the command no-ops without the env var). No redeploy
  required.

## Common operations

| Task | How |
|------|-----|
| Deploy a change | Merge to `master` → auto-deploys |
| Change an env var | Update in Vercel → **Redeploy** |
| Run a new migration | Auto-runs on next deploy (build step) |
| Seed history now | `curl` the capture endpoint (see [Cron](#cron-daily-rate-snapshots)) |
| Read runtime logs | Vercel → the deployment → **Runtime Logs** |
| Make the API public | Vercel → Settings → **Deployment Protection → Vercel Authentication → off** for Production |

## Gotchas (learned in this deployment)

- **Deployment Protection / Vercel Authentication** blocks the public API (302 →
  `vercel.com/sso-api`) until disabled for Production.
- **Migrations must be in the build** — Vercel never runs the Docker entrypoint,
  so a provisioned-but-unmigrated Neon returns 500 on any DB endpoint.
- **sqlite is impossible** on Vercel (ephemeral filesystem) — external Postgres
  only.
- Vercel Hobby is **non-commercial**; monitor invocation/CU usage as traffic grows.

---

## Local development

The Docker path still works for local dev (uses sqlite + a local Redis container):

```bash
docker-compose up --build          # API at http://localhost:8000/api/v1/
# or without Docker:
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```

Tests run in CI (GitHub Actions, Python 3.11 + Redis service) on every push/PR:

```bash
python manage.py test accounts rates
```

(Explicit app labels, not a bare `manage.py test` — Django's test runner
otherwise also tries to discover `mcp_server/tests/`, which is pytest-based
and has nothing to do with Django; see the MCP Server section of README.md.)
