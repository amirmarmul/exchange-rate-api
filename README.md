# Exchange Rate API

A simple, production-ready REST API for getting real-time exchange rates. Built with Django and Docker.

## Features

✅ **Live Exchange Rates** — USD to EUR, GBP, JPY, SGD, IDR  
✅ **Caching** — 1-hour TTL with fallback to hardcoded rates  
✅ **Rate Limiting** — 100 requests/hour per IP to prevent abuse  
✅ **Multiple Data Sources** — Primary + fallback API for reliability  
✅ **Currency Conversion** — Convert USD amounts to supported currencies  
✅ **Health Check** — Monitor API and cache status  
✅ **Docker Ready** — Ship anywhere with a single container  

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
  "supported_currencies": ["EUR", "GBP", "JPY", "SGD", "IDR"]
}
```

`status` is `"degraded"` (HTTP 503) whenever `source` is `"fallback"` — i.e.
both the primary and secondary exchange rate APIs are unreachable and the
API is serving hardcoded rates — or when the cache layer itself is
unreachable. `source` reflects where the current rates came from:
`exchangerate-api.com`, `open.er-api.com`, or `fallback`.

## API Documentation

Interactive, self-generated from the DRF serializers/views (no manual sync
needed) via [drf-spectacular](https://drf-spectacular.readthedocs.io/):

- **Swagger UI:** `/swagger/`
- **Redoc:** `/redoc/`
- **Raw OpenAPI 3 schema:** `/api/schema/`

All Swagger UI/Redoc assets are served locally (via `drf-spectacular-sidecar`
+ whitenoise), not from a CDN — consistent with this deployment running
fully on-PC without depending on outside network access.

## Supported Currencies

- **EUR** — Euro
- **GBP** — British Pound
- **JPY** — Japanese Yen
- **SGD** — Singapore Dollar
- **IDR** — Indonesian Rupiah

All rates are relative to **USD (US Dollar)** as the base currency.

## Rate Limiting

The API enforces rate limiting to prevent abuse:

- **Limit:** 100 requests per hour per IP
- **Status Code:** 429 (Too Many Requests) when exceeded
- **Response Header:** `Retry-After` indicates seconds to wait

## Caching Strategy

- **TTL:** 1 hour (rates refresh automatically)
- **Fallback:** Hardcoded rates if primary/backup APIs fail
- **Sources:**
  1. **Primary:** exchangerate-api.com (free tier)
  2. **Fallback:** open.er-api.com
  3. **Hardcoded:** Built-in fallback rates

## Error Handling

All errors return appropriate HTTP status codes:

- **400** — Bad Request (invalid parameters)
- **404** — Currency not found
- **429** — Rate limit exceeded
- **500** — Server error (fallback rates returned)
- **503** — Service unavailable (degraded mode)

## Deployment

### Docker Container

```bash
# Build the image
docker build -t exchange-rate-api .

# Run the container
docker run -p 8000:8000 exchange-rate-api

# With docker-compose
docker-compose up -d
```

### Environment Variables

Create a `.env` file or set these variables:

```
DEBUG=False
SECRET_KEY=your-secret-key-change-in-production
ALLOWED_HOSTS=localhost,127.0.0.1,yourdomain.com
```

### Production Deployment

For production, use:

- **Reverse Proxy:** nginx or Apache
- **Cache:** Redis for distributed caching
- **Database:** PostgreSQL (optional, not needed for this API)
- **Monitoring:** Add logging and metrics collection
- **HTTPS:** Enable SSL/TLS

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
