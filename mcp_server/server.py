"""MCP server exposing the Exchange Rate API as tools for LLM agents.

Standalone from the Django app on purpose: this runs as a separate local
process (stdio transport) that an MCP client — Claude Desktop, Claude
Code, etc. — spawns, and it proxies tool calls to the *deployed* REST API
over plain HTTP with the caller's own X-API-Key. It is not part of the
Vercel deployment and has its own requirements.txt (see README.md) rather
than being added to the Django app's, since the `mcp` SDK has nothing to
do with serving requests in production.
"""
import os

import requests
from mcp.server.fastmcp import FastMCP

DEFAULT_BASE_URL = 'https://exchange-rate-api-amir-marmuls-projects-ecacadbf.vercel.app'
# Both read at import time (not per-call) — a client restarts this process
# to pick up a changed key, same as any other MCP server config.
BASE_URL = os.environ.get('EXCHANGE_RATE_API_BASE_URL', DEFAULT_BASE_URL).rstrip('/')
API_KEY = os.environ.get('EXCHANGE_RATE_API_KEY')  # optional: omitting it just uses the guest rate limit

mcp = FastMCP('exchange-rate-api')


def _headers():
    return {'X-API-Key': API_KEY} if API_KEY else {}


def _error_detail(response):
    """Best-effort human-readable message from a non-2xx response.

    Our own views return {"error": "..."}; DRF's built-in responses (e.g.
    throttling, auth failures) use {"detail": "..."} instead — checked in
    that order so a custom message always wins if somehow both are present.
    Falls back to the raw body, then the HTTP reason phrase, for anything
    that isn't JSON shaped the way either endpoint style expects.
    """
    if not response.content:
        return response.reason
    try:
        body = response.json()
    except ValueError:
        return response.text
    return body.get('error') or body.get('detail') or response.text


def _get(path, params=None):
    response = requests.get(f'{BASE_URL}{path}', params=params, headers=_headers(), timeout=10)
    if not response.ok:
        # Surface a readable message as the exception text instead of a
        # bare HTTPError, so the calling LLM sees something actionable
        # (e.g. "Currency XXX not supported") rather than just "400
        # Client Error".
        raise ValueError(f'{path} returned {response.status_code}: {_error_detail(response)}')
    return response.json()


@mcp.tool()
def get_rates(base: str = None) -> dict:
    """Get all supported exchange rates, quoted against `base` (defaults to the API's own default, IDR)."""
    return _get('/api/v1/rates/', {'base': base} if base else None)


@mcp.tool()
def convert(from_currency: str, to_currency: str, amount: float = 1.0) -> dict:
    """Convert an amount from one currency to another."""
    return _get('/api/v1/convert/', {'from': from_currency, 'to': to_currency, 'amount': amount})


@mcp.tool()
def get_history(target: str, base: str = 'USD', date_from: str = None, date_to: str = None) -> dict:
    """Daily base->target exchange rate history.

    Dates are YYYY-MM-DD; omitting both defaults to the last 30 days.
    """
    params = {'target': target, 'base': base}
    if date_from:
        params['from'] = date_from
    if date_to:
        params['to'] = date_to
    return _get('/api/v1/rates/history/', params)


@mcp.tool()
def get_fluctuation(target: str, base: str = 'USD', date_from: str = None, date_to: str = None) -> dict:
    """Start rate, end rate, and absolute/percent change of base->target over a date range.

    Dates are YYYY-MM-DD; omitting both defaults to the last 30 days.
    """
    params = {'target': target, 'base': base}
    if date_from:
        params['from'] = date_from
    if date_to:
        params['to'] = date_to
    return _get('/api/v1/rates/fluctuation/', params)


if __name__ == '__main__':
    mcp.run()
