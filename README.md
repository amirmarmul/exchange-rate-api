# Exchange Rate API

A production-ready REST API for real-time currency exchange rates. Built with
Django + DRF, deployed serverless on Vercel with Neon Postgres and Upstash Redis.

## 🌐 Live

- **Base URL:** https://exchange-rate-api-amir-marmuls-projects-ecacadbf.vercel.app
- **Interactive docs:** [`/swagger/`](https://exchange-rate-api-amir-marmuls-projects-ecacadbf.vercel.app/swagger/) · `/redoc/`
- **Status page:** [`/status/`](https://exchange-rate-api-amir-marmuls-projects-ecacadbf.vercel.app/status/) — real recorded uptime, not a marketing number
- **Operations & deploy guide:** [DEPLOYMENT.md](DEPLOYMENT.md)

```bash
curl https://exchange-rate-api-amir-marmuls-projects-ecacadbf.vercel.app/api/v1/rates/
```

## Features

✅ **Live Exchange Rates** — 166 currencies (USD + 165 more, the full upstream set — see [Supported Currencies](#supported-currencies))  
✅ **Tiered access** — guest 10 req/hr (no key) · Starter 100 req/hr (with `X-API-Key`)  
✅ **Self-serve accounts** — email registration + verification + magic-link portal  
✅ **Historical / time-series rates** — daily snapshots via `/rates/history/`  
✅ **Currency Conversion** — convert between any supported currencies  
✅ **Caching** — 1-hour TTL with multi-source fetch + hardcoded fallback  
✅ **Health Check** — monitor API + cache status  
✅ **Public status page** — daily-sampled uptime history at `/status/`  
✅ **Auto docs** — OpenAPI/Swagger, self-generated from the code  

## Quick Start

### Local Development (Docker)

```bash
# Clone the project
cd exchange-rate-api

# Build and run
docker-compose up

# API is now running at http://localhost:8000/api/v1/
```

### Without Docker (Manual)

```bash
# Install Python 3.10+
python3 --version

# Create virtual environment
python3 -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt

# Run development server
python3 manage.py runserver

# API is now at http://localhost:8000/api/v1/
```

## API Endpoints

### 1. Get All Exchange Rates

```
GET /api/v1/rates/
```

**Response:**
```json
{
  "base": "USD",
  "timestamp": "2026-08-07T10:00:00Z",
  "rates": {
    "EUR": 0.92,
    "GBP": 0.79,
    "JPY": 147.50,
    "SGD": 1.35,
    "IDR": 16500.00
  },
  "source": "exchangerate-api.com",
  "expires_at": "2026-08-07T11:00:00Z"
}
```

### 2. Get Single Currency Rate

```
GET /api/v1/rates/{currency}/
```

**Example:**
```
GET /api/v1/rates/EUR/
```

**Response:**
```json
{
  "currency": "EUR",
  "updated_at": "2026-08-07T10:00:00Z",
  "rate": {
    "GBP": 0.857,
    "JPY": 182.48,
    "SGD": 1.4764,
    "IDR": 20687.77,
    "USD": 1.1534
  }
}
```

`currency` is the requested base; `rate` gives every other supported
currency (plus USD) relative to that base. Any currency can be used as the
base, including USD itself (`/rates/USD/`).

**Filtering:** pass `?symbols=USD,IDR` to return only a subset of target
currencies (case-insensitive, comma-separated, whitespace tolerated). An
unrecognized currency in `symbols` returns `400`.
```
GET /api/v1/rates/EUR/?symbols=USD,IDR
```
```json
{
  "currency": "EUR",
  "updated_at": "2026-08-07T10:00:00Z",
  "rate": {
    "IDR": 20687.77,
    "USD": 1.1534
  }
}
```

Rates are rounded per FX convention: JPY and IDR (low pip-value currencies)
to 2 decimal places, everything else to 4.

### 3. Convert Currency

```
GET /api/v1/convert/?from=USD&to=EUR&amount=100
```

**Response:**
```json
{
  "from": "USD",
  "to": "EUR",
  "amount": 100,
  "result": 92.00,
  "rate": 0.92,
  "timestamp": "2026-08-07T10:00:00Z"
}
```

### 4. Health Check

```
GET /api/v1/health/
```

**Response:**
```json
{
  "status": "ok",
  "cache_healthy": true,
  "source": "exchangerate-api.com",
  "last_update": "2026-08-07T10:00:00Z",
  "supported_currencies": ["EUR", "GBP", "JPY", "SGD", "IDR", "AUD", "NZD", "HKD", "CNY", "INR", "KRW", "MYR", "THB", "PHP"]
}
```

`status` is `"degraded"` (HTTP 503) whenever `source` is `"fallback"` — i.e.
both the primary and secondary exchange rate APIs are unreachable and the
API is serving hardcoded rates — or when the cache layer itself is
unreachable. `source` reflects where the current rates came from:
`exchangerate-api.com`, `open.er-api.com`, or `fallback`.

### 5. Historical Rates

```
GET /api/v1/rates/history/?base=USD&target=IDR&from=2026-08-01&to=2026-08-10
```

Returns a daily `{date, rate}` time series for `base`→`target` (defaults: base
USD, last 30 days). Populated by a daily snapshot job — see
[DEPLOYMENT.md](DEPLOYMENT.md#cron-daily-rate-snapshots). Validation: unknown
currency, bad date format, `from > to`, or a range over 365 days → `400`; a valid
range with no data yet → `200` with an empty list.

### 6. Rate Fluctuation

```
GET /api/v1/rates/fluctuation/?base=USD&target=IDR&from=2026-08-01&to=2026-08-10
```

Start rate, end rate, absolute change, and percent change for `base`→`target`
over a date range (same defaults/validation as Historical Rates above, since
it's built on the same captured snapshots). A valid range with no data yet
returns `200` with `start_rate`/`end_rate`/`change`/`change_pct` all `null`
rather than an error.

### Accounts

- `POST /api/v1/register/` — register with an email, returns an API key (Starter tier, 7-day trial)
- `GET /api/v1/verify-email/{token}/` — verify your email from the link sent on registration
- `GET|PATCH /api/v1/profile/` — view/update your profile (auth via `X-API-Key`)

## API Documentation

Interactive, self-generated from the DRF serializers/views (no manual sync
needed) via [drf-spectacular](https://drf-spectacular.readthedocs.io/):

- **Swagger UI:** `/swagger/`
- **Redoc:** `/redoc/`
- **Raw OpenAPI 3 schema:** `/api/schema/`
- **Postman collection:** [`postman/exchange-rate-api.postman_collection.json`](postman/exchange-rate-api.postman_collection.json)
  — import into Postman, set the `base_url` variable, and every endpoint is
  ready to run with realistic example params.

Swagger UI/Redoc assets are bundled via `drf-spectacular-sidecar` + whitenoise
(no external CDN dependency).

## MCP Server

[`mcp_server/`](mcp_server/) exposes the API as tools for MCP-compatible
LLM clients (Claude Desktop, Claude Code, etc.) — `get_rates`, `convert`,
`get_history`, `get_fluctuation`. It's a standalone stdio-transport server
your MCP client spawns locally; it proxies each tool call to the deployed
REST API over HTTP, not part of the Vercel deployment, with its own
`mcp_server/requirements.txt`.

**Install:**

```bash
pip install -r mcp_server/requirements.txt
```

**Configure your MCP client** (e.g. Claude Desktop's `claude_desktop_config.json`,
or Claude Code's `.mcp.json`):

```json
{
  "mcpServers": {
    "exchange-rate-api": {
      "command": "python",
      "args": ["/absolute/path/to/exchange-rate-api/mcp_server/server.py"],
      "env": {
        "EXCHANGE_RATE_API_KEY": "your-api-key-here"
      }
    }
  }
}
```

`EXCHANGE_RATE_API_KEY` is optional — omit it to fall back to the guest
rate limit (10/hour) instead of Starter (100/hour). `EXCHANGE_RATE_API_BASE_URL`
is also optional, defaulting to the production deployment; set it to
`http://localhost:8000` to point the server at a local dev instance instead.

Run its tests (separately from `manage.py test` — see
[`.github/workflows/test.yml`](.github/workflows/test.yml)):

```bash
python -m pytest mcp_server/tests/
```

## Supported Currencies

166 currencies — USD plus the other 165 our upstream source returns (the full
set it publishes for free; we don't filter it down). Get the live, definitive
list at any time from `GET /api/v1/rates/` (every key in the response, plus
`USD` itself) or `GET /api/v1/health/`'s `supported_currencies` field — this
README won't drift out of date if the upstream set changes.

Any supported currency can be used as the base (e.g. `/rates/EUR/`), and any
two can be converted directly via `/convert/` — no hub-and-spoke restriction
to USD.

Rates are rounded per FX convention: most pairs to 4 decimal places, but ~19
low-value-per-unit currencies (JPY, IDR, KRW, and the standard ISO 4217
zero-decimal set — CLP, VND, XAF, XOF, etc.) round to 2 instead, since extra
decimals there are noise, not precision.

## Authentication & Rate Limiting

The API is tiered:

| Tier | Auth | Limit |
|------|------|-------|
| **Guest** | none | 10 requests / hour per IP |
| **Starter** | `X-API-Key` header | 100 requests / hour |

Get a free Starter key: `POST /api/v1/register/` with `{ "email": "you@example.com" }`
returns your `api_key`. Send it as `X-API-Key: <key>` on requests. Exceeding a
tier's limit returns `429 Too Many Requests`.

## Caching Strategy

- **TTL:** 1 hour (rates refresh automatically; `GET /health/` reports which
  source served the current cache)
- **Fallback:** Hardcoded rates if primary/backup APIs fail
- **Sources, named honestly:**
  1. **Primary:** [exchangerate-api.com](https://www.exchangerate-api.com/) (free tier) — updates ~daily upstream
  2. **Fallback:** [open.er-api.com](https://open.er-api.com/) (ECB-derived) — also ~daily
  3. **Hardcoded:** built-in fallback rates, a point-in-time snapshot, used only if both live sources are unreachable

Upstream refresh cadence is ~daily either way — our 1-hour cache TTL is about
serving fast and cheap, not about beating upstream's own freshness. We don't
promise sub-daily rate movement; `/status/` shows real recorded uptime rather
than a marketing number.

## Free-Tier Terms

Plainly, so there's nothing to find out the hard way:

- **Commercial use is allowed.** No paid plan required to use this in a product.
- **No attribution required.** Credit us if you want to, not because you have to.
- **No base-currency lock.** Every endpoint accepts any supported currency as
  the base — we don't restrict free users to USD-only like most competitors do.

The only limits are the [rate-limit tiers](#authentication--rate-limiting) above.

## Error Handling

All errors return appropriate HTTP status codes:

- **400** — Bad Request (invalid parameters)
- **404** — Currency not found
- **429** — Rate limit exceeded
- **500** — Server error (fallback rates returned)
- **503** — Service unavailable (degraded mode)

## Deployment

**Production runs on Vercel (serverless) + Neon Postgres + Upstash Redis and is
already live** — see **[DEPLOYMENT.md](DEPLOYMENT.md)** for the full operations
guide (architecture, env vars, migrations, cron, email, admin, runbook).

Deploys are automatic: push to `master` → Vercel builds (installs deps, runs
`collectstatic` + `migrate` + `ensure_admin`) and deploys, with automatic HTTPS.

### Local development

```bash
docker-compose up --build   # API at http://localhost:8000/api/v1/
```

Local dev uses sqlite + a local Redis container and only needs `SECRET_KEY`,
`DEBUG`, `ALLOWED_HOSTS` (see `.env.example`). Production additionally requires
`DATABASE_URL`, `REDIS_URL`, `CRON_SECRET`, and the `EMAIL_*` vars —
all documented in [DEPLOYMENT.md](DEPLOYMENT.md#environment-variables).

## Testing the API

### Using curl

```bash
# Get all rates
curl http://localhost:8000/api/v1/rates/

# Get single rate
curl http://localhost:8000/api/v1/rates/EUR/

# Convert currency
curl "http://localhost:8000/api/v1/convert/?from=USD&to=EUR&amount=100"

# Health check
curl http://localhost:8000/api/v1/health/
```

### Using Python

```python
import requests

# Get all rates
response = requests.get('http://localhost:8000/api/v1/rates/')
print(response.json())

# Convert
response = requests.get('http://localhost:8000/api/v1/convert/', 
                       params={'from': 'USD', 'to': 'EUR', 'amount': 100})
print(response.json())
```

### Using JavaScript

```javascript
// Get all rates
fetch('http://localhost:8000/api/v1/rates/')
  .then(r => r.json())
  .then(data => console.log(data));

// Convert
fetch('http://localhost:8000/api/v1/convert/?from=USD&to=EUR&amount=100')
  .then(r => r.json())
  .then(data => console.log(data));
```

## Architecture

```
User Request
    ↓
Django REST API (port 8000)
    ↓
Cache Layer (Redis or Django cache)
    ↓
Exchange Rate Data Sources
    ├─ Primary: exchangerate-api.com
    └─ Fallback: open.er-api.com
    ↓
Response (JSON)
```

## Tech Stack

- **Framework:** Django 4.2 + Django REST Framework
- **Caching:** Django cache backend (upgradable to Redis)
- **HTTP Client:** requests library
- **Containerization:** Docker
- **Production Server:** Gunicorn
- **Python:** 3.11+

## Monitoring & Maintenance

### Check API Status

```bash
curl http://localhost:8000/api/v1/health/
```

### View Logs

```bash
# Docker logs
docker-compose logs -f web

# Development logs
# Check console output from runserver
```

### Update Exchange Rates

Rates refresh automatically every hour. To force a refresh, clear the cache:

```python
from django.core.cache import cache
cache.clear()
```

## Troubleshooting

### API returns 503 (Service Unavailable)

→ All data sources are down. Check logs and retry in a few seconds.

### Rates are stale

→ Cache TTL is set to 1 hour. Check cache settings or manually clear cache.

### Rate limit errors (429)

→ You've exceeded 100 requests/hour. Wait for the Retry-After period.

## Security

- ✅ CSRF protection enabled
- ✅ No authentication data in URL
- ✅ Rate limiting to prevent abuse
- ✅ Input validation on all parameters
- ✅ Error messages don't leak system info

**Note:** For production, enable HTTPS and use a reverse proxy.

## Future Improvements

- [ ] Support more currencies
- [ ] Redis integration for distributed caching
- [ ] Add CORS headers for cross-origin requests
- [ ] Implement API authentication/keys
- [ ] Add historical rate data
- [ ] Webhook support for rate changes
- [ ] WebSocket support for real-time updates

## Contributing

Issues and PRs welcome!

## License

MIT License - feel free to use this for any purpose.

---

**Built for production. Used by real people.** 🚀
