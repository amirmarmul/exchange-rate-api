import hmac
from datetime import datetime, timedelta

from rest_framework import status
from rest_framework.decorators import api_view, authentication_classes, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from django.conf import settings
from django.core.cache import cache
from django.utils import timezone
from drf_spectacular.utils import extend_schema, OpenApiParameter, OpenApiExample
from drf_spectacular.types import OpenApiTypes

from .services import (
    ExchangeRateService, SUPPORTED_CURRENCIES, BASE_CURRENCY, RATES_ENDPOINT_BASE,
    compute_cross_rates, compute_history_series, compute_fluctuation, capture_todays_snapshots,
)
from .serializers import (
    ExchangeRateSerializer, SingleRateSerializer, ConversionSerializer, HealthSerializer,
    RateHistorySerializer, RateFluctuationSerializer, BatchConversionResponseSerializer,
)

# History/fluctuation range defaults/limits (days). Cap keeps a single query
# from scanning an unbounded RateSnapshot range as history accumulates.
DEFAULT_HISTORY_RANGE_DAYS = 30
MAX_HISTORY_RANGE_DAYS = 365


def _parse_currency_range_params(request, all_currencies):
    """Shared base/target/from/to parsing + validation for /rates/history/
    and /rates/fluctuation/, which both query a base->target rate over a
    date range. Returns (base_currency, target_currency, date_from, date_to,
    error_response) — error_response is None on success, otherwise the
    other four are meaningless and the caller should return it as-is.
    """
    base_currency = request.query_params.get('base', BASE_CURRENCY).upper()
    target_currency = request.query_params.get('target', '').upper()

    if not target_currency:
        return None, None, None, None, Response(
            {'error': 'target parameter is required'},
            status=status.HTTP_400_BAD_REQUEST
        )
    if base_currency not in all_currencies:
        return None, None, None, None, Response(
            {'error': f'Currency {base_currency} not supported'},
            status=status.HTTP_400_BAD_REQUEST
        )
    if target_currency not in all_currencies:
        return None, None, None, None, Response(
            {'error': f'Currency {target_currency} not supported'},
            status=status.HTTP_400_BAD_REQUEST
        )

    to_param = request.query_params.get('to')
    from_param = request.query_params.get('from')
    try:
        date_to = datetime.strptime(to_param, '%Y-%m-%d').date() if to_param else timezone.now().date()
        date_from = (
            datetime.strptime(from_param, '%Y-%m-%d').date() if from_param
            else date_to - timedelta(days=DEFAULT_HISTORY_RANGE_DAYS)
        )
    except ValueError:
        return None, None, None, None, Response(
            {'error': 'from/to must be in YYYY-MM-DD format'},
            status=status.HTTP_400_BAD_REQUEST
        )

    if date_from > date_to:
        return None, None, None, None, Response(
            {'error': 'from must not be after to'},
            status=status.HTTP_400_BAD_REQUEST
        )
    if (date_to - date_from).days > MAX_HISTORY_RANGE_DAYS:
        return None, None, None, None, Response(
            {'error': f'Range cannot exceed {MAX_HISTORY_RANGE_DAYS} days'},
            status=status.HTTP_400_BAD_REQUEST
        )

    return base_currency, target_currency, date_from, date_to, None


def _parse_conversion_params(params, all_currencies):
    """Shared pair/from/to/amount parsing + validation for /convert/ and
    /convert/batch/. `params` just needs a dict-like `.get(key, default)` —
    both a GET request's `query_params` and a single item from a batch POST
    body satisfy that. Returns (from_currency, to_currency, amount,
    error_message) — error_message is None on success, otherwise the other
    three are meaningless and the caller should surface it as a 400.
    """
    pair_param = params.get('pair')
    if pair_param:
        pair_param = str(pair_param).strip().upper()
        if len(pair_param) != 6:
            return None, None, None, 'pair must be 6 characters in BASEQUOTE format, e.g. USDIDR'
        from_currency, to_currency = pair_param[:3], pair_param[3:]
    else:
        from_currency = str(params.get('from', 'USD')).upper()
        to_currency = str(params.get('to', '')).upper()

    if not to_currency:
        return None, None, None, 'to (or pair) is required'

    if from_currency not in all_currencies:
        return None, None, None, f'Currency {from_currency} not supported'

    if to_currency not in all_currencies:
        return None, None, None, f'Currency {to_currency} not supported'

    amount = params.get('amount', 1.0)
    try:
        amount = float(amount)
        if amount < 0:
            return None, None, None, 'Amount must be positive'
    except (TypeError, ValueError):
        return None, None, None, 'Invalid amount'

    return from_currency, to_currency, amount, None


@extend_schema(
    parameters=[
        OpenApiParameter(
            name='base', type=OpenApiTypes.STR, required=False,
            description=f'Base currency to quote all rates against. Defaults to {RATES_ENDPOINT_BASE}.',
            examples=[OpenApiExample('USD', value='USD')],
        ),
    ],
    responses=ExchangeRateSerializer,
    examples=[
        OpenApiExample(
            'IDR-based rates',
            summary='Default: all rates quoted against IDR (RATES_ENDPOINT_BASE)',
            value={
                'base': 'IDR',
                'timestamp': '2026-08-10T06:00:00Z',
                'rates': {'USD': 0.0000560, 'EUR': 0.0000485, 'JPY': 0.00884, 'SGD': 0.0000716},
                'source': 'exchangerate-api.com',
                'expires_at': '2026-08-10T07:00:00Z',
            },
            response_only=True,
            status_codes=['200'],
        ),
        OpenApiExample(
            'USD-based rates',
            summary='?base=USD',
            value={
                'base': 'USD',
                'timestamp': '2026-08-10T06:00:00Z',
                'rates': {'EUR': 0.866, 'GBP': 0.742, 'JPY': 157.88, 'IDR': 17862.19},
                'source': 'exchangerate-api.com',
                'expires_at': '2026-08-10T07:00:00Z',
            },
            response_only=True,
            status_codes=['200'],
        ),
    ],
)
@api_view(['GET'])
def get_all_rates(request):
    """Get all supported exchange rates, quoted against a base currency
    (?base=, defaults to RATES_ENDPOINT_BASE)."""
    all_currencies = SUPPORTED_CURRENCIES + [BASE_CURRENCY]
    base_currency = request.query_params.get('base', RATES_ENDPOINT_BASE).upper()
    if base_currency not in all_currencies:
        return Response(
            {'error': f'Currency {base_currency} not supported'},
            status=status.HTTP_400_BAD_REQUEST
        )

    rates = ExchangeRateService.get_rates()
    usd_rates = {**rates['rates'], BASE_CURRENCY: 1.0}
    cross_rates = compute_cross_rates(usd_rates, base_currency)

    serializer = ExchangeRateSerializer({
        'base': base_currency,
        'timestamp': rates['timestamp'],
        'rates': cross_rates,
        'source': rates['source'],
        'expires_at': rates['expires_at'],
    })
    return Response(serializer.data)


@extend_schema(
    parameters=[
        OpenApiParameter(
            name='base', type=OpenApiTypes.STR, required=False,
            description='Base currency the rate is quoted from. Defaults to USD.',
            examples=[OpenApiExample('USD', value='USD')],
        ),
        OpenApiParameter(
            name='target', type=OpenApiTypes.STR, required=True,
            description='Target currency to quote the base against, e.g. IDR.',
            examples=[OpenApiExample('IDR', value='IDR')],
        ),
        OpenApiParameter(
            name='from', type=OpenApiTypes.STR, required=False,
            description='Start date (YYYY-MM-DD), inclusive. Defaults to 30 days before `to`.',
            examples=[OpenApiExample('2026-07-11', value='2026-07-11')],
        ),
        OpenApiParameter(
            name='to', type=OpenApiTypes.STR, required=False,
            description='End date (YYYY-MM-DD), inclusive. Defaults to today.',
            examples=[OpenApiExample('2026-08-10', value='2026-08-10')],
        ),
    ],
    responses=RateHistorySerializer,
    examples=[
        OpenApiExample(
            'USD->IDR 3-day series',
            summary='Daily USD->IDR rate over a short range',
            value={
                'base': 'USD', 'target': 'IDR',
                'from_date': '2026-08-08', 'to_date': '2026-08-10',
                'count': 3,
                'data': [
                    {'date': '2026-08-08', 'rate': 17800.0},
                    {'date': '2026-08-09', 'rate': 17830.5},
                    {'date': '2026-08-10', 'rate': 17862.19},
                ],
            },
            response_only=True,
            status_codes=['200'],
        ),
        OpenApiExample(
            'No snapshots captured yet',
            summary='Valid range, but capture_rate_snapshot has not run for it',
            value={
                'base': 'USD', 'target': 'IDR',
                'from_date': '2026-08-08', 'to_date': '2026-08-10',
                'count': 0, 'data': [],
            },
            response_only=True,
            status_codes=['200'],
        ),
    ],
)
@api_view(['GET'])
def get_rate_history(request):
    """Time series of a base->target rate, built from daily RateSnapshot rows.

    Snapshots only start accumulating once capture_rate_snapshot has run, so
    a valid range with no captured days yet returns an empty `data` list
    rather than an error.
    """
    all_currencies = SUPPORTED_CURRENCIES + [BASE_CURRENCY]

    base_currency, target_currency, date_from, date_to, error = _parse_currency_range_params(
        request, all_currencies
    )
    if error:
        return error

    series = compute_history_series(base_currency, target_currency, date_from, date_to)

    serializer = RateHistorySerializer({
        'base': base_currency,
        'target': target_currency,
        'from_date': date_from,
        'to_date': date_to,
        'count': len(series),
        'data': series,
    })
    return Response(serializer.data)


@extend_schema(
    parameters=[
        OpenApiParameter(
            name='base', type=OpenApiTypes.STR, required=False,
            description='Base currency the rate is quoted from. Defaults to USD.',
            examples=[OpenApiExample('USD', value='USD')],
        ),
        OpenApiParameter(
            name='target', type=OpenApiTypes.STR, required=True,
            description='Target currency to quote the base against, e.g. IDR.',
            examples=[OpenApiExample('IDR', value='IDR')],
        ),
        OpenApiParameter(
            name='from', type=OpenApiTypes.STR, required=False,
            description='Start date (YYYY-MM-DD), inclusive. Defaults to 30 days before `to`.',
            examples=[OpenApiExample('2026-07-11', value='2026-07-11')],
        ),
        OpenApiParameter(
            name='to', type=OpenApiTypes.STR, required=False,
            description='End date (YYYY-MM-DD), inclusive. Defaults to today.',
            examples=[OpenApiExample('2026-08-10', value='2026-08-10')],
        ),
    ],
    responses=RateFluctuationSerializer,
    examples=[
        OpenApiExample(
            'USD->IDR change over a month',
            summary='IDR weakened ~0.3% against USD over the range',
            value={
                'base': 'USD', 'target': 'IDR',
                'from_date': '2026-07-11', 'to_date': '2026-08-10',
                'start_date': '2026-07-11', 'end_date': '2026-08-10',
                'start_rate': 17800.0, 'end_rate': 17862.19,
                'change': 62.19, 'change_pct': 0.35,
            },
            response_only=True,
            status_codes=['200'],
        ),
        OpenApiExample(
            'No snapshots captured yet',
            summary='Valid range, but capture_rate_snapshot has not run for it',
            value={
                'base': 'USD', 'target': 'IDR',
                'from_date': '2026-07-11', 'to_date': '2026-08-10',
                'start_date': None, 'end_date': None,
                'start_rate': None, 'end_rate': None,
                'change': None, 'change_pct': None,
            },
            response_only=True,
            status_codes=['200'],
        ),
    ],
)
@api_view(['GET'])
def get_rate_fluctuation(request):
    """Start/end rate and absolute/percent change of a base->target rate
    over a date range, built from daily RateSnapshot rows.

    Shares its query parsing/validation with /rates/history/. A valid range
    with no captured snapshots yet returns null start/end/change fields
    rather than an error, matching that endpoint's empty-range handling.
    """
    all_currencies = SUPPORTED_CURRENCIES + [BASE_CURRENCY]

    base_currency, target_currency, date_from, date_to, error = _parse_currency_range_params(
        request, all_currencies
    )
    if error:
        return error

    fluctuation = compute_fluctuation(base_currency, target_currency, date_from, date_to)

    serializer = RateFluctuationSerializer({
        'base': base_currency,
        'target': target_currency,
        'from_date': date_from,
        'to_date': date_to,
        **fluctuation,
    })
    return Response(serializer.data)


@extend_schema(
    parameters=[
        OpenApiParameter(
            name='symbols', type=OpenApiTypes.STR, required=False,
            description='Comma-separated list of currencies to include, e.g. USD,IDR. Omit to return all.',
            examples=[OpenApiExample('USD,IDR,JPY', value='USD,IDR,JPY')],
        ),
    ],
    responses=SingleRateSerializer,
    examples=[
        OpenApiExample(
            'EUR cross-rates',
            summary='EUR as base, filtered to a few targets via ?symbols=',
            value={
                'currency': 'EUR',
                'updated_at': '2026-08-10T06:00:00Z',
                'rate': {'USD': 1.1547, 'IDR': 20627.94, 'JPY': 182.31},
            },
            response_only=True,
            status_codes=['200'],
        ),
    ],
)
@api_view(['GET'])
def get_single_rate(request, currency):
    """Get cross-rates for a specific base currency, e.g. EUR -> {USD, IDR, JPY, ...}."""
    currency = currency.upper()
    all_currencies = SUPPORTED_CURRENCIES + [BASE_CURRENCY]

    if currency not in all_currencies:
        return Response(
            {'error': f'Currency {currency} not supported'},
            status=status.HTTP_400_BAD_REQUEST
        )

    symbols_param = request.query_params.get('symbols')
    requested_symbols = None
    if symbols_param:
        requested_symbols = [c.strip().upper() for c in symbols_param.split(',') if c.strip()]
        invalid = [c for c in requested_symbols if c not in all_currencies]
        if invalid:
            return Response(
                {'error': f'Unsupported currency in symbols: {", ".join(invalid)}'},
                status=status.HTTP_400_BAD_REQUEST
            )

    rates = ExchangeRateService.get_rates()
    # rates['rates'] is USD-quoted (USD -> currency); add USD itself so it can
    # act as both a queryable base and a target in the cross-rate math below.
    usd_rates = {**rates['rates'], BASE_CURRENCY: 1.0}
    cross_rates = compute_cross_rates(usd_rates, currency, requested_symbols)

    serializer = SingleRateSerializer({
        'currency': currency,
        'updated_at': rates['timestamp'],
        'rate': cross_rates,
    })
    return Response(serializer.data)


@extend_schema(
    parameters=[
        OpenApiParameter(
            name='pair', type=OpenApiTypes.STR, required=False,
            description='BASEQUOTE currency pair, e.g. USDIDR. Primary way to call this endpoint; '
                        'wins over from/to if both are given.',
            examples=[OpenApiExample('USDIDR', value='USDIDR')],
        ),
        OpenApiParameter(
            name='from', type=OpenApiTypes.STR, required=False,
            description='Source currency (alternative to pair). Defaults to USD.',
        ),
        OpenApiParameter(
            name='to', type=OpenApiTypes.STR, required=False,
            description='Target currency (alternative to pair). Required unless pair is given.',
        ),
        OpenApiParameter(
            name='amount', type=OpenApiTypes.NUMBER, required=False,
            description='Amount to convert. Defaults to 1.0.',
            examples=[OpenApiExample('100', value=100)],
        ),
    ],
    responses=ConversionSerializer,
    examples=[
        OpenApiExample(
            '100 USD to IDR',
            summary='?pair=USDIDR&amount=100',
            value={
                'from_currency': 'USD', 'to_currency': 'IDR', 'pair': 'USDIDR',
                'amount': 100.0, 'result': 1786219.0, 'rate': 17862.19,
                'timestamp': '2026-08-10T06:00:00Z',
            },
            response_only=True,
            status_codes=['200'],
        ),
    ],
)
@api_view(['GET'])
def convert_currency(request):
    """Convert an amount between any two supported currencies.

    Accepts either `pair=BASEQUOTE` (e.g. `pair=USDIDR`, the default/primary
    form) or separate `from`/`to` params (kept for backward compatibility).
    If both are given, `pair` wins.
    """
    all_currencies = SUPPORTED_CURRENCIES + [BASE_CURRENCY]

    from_currency, to_currency, amount, error = _parse_conversion_params(request.query_params, all_currencies)
    if error:
        return Response({'error': error}, status=status.HTTP_400_BAD_REQUEST)

    result = ExchangeRateService.convert(from_currency, to_currency, amount)

    if result is None:
        return Response(
            {'error': 'Conversion failed'},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR
        )

    result['pair'] = f'{from_currency}{to_currency}'
    serializer = ConversionSerializer(result)
    return Response(serializer.data)


# Cap on how many conversions one /convert/batch/ call can request, so a
# single request can't force an unbounded number of cache reads/serializer
# passes (all cheap individually, but not free at arbitrary scale).
MAX_BATCH_SIZE = 50


@extend_schema(
    request={
        'application/json': {
            'type': 'object',
            'properties': {
                'conversions': {
                    'type': 'array',
                    'maxItems': MAX_BATCH_SIZE,
                    'items': {
                        'type': 'object',
                        'properties': {
                            'pair': {'type': 'string', 'example': 'USDIDR'},
                            'from': {'type': 'string', 'example': 'USD'},
                            'to': {'type': 'string', 'example': 'IDR'},
                            'amount': {'type': 'number', 'example': 100},
                        },
                    },
                },
            },
            'required': ['conversions'],
        },
    },
    responses=BatchConversionResponseSerializer,
    examples=[
        OpenApiExample(
            'Three conversions, one invalid',
            summary='pair and from/to forms can be mixed in one batch',
            value={'conversions': [
                {'pair': 'USDIDR', 'amount': 100},
                {'from': 'EUR', 'to': 'GBP', 'amount': 50},
                {'pair': 'USDXXX', 'amount': 10},
            ]},
            request_only=True,
        ),
        OpenApiExample(
            'Batch result, one item failed',
            value={
                'count': 3,
                'results': [
                    {
                        'index': 0, 'from_currency': 'USD', 'to_currency': 'IDR', 'pair': 'USDIDR',
                        'amount': 100.0, 'result': 1786219.0, 'rate': 17862.19,
                        'timestamp': '2026-08-10T06:00:00Z',
                    },
                    {
                        'index': 1, 'from_currency': 'EUR', 'to_currency': 'GBP', 'pair': 'EURGBP',
                        'amount': 50.0, 'result': 42.85, 'rate': 0.857,
                        'timestamp': '2026-08-10T06:00:00Z',
                    },
                    {'index': 2, 'error': 'Currency XXX not supported'},
                ],
            },
            response_only=True,
            status_codes=['200'],
        ),
    ],
)
@api_view(['POST'])
def convert_batch(request):
    """Convert many pairs/amounts in a single call.

    Body: {"conversions": [{"pair": "USDIDR", "amount": 100}, {"from": "EUR",
    "to": "GBP", "amount": 50}, ...]}. Each item accepts the same pair (or
    from/to) + amount form as GET /convert/. A malformed *request* (missing/
    non-list `conversions`, empty, or over MAX_BATCH_SIZE) is a single 400;
    a malformed *item* inside an otherwise-valid batch doesn't fail the
    whole call — it comes back as {"index": i, "error": "..."} alongside
    the successful results, so one bad pair in a batch of 50 doesn't cost
    the other 49.
    """
    all_currencies = SUPPORTED_CURRENCIES + [BASE_CURRENCY]

    conversions = request.data.get('conversions') if isinstance(request.data, dict) else None
    if not isinstance(conversions, list) or not conversions:
        return Response(
            {'error': 'conversions must be a non-empty list'},
            status=status.HTTP_400_BAD_REQUEST
        )
    if len(conversions) > MAX_BATCH_SIZE:
        return Response(
            {'error': f'Batch cannot exceed {MAX_BATCH_SIZE} conversions'},
            status=status.HTTP_400_BAD_REQUEST
        )

    results = []
    for index, item in enumerate(conversions):
        if not isinstance(item, dict):
            results.append({'index': index, 'error': 'Each item in conversions must be an object'})
            continue

        from_currency, to_currency, amount, error = _parse_conversion_params(item, all_currencies)
        if error:
            results.append({'index': index, 'error': error})
            continue

        result = ExchangeRateService.convert(from_currency, to_currency, amount)
        if result is None:
            results.append({'index': index, 'error': 'Conversion failed'})
            continue

        result['pair'] = f'{from_currency}{to_currency}'
        serializer = ConversionSerializer(result)
        results.append({'index': index, **serializer.data})

    return Response({'count': len(results), 'results': results})


@extend_schema(
    responses={200: HealthSerializer, 503: HealthSerializer},
    examples=[
        OpenApiExample(
            'Healthy, live source',
            value={
                'status': 'ok', 'cache_healthy': True, 'source': 'exchangerate-api.com',
                'last_update': '2026-08-10T06:00:00Z',
                'supported_currencies': ['AED', 'AFN', 'ALL', '...'],
            },
            response_only=True,
            status_codes=['200'],
        ),
        OpenApiExample(
            'Degraded, running on hardcoded fallback',
            value={
                'status': 'degraded', 'cache_healthy': True, 'source': 'fallback',
                'last_update': '2026-08-10T06:00:00Z',
                'supported_currencies': ['AED', 'AFN', 'ALL', '...'],
            },
            response_only=True,
            status_codes=['503'],
        ),
    ],
)
@api_view(['GET'])
def health_check(request):
    """Check API health status."""
    cache_healthy = True
    last_update = None
    source = None

    try:
        # Try to get cached rates
        rates = cache.get(ExchangeRateService.CACHE_KEY)
        if rates:
            last_update = rates.get('timestamp')
            source = rates.get('source')
        else:
            # Try to fetch fresh rates
            rates = ExchangeRateService.get_rates()
            last_update = rates.get('timestamp')
            source = rates.get('source')
    except Exception as e:
        cache_healthy = False

    # _fetch_rates() swallows API errors and returns hardcoded fallback data
    # rather than raising, so a live-data outage never hits the except above —
    # source == 'fallback' is what actually signals degraded service.
    degraded = (not cache_healthy) or (source == 'fallback')

    data = {
        'status': 'degraded' if degraded else 'ok',
        'cache_healthy': cache_healthy,
        'source': source,
        'last_update': last_update,
        'supported_currencies': SUPPORTED_CURRENCIES
    }

    serializer = HealthSerializer(data)
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE if degraded else status.HTTP_200_OK
    return Response(serializer.data, status=status_code)


@extend_schema(exclude=True)
@api_view(['GET', 'POST'])
@authentication_classes([])
@permission_classes([AllowAny])
@throttle_classes([])
def capture_snapshot_cron(request):
    """Internal trigger for capture_todays_snapshots, meant for Vercel Cron.

    Vercel has no background worker that can run a management command on a
    schedule, only a scheduler that hits a URL — this is that URL. It's not
    part of the public tiered API (no X-API-Key, no Swagger listing), so it
    intentionally skips the default DRF auth/permission/throttle stack in
    favor of a single shared-secret check.
    """
    auth_header = request.META.get('HTTP_AUTHORIZATION', '')
    # compare_digest (not ==) so a wrong guess can't be timed to learn how
    # many leading characters of CRON_SECRET it got right.
    if not settings.CRON_SECRET or not hmac.compare_digest(auth_header, f'Bearer {settings.CRON_SECRET}'):
        return Response({'error': 'unauthorized'}, status=status.HTTP_401_UNAUTHORIZED)

    result = capture_todays_snapshots()
    return Response(result)
