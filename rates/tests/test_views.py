"""Integration tests for rates/views.py: exercises the actual HTTP endpoints
via DRF's APIClient rather than calling view functions directly.
"""
import json
from unittest.mock import patch

from django.core.cache import cache
from django.test import override_settings
from rest_framework.test import APITestCase

from rates.services import ExchangeRateService, BASE_CURRENCY

FIXED_RATES = {
    'base': BASE_CURRENCY,
    'timestamp': '2026-01-01T00:00:00Z',
    'rates': {'EUR': 0.867, 'GBP': 0.743, 'JPY': 158.21, 'SGD': 1.28, 'IDR': 17936.3},
    'source': 'exchangerate-api.com',
    'expires_at': '2026-01-01T01:00:00Z',
}

# The anon throttle and the rates cache both live in the same Redis instance
# the dev container uses for live manual testing. Isolate the whole module
# on an in-memory cache so running the suite can't clobber that state or
# trip the 100/hour throttle across repeated test runs.
LOCMEM_CACHE = override_settings(CACHES={
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}
})
NO_THROTTLE = override_settings(REST_FRAMEWORK={
    'DEFAULT_THROTTLE_CLASSES': [],
    'DEFAULT_THROTTLE_RATES': {},
    'DEFAULT_SCHEMA_CLASS': 'drf_spectacular.openapi.AutoSchema',
})


@LOCMEM_CACHE
@NO_THROTTLE
class GetAllRatesViewTests(APITestCase):

    def setUp(self):
        patcher = patch.object(ExchangeRateService, 'get_rates', return_value=FIXED_RATES)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_base_is_idr(self):
        response = self.client.get('/api/v1/rates/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['base'], 'IDR')

    def test_targets_do_not_collapse_to_zero(self):
        response = self.client.get('/api/v1/rates/')
        rates = response.data['rates']
        for currency in ('USD', 'EUR', 'GBP', 'SGD'):
            self.assertNotEqual(rates[currency], 0.0, f'{currency} collapsed to 0.0')

    def test_idr_excluded_as_its_own_target(self):
        response = self.client.get('/api/v1/rates/')
        self.assertNotIn('IDR', response.data['rates'])


@LOCMEM_CACHE
@NO_THROTTLE
class GetSingleRateViewTests(APITestCase):

    def setUp(self):
        patcher = patch.object(ExchangeRateService, 'get_rates', return_value=FIXED_RATES)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_cross_rate_from_arbitrary_base(self):
        response = self.client.get('/api/v1/rates/EUR/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['currency'], 'EUR')
        self.assertEqual(set(response.data['rate'].keys()), {'USD', 'GBP', 'JPY', 'SGD', 'IDR'})

    def test_symbols_filter_restricts_targets(self):
        response = self.client.get('/api/v1/rates/EUR/?symbols=USD,IDR')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.data['rate'].keys()), {'USD', 'IDR'})

    def test_symbols_filter_case_and_whitespace_tolerant(self):
        response = self.client.get('/api/v1/rates/EUR/?symbols=usd, idr')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.data['rate'].keys()), {'USD', 'IDR'})

    def test_symbols_filter_invalid_currency_rejected(self):
        response = self.client.get('/api/v1/rates/EUR/?symbols=USD,XXX')
        self.assertEqual(response.status_code, 400)

    def test_unsupported_base_currency_rejected(self):
        response = self.client.get('/api/v1/rates/XXX/')
        self.assertEqual(response.status_code, 400)

    def test_idr_as_base_does_not_collapse_targets(self):
        response = self.client.get('/api/v1/rates/IDR/')
        self.assertEqual(response.status_code, 200)
        self.assertNotEqual(response.data['rate']['EUR'], 0.0)


@LOCMEM_CACHE
@NO_THROTTLE
class ConvertCurrencyViewTests(APITestCase):

    def setUp(self):
        patcher = patch.object(ExchangeRateService, 'get_rates', return_value=FIXED_RATES)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_default_from_to_backward_compatible(self):
        response = self.client.get('/api/v1/convert/?from=USD&to=EUR&amount=100')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['result'], round(100 * 0.867, 2))
        self.assertEqual(response.data['pair'], 'USDEUR')

    def test_arbitrary_pair_via_from_to(self):
        response = self.client.get('/api/v1/convert/?from=EUR&to=IDR&amount=50')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['from_currency'], 'EUR')
        self.assertEqual(response.data['to_currency'], 'IDR')

    def test_pair_param(self):
        response = self.client.get('/api/v1/convert/?pair=USDIDR&amount=10')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['from_currency'], 'USD')
        self.assertEqual(response.data['to_currency'], 'IDR')

    def test_pair_wins_over_from_to(self):
        response = self.client.get('/api/v1/convert/?pair=USDIDR&from=EUR&to=GBP')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['from_currency'], 'USD')
        self.assertEqual(response.data['to_currency'], 'IDR')

    def test_pair_case_insensitive(self):
        response = self.client.get('/api/v1/convert/?pair=usdidr')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['pair'], 'USDIDR')

    def test_amount_optional_defaults_to_one(self):
        response = self.client.get('/api/v1/convert/?pair=USDIDR')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['amount'], 1.0)

    def test_pair_wrong_length_rejected(self):
        response = self.client.get('/api/v1/convert/?pair=USD')
        self.assertEqual(response.status_code, 400)

    def test_pair_unsupported_currency_rejected(self):
        response = self.client.get('/api/v1/convert/?pair=USDXXX')
        self.assertEqual(response.status_code, 400)

    def test_missing_to_without_pair_rejected(self):
        response = self.client.get('/api/v1/convert/?from=USD')
        self.assertEqual(response.status_code, 400)

    def test_negative_amount_rejected(self):
        response = self.client.get('/api/v1/convert/?pair=USDIDR&amount=-5')
        self.assertEqual(response.status_code, 400)


@LOCMEM_CACHE
@NO_THROTTLE
class HealthCheckViewTests(APITestCase):

    def tearDown(self):
        cache.clear()

    def test_ok_when_source_is_live(self):
        cache.set(ExchangeRateService.CACHE_KEY, FIXED_RATES, 3600)
        response = self.client.get('/api/v1/health/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['status'], 'ok')
        self.assertTrue(response.data['cache_healthy'])

    def test_degraded_when_source_is_fallback(self):
        degraded_rates = {**FIXED_RATES, 'source': 'fallback'}
        cache.set(ExchangeRateService.CACHE_KEY, degraded_rates, 3600)
        response = self.client.get('/api/v1/health/')
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.data['status'], 'degraded')


@LOCMEM_CACHE
@NO_THROTTLE
class OpenApiSchemaTests(APITestCase):
    """Regression coverage for #11: manually-parsed query params must be
    declared in the schema, not just work at runtime."""

    def test_schema_is_valid_and_declares_query_params(self):
        response = self.client.get('/api/schema/?format=json')
        self.assertEqual(response.status_code, 200)
        schema = json.loads(response.content)

        convert_params = {
            p['name'] for p in schema['paths']['/api/v1/convert/']['get'].get('parameters', [])
        }
        self.assertEqual(convert_params, {'pair', 'from', 'to', 'amount'})

        single_rate_params = {
            p['name'] for p in schema['paths']['/api/v1/rates/{currency}/']['get'].get('parameters', [])
        }
        self.assertIn('symbols', single_rate_params)
