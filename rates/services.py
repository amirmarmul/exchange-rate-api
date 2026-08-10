import math
import requests
from django.conf import settings
from django.core.cache import cache
from django.utils import timezone
from datetime import datetime, timedelta
import logging

from .models import RateSnapshot, HealthCheckLog

logger = logging.getLogger(__name__)

# Fallback rates if both live APIs are down. Full upstream currency set
# (T1.1 expansion, 2026-08-10) — the previous 15-entry allowlist filtered
# out ~150 currencies the upstream API already returns for free. Values are
# a snapshot from the live primary API at implementation time (reasonable
# degraded-mode defaults, not meant to stay perfectly current — this path
# only fires when both live sources are unreachable).
FALLBACK_RATES = {
    'AED': 3.67,
    'AFN': 65.62,
    'ALL': 80.73,
    'AMD': 366.05,
    'ANG': 1.79,
    'AOA': 921.54,
    'ARS': 1498.44,
    'AUD': 1.42,
    'AWG': 1.79,
    'AZN': 1.7,
    'BAM': 1.69,
    'BBD': 2,
    'BDT': 123.58,
    'BGN': 1.69,
    'BHD': 0.376,
    'BIF': 2984.68,
    'BMD': 1,
    'BND': 1.28,
    'BOB': 12.03,
    'BRL': 5.09,
    'BSD': 1,
    'BTN': 95.27,
    'BWP': 13.48,
    'BYN': 2.97,
    'BZD': 2,
    'CAD': 1.4,
    'CDF': 2285.63,
    'CHF': 0.809,
    'CLF': 0.0231,
    'CLP': 913.9,
    'CNH': 6.74,
    'CNY': 6.75,
    'COP': 3158.59,
    'CRC': 454.44,
    'CUP': 24,
    'CVE': 95.43,
    'CZK': 21,
    'DJF': 177.72,
    'DKK': 6.46,
    'DOP': 58.31,
    'DZD': 132.93,
    'EGP': 49.82,
    'ERN': 15,
    'ETB': 160.88,
    'EUR': 0.866,
    'FJD': 2.21,
    'FKP': 0.742,
    'FOK': 6.46,
    'GBP': 0.742,
    'GEL': 2.62,
    'GGP': 0.742,
    'GHS': 11.76,
    'GIP': 0.742,
    'GMD': 74.46,
    'GNF': 8776.47,
    'GTQ': 7.63,
    'GYD': 209.48,
    'HKD': 7.85,
    'HNL': 26.8,
    'HRK': 6.52,
    'HTG': 130.7,
    'HUF': 314.85,
    'IDR': 17862.19,
    'ILS': 3,
    'IMP': 0.742,
    'INR': 95.25,
    'IQD': 1312.32,
    'IRR': 1326061.5,
    'ISK': 123.47,
    'JEP': 0.742,
    'JMD': 158.68,
    'JOD': 0.709,
    'JPY': 157.88,
    'KES': 129.36,
    'KGS': 87.47,
    'KHR': 4041.22,
    'KID': 1.42,
    'KMF': 425.8,
    'KRW': 1409.64,
    'KWD': 0.308,
    'KYD': 0.833,
    'KZT': 468.32,
    'LAK': 22411.07,
    'LBP': 89500,
    'LKR': 335.35,
    'LRD': 180.47,
    'LSL': 16.16,
    'LYD': 6.36,
    'MAD': 9.31,
    'MDL': 17.39,
    'MGA': 4318.86,
    'MKD': 53.39,
    'MMK': 2099.29,
    'MNT': 3614.2,
    'MOP': 8.08,
    'MRU': 40.21,
    'MUR': 47.02,
    'MVR': 15.44,
    'MWK': 1737.37,
    'MXN': 17.14,
    'MYR': 4.09,
    'MZN': 63.66,
    'NAD': 16.16,
    'NGN': 1363.91,
    'NIO': 36.8,
    'NOK': 9.5,
    'NPR': 152.43,
    'NZD': 1.7,
    'OMR': 0.384,
    'PAB': 1,
    'PEN': 3.38,
    'PGK': 4.45,
    'PHP': 60.83,
    'PKR': 277.96,
    'PLN': 3.72,
    'PYG': 5936.58,
    'QAR': 3.64,
    'RON': 4.55,
    'RSD': 101.63,
    'RUB': 81.97,
    'RWF': 1470.75,
    'SAR': 3.75,
    'SBD': 7.94,
    'SCR': 14.57,
    'SDG': 458.56,
    'SEK': 9.48,
    'SGD': 1.28,
    'SHP': 0.742,
    'SLE': 24.62,
    'SLL': 24620.28,
    'SOS': 571.9,
    'SRD': 37.84,
    'SSP': 5062.68,
    'STN': 21.2,
    'SYP': 121.65,
    'SZL': 16.16,
    'THB': 33.02,
    'TJS': 9.23,
    'TMT': 3.5,
    'TND': 2.92,
    'TOP': 2.38,
    'TRY': 47.71,
    'TTD': 6.77,
    'TVD': 1.42,
    'TWD': 32.18,
    'TZS': 2646.33,
    'UAH': 44.76,
    'UGX': 3732.91,
    'UYU': 40.3,
    'UZS': 11851.45,
    'VES': 757.54,
    'VND': 26127.56,
    'VUV': 118.95,
    'WST': 2.7,
    'XAF': 567.73,
    'XCD': 2.7,
    'XCG': 1.79,
    'XDR': 0.733,
    'XOF': 567.73,
    'XPF': 103.28,
    'YER': 237.18,
    'ZAR': 16.16,
    'ZMW': 18.84,
    'ZWG': 26.6,
    'ZWL': 26.6,
}

SUPPORTED_CURRENCIES = list(FALLBACK_RATES.keys())
BASE_CURRENCY = 'USD'

# Base currency /rates/ (get-all) presents its response in. Separate from
# BASE_CURRENCY, which is the fixed base the upstream API always quotes in —
# every rate is fetched and cached as USD-quoted regardless of this setting,
# then converted for display.
RATES_ENDPOINT_BASE = 'IDR'

# Currencies conventionally quoted to fewer decimal places in FX (JPY pairs
# use a 0.01 pip vs 0.0001 for most pairs; IDR/KRW's value-per-unit is
# similarly low, so extra decimals add noise, not precision). Extended
# (T1.1) with the standard set of currencies that have no practical minor
# unit (ISO 4217 zero-decimal / Stripe's zero-decimal-currency list), for
# the same reason.
LOW_PRECISION_CURRENCIES = {
    'JPY', 'IDR', 'KRW',
    'BIF', 'CLP', 'DJF', 'GNF', 'ISK', 'KMF', 'PYG', 'RWF', 'UGX', 'VND', 'VUV', 'XAF', 'XOF', 'XPF',
}
DEFAULT_RATE_PRECISION = 4
LOW_RATE_PRECISION = 2

# Floor on how many significant digits a rate keeps once magnitude-based
# widening kicks in (see rate_precision below).
MIN_SIGNIFICANT_DIGITS = 4


def rate_precision(currency, value=None):
    """Decimal places to round an exchange rate to.

    Starts from the static FX-convention baseline (JPY/IDR to 2dp, everything
    else to 4dp). If `value` is given and its magnitude is small enough that
    the baseline would round it away to 0 — e.g. IDR or JPY as the *base*
    makes a low-value-per-unit target like EUR a tiny fraction — widen the
    precision to keep at least MIN_SIGNIFICANT_DIGITS significant digits
    instead. The baseline always acts as a floor, so normal-magnitude rates
    are unaffected.
    """
    base_precision = LOW_RATE_PRECISION if currency in LOW_PRECISION_CURRENCIES else DEFAULT_RATE_PRECISION

    if not value:
        return base_precision

    magnitude = math.floor(math.log10(abs(value)))
    if magnitude >= 0:
        return base_precision

    magnitude_precision = MIN_SIGNIFICANT_DIGITS - 1 - magnitude
    return max(base_precision, magnitude_precision)


def compute_cross_rates(usd_rates, base_currency, currencies=None):
    """Re-quote USD-quoted rates against `base_currency` instead.

    `usd_rates` must include BASE_CURRENCY itself (value 1.0) alongside the
    other supported currencies. Applies rate_precision's magnitude-based
    widening per target so a low-value-per-unit base (IDR, JPY) doesn't
    collapse other currencies to 0.
    """
    base_rate = usd_rates[base_currency]
    cross_rates = {}
    for other, usd_rate in usd_rates.items():
        if other == base_currency:
            continue
        if currencies is not None and other not in currencies:
            continue
        value = usd_rate / base_rate
        cross_rates[other] = round(value, rate_precision(other, value))
    return cross_rates


def compute_history_series(base_currency, target_currency, date_from, date_to):
    """Build a [{date, rate}] series for base_currency->target_currency.

    Reuses the same USD-quoted convention RateSnapshot is captured under
    (currency -> its USD rate, USD itself implicit at 1.0 and never stored),
    so each day's rate is target_usd_rate / base_usd_rate, mirroring
    ExchangeRateService.convert. A day missing a snapshot for either
    currency is skipped rather than guessed at — callers see an empty (or
    partial) series instead of a fabricated rate.
    """
    needed_currencies = {c for c in (base_currency, target_currency) if c != BASE_CURRENCY}
    snapshots = RateSnapshot.objects.filter(
        currency__in=needed_currencies,
        captured_date__gte=date_from,
        captured_date__lte=date_to,
    )

    usd_rates_by_date = {}
    for snapshot in snapshots:
        usd_rates_by_date.setdefault(snapshot.captured_date, {})[snapshot.currency] = snapshot.usd_rate

    series = []
    for day in sorted(usd_rates_by_date):
        day_rates = usd_rates_by_date[day]
        base_rate = 1.0 if base_currency == BASE_CURRENCY else day_rates.get(base_currency)
        target_rate = 1.0 if target_currency == BASE_CURRENCY else day_rates.get(target_currency)
        if base_rate is None or target_rate is None:
            continue
        value = target_rate / base_rate
        series.append({'date': day, 'rate': round(value, rate_precision(target_currency, value))})
    return series


def compute_fluctuation(base_currency, target_currency, date_from, date_to):
    """Start/end rate + absolute/percent change for base_currency->target_currency
    over [date_from, date_to].

    Reuses compute_history_series for the underlying day-by-day series (same
    skip-missing-days behavior), then takes its first/last points as
    'start'/'end' — not date_from/date_to themselves, since either edge of
    the range can fall on a day without a captured snapshot. An empty series
    (no snapshots in range) returns all-null fields rather than an error,
    matching /rates/history/'s empty-range handling.
    """
    series = compute_history_series(base_currency, target_currency, date_from, date_to)
    if not series:
        return {
            'start_date': None, 'end_date': None,
            'start_rate': None, 'end_rate': None,
            'change': None, 'change_pct': None,
        }

    start_point, end_point = series[0], series[-1]
    start_rate, end_rate = start_point['rate'], end_point['rate']
    change = round(end_rate - start_rate, rate_precision(target_currency, end_rate - start_rate))
    change_pct = round((change / start_rate) * 100, 2) if start_rate else None

    return {
        'start_date': start_point['date'], 'end_date': end_point['date'],
        'start_rate': start_rate, 'end_rate': end_rate,
        'change': change, 'change_pct': change_pct,
    }


def capture_todays_snapshots():
    """Persist today's rates as one RateSnapshot row per currency.

    Idempotent (update_or_create on the currency+date unique key), so it's
    safe to trigger more than once a day. Shared by the CLI
    `capture_rate_snapshot` management command and the
    `/internal/capture-snapshot/` endpoint (Vercel Cron has no scheduler
    that can run a management command directly, only hit a URL) — one
    implementation, two triggers.
    """
    rates = ExchangeRateService.get_rates()
    today = timezone.now().date()

    created, updated = 0, 0
    for currency in SUPPORTED_CURRENCIES:
        usd_rate = rates['rates'].get(currency)
        if usd_rate is None:
            continue
        _, was_created = RateSnapshot.objects.update_or_create(
            currency=currency,
            captured_date=today,
            defaults={'usd_rate': usd_rate, 'source': rates['source']},
        )
        created += was_created
        updated += not was_created

    return {'captured_date': today, 'created': created, 'updated': updated, 'source': rates['source']}


def check_service_health():
    """Run the live health check /health/ exposes: is the cache reachable,
    and is the currently cached/fetched rate set from a live source or the
    hardcoded fallback.

    Extracted from the view so the same check backs both the on-demand
    /health/ endpoint and capture_health_check's recorded history below —
    one implementation, two consumers, no drift between what /health/
    reports live and what the /status/ page's log says happened.
    """
    cache_healthy = True
    last_update = None
    source = None

    try:
        rates = cache.get(ExchangeRateService.CACHE_KEY)
        if rates:
            last_update = rates.get('timestamp')
            source = rates.get('source')
        else:
            rates = ExchangeRateService.get_rates()
            last_update = rates.get('timestamp')
            source = rates.get('source')
    except Exception:
        cache_healthy = False

    # _fetch_rates() swallows API errors and returns hardcoded fallback data
    # rather than raising, so a live-data outage never hits the except above
    # — source == 'fallback' is what actually signals degraded service.
    degraded = (not cache_healthy) or (source == 'fallback')

    return {
        'status': 'degraded' if degraded else 'ok',
        'cache_healthy': cache_healthy,
        'source': source,
        'last_update': last_update,
    }


def capture_health_check():
    """Persist the current health check result as a HealthCheckLog row.

    Triggered by Vercel Cron (see /internal/capture-health/, same
    CRON_SECRET-protected pattern as capture_todays_snapshots) once a day —
    Vercel Hobby caps cron frequency at once/day, so the public /status/
    page is upfront about daily sampling rather than implying continuous
    monitoring it can't actually provide for free.
    """
    result = check_service_health()
    return HealthCheckLog.objects.create(
        status=result['status'],
        cache_healthy=result['cache_healthy'],
        source=result['source'],
    )


class ExchangeRateService:
    """Service to fetch and cache exchange rates from multiple sources."""

    OPENEXCHANGERATES_API = 'https://openexchangerates.org/api/latest.json'
    PRIMARY_API = 'https://api.exchangerate-api.com/v4/latest/USD'
    FALLBACK_API = 'https://open.er-api.com/v6/latest/USD'
    CACHE_KEY = 'exchange_rates'
    CACHE_TIMEOUT = 3600  # 1 hour

    @staticmethod
    def get_rates():
        """Get exchange rates from cache or fetch fresh data."""
        # Try cache first
        cached = cache.get(ExchangeRateService.CACHE_KEY)
        if cached:
            return cached

        # Fetch fresh rates
        rates = ExchangeRateService._fetch_rates()

        # Cache the result
        cache.set(ExchangeRateService.CACHE_KEY, rates, ExchangeRateService.CACHE_TIMEOUT)
        return rates

    @staticmethod
    def _fetch_rates():
        """Fetch rates from primary or fallback source."""
        # Try OpenExchangeRates first when an App ID is configured. Its free
        # plan is USD-base only (matches BASE_CURRENCY) and refreshes hourly,
        # which fits the 1-hour cache — at most ~744 requests/month, under the
        # 1000/month free quota. Returns the same USD-keyed 'rates' shape as
        # the other sources, so _format_rates handles it unchanged.
        app_id = getattr(settings, 'OPENEXCHANGERATES_APP_ID', '')
        if app_id:
            try:
                response = requests.get(
                    ExchangeRateService.OPENEXCHANGERATES_API,
                    params={'app_id': app_id},
                    timeout=5,
                )
                response.raise_for_status()
                data = response.json()
                return ExchangeRateService._format_rates(data, 'openexchangerates.org')
            except Exception as e:
                logger.warning(f"OpenExchangeRates API failed: {str(e)}")

        # Try primary API
        try:
            response = requests.get(ExchangeRateService.PRIMARY_API, timeout=5)
            response.raise_for_status()
            data = response.json()
            return ExchangeRateService._format_rates(data, 'exchangerate-api.com')
        except Exception as e:
            logger.warning(f"Primary API failed: {str(e)}")

        # Try fallback API
        try:
            response = requests.get(ExchangeRateService.FALLBACK_API, timeout=5)
            response.raise_for_status()
            data = response.json()
            return ExchangeRateService._format_rates(data, 'open.er-api.com')
        except Exception as e:
            logger.warning(f"Fallback API failed: {str(e)}")

        # Return hardcoded fallback
        logger.error("All APIs failed, using fallback rates")
        return ExchangeRateService._format_rates(
            {'rates': FALLBACK_RATES},
            'fallback'
        )

    @staticmethod
    def _format_rates(api_data, source):
        """Format API response to our standard format."""
        rates = api_data.get('rates', {})

        # Filter to only supported currencies
        filtered_rates = {
            currency: rates.get(currency, FALLBACK_RATES.get(currency, 1.0))
            for currency in SUPPORTED_CURRENCIES
        }

        expires_at = datetime.utcnow() + timedelta(hours=1)

        return {
            'base': BASE_CURRENCY,
            'timestamp': datetime.utcnow().isoformat() + 'Z',
            'rates': filtered_rates,
            'source': source,
            'expires_at': expires_at.isoformat() + 'Z'
        }

    @staticmethod
    def convert(from_currency, to_currency, amount):
        """Convert amount between any two supported currencies via USD cross-rate."""
        rates = ExchangeRateService.get_rates()
        usd_rates = {**rates['rates'], BASE_CURRENCY: 1.0}

        if from_currency not in usd_rates or to_currency not in usd_rates:
            return None

        rate = usd_rates[to_currency] / usd_rates[from_currency]
        return {
            'from_currency': from_currency,
            'to_currency': to_currency,
            'amount': amount,
            'result': round(amount * rate, 2),
            'rate': rate,
            'timestamp': rates['timestamp']
        }
