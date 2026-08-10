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

# The anon/user throttles and the rates cache both live in the same Redis
# instance the dev container uses for live manual testing. Isolate the whole
# module on an in-memory cache so running the suite can't clobber that state
# or trip the throttle across repeated test runs.
LOCMEM_CACHE = override_settings(CACHES={
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}
})
# NOTE: override_settings(REST_FRAMEWORK=...) does NOT work for throttling —
# DRF bakes DEFAULT_THROTTLE_CLASSES/DEFAULT_THROTTLE_RATES into class
# attributes (APIView.throttle_classes, SimpleRateThrottle.THROTTLE_RATES)
# the first time rest_framework's modules are imported, which happens once
# at process start, long before any override_settings context runs.
# Patching allow_request directly on the shared base class is what actually
# disables throttling for these tests, regardless of the live guest/Starter
# rates configured in settings.py. Started per-test (not as a class
# decorator) since unittest.mock.patch injects the mock as an extra
# positional arg when used that way, which none of these tests want.
def _disable_throttling(testcase):
    patcher = patch('rest_framework.throttling.SimpleRateThrottle.allow_request', return_value=True)
    patcher.start()
    testcase.addCleanup(patcher.stop)


@LOCMEM_CACHE
class GetAllRatesViewTests(APITestCase):

    def setUp(self):
        _disable_throttling(self)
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

    def test_base_param_overrides_default(self):
        response = self.client.get('/api/v1/rates/?base=USD')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['base'], 'USD')
        self.assertEqual(response.data['rates']['EUR'], 0.867)
        self.assertNotIn('USD', response.data['rates'])

    def test_base_param_case_insensitive(self):
        response = self.client.get('/api/v1/rates/?base=eur')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['base'], 'EUR')

    def test_base_param_any_supported_currency_does_not_collapse_targets(self):
        response = self.client.get('/api/v1/rates/?base=JPY')
        self.assertEqual(response.status_code, 200)
        for currency in ('USD', 'EUR', 'GBP', 'SGD', 'IDR'):
            self.assertNotEqual(response.data['rates'][currency], 0.0, f'{currency} collapsed to 0.0')

    def test_unsupported_base_param_rejected(self):
        response = self.client.get('/api/v1/rates/?base=XXX')
        self.assertEqual(response.status_code, 400)


@LOCMEM_CACHE
class GetSingleRateViewTests(APITestCase):

    def setUp(self):
        _disable_throttling(self)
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
class ConvertCurrencyViewTests(APITestCase):

    def setUp(self):
        _disable_throttling(self)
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
class BatchConvertViewTests(APITestCase):

    def setUp(self):
        _disable_throttling(self)
        patcher = patch.object(ExchangeRateService, 'get_rates', return_value=FIXED_RATES)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_multiple_conversions_in_one_call(self):
        response = self.client.post('/api/v1/convert/batch/', {
            'conversions': [
                {'pair': 'USDIDR', 'amount': 100},
                {'from': 'EUR', 'to': 'GBP', 'amount': 50},
            ],
        }, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['count'], 2)
        self.assertEqual(response.data['results'][0]['index'], 0)
        self.assertEqual(response.data['results'][0]['pair'], 'USDIDR')
        self.assertEqual(response.data['results'][0]['result'], round(100 * 17936.3, 2))
        self.assertEqual(response.data['results'][1]['index'], 1)
        self.assertEqual(response.data['results'][1]['from_currency'], 'EUR')
        self.assertEqual(response.data['results'][1]['to_currency'], 'GBP')

    def test_amount_defaults_to_one_per_item(self):
        response = self.client.post('/api/v1/convert/batch/', {
            'conversions': [{'pair': 'USDIDR'}],
        }, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['results'][0]['amount'], 1.0)

    def test_one_invalid_item_does_not_fail_the_whole_batch(self):
        response = self.client.post('/api/v1/convert/batch/', {
            'conversions': [
                {'pair': 'USDIDR', 'amount': 100},
                {'pair': 'USDXXX', 'amount': 10},
                {'from': 'EUR', 'to': 'GBP', 'amount': 50},
            ],
        }, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['count'], 3)
        self.assertNotIn('error', response.data['results'][0])
        self.assertEqual(response.data['results'][1]['index'], 1)
        self.assertIn('error', response.data['results'][1])
        self.assertNotIn('error', response.data['results'][2])

    def test_negative_amount_item_reported_as_error_not_batch_failure(self):
        response = self.client.post('/api/v1/convert/batch/', {
            'conversions': [{'pair': 'USDIDR', 'amount': -5}],
        }, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertIn('error', response.data['results'][0])

    def test_non_object_item_reported_as_error(self):
        response = self.client.post('/api/v1/convert/batch/', {
            'conversions': ['USDIDR'],
        }, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertIn('error', response.data['results'][0])

    def test_missing_conversions_rejected(self):
        response = self.client.post('/api/v1/convert/batch/', {}, format='json')
        self.assertEqual(response.status_code, 400)

    def test_conversions_not_a_list_rejected(self):
        response = self.client.post('/api/v1/convert/batch/', {'conversions': 'USDIDR'}, format='json')
        self.assertEqual(response.status_code, 400)

    def test_empty_conversions_list_rejected(self):
        response = self.client.post('/api/v1/convert/batch/', {'conversions': []}, format='json')
        self.assertEqual(response.status_code, 400)

    def test_batch_over_max_size_rejected(self):
        response = self.client.post('/api/v1/convert/batch/', {
            'conversions': [{'pair': 'USDIDR'}] * 51,
        }, format='json')
        self.assertEqual(response.status_code, 400)

    def test_batch_at_max_size_accepted(self):
        response = self.client.post('/api/v1/convert/batch/', {
            'conversions': [{'pair': 'USDIDR'}] * 50,
        }, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['count'], 50)


@LOCMEM_CACHE
class HealthCheckViewTests(APITestCase):

    def setUp(self):
        _disable_throttling(self)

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
class OpenApiSchemaTests(APITestCase):
    """Regression coverage for #11: manually-parsed query params must be
    declared in the schema, not just work at runtime."""

    def setUp(self):
        _disable_throttling(self)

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

        all_rates_params = {
            p['name'] for p in schema['paths']['/api/v1/rates/']['get'].get('parameters', [])
        }
        self.assertEqual(all_rates_params, {'base'})

    def test_public_endpoints_declare_response_examples(self):
        """T1.4: an extend_schema `examples=[...]` list silently produces no
        examples in the schema unless a `responses=` serializer is also
        declared (drf-spectacular has nothing to attach the example to
        otherwise) — this pins that each public endpoint has both.
        """
        response = self.client.get('/api/schema/?format=json')
        schema = json.loads(response.content)

        endpoints_and_codes = [
            ('get', '/api/v1/rates/', '200'),
            ('get', '/api/v1/rates/{currency}/', '200'),
            ('get', '/api/v1/convert/', '200'),
            ('get', '/api/v1/rates/history/', '200'),
            ('get', '/api/v1/rates/fluctuation/', '200'),
            ('get', '/api/v1/health/', '200'),
            ('get', '/api/v1/health/', '503'),
            ('post', '/api/v1/convert/batch/', '200'),
        ]
        for method, path, code in endpoints_and_codes:
            response_schema = schema['paths'][path][method]['responses'][code]
            examples = response_schema.get('content', {}).get('application/json', {}).get('examples', {})
            self.assertTrue(examples, f'{method.upper()} {path} [{code}] has no response examples in the schema')

    def test_batch_convert_declares_request_body_and_examples(self):
        response = self.client.get('/api/schema/?format=json')
        schema = json.loads(response.content)

        request_body = schema['paths']['/api/v1/convert/batch/']['post']['requestBody']
        body_schema = request_body['content']['application/json']['schema']
        self.assertIn('conversions', body_schema.get('properties', {}))
        request_examples = request_body['content']['application/json'].get('examples', {})
        self.assertTrue(request_examples, 'POST /convert/batch/ has no request body examples in the schema')


FIXED_RATES_WITH_APAC = {
    'base': BASE_CURRENCY,
    'timestamp': '2026-01-01T00:00:00Z',
    'rates': {
        'EUR': 0.867, 'GBP': 0.743, 'JPY': 158.21, 'SGD': 1.28, 'IDR': 17936.3,
        'AUD': 1.42, 'KRW': 1423.48, 'PHP': 60.81,
    },
    'source': 'exchangerate-api.com',
    'expires_at': '2026-01-01T01:00:00Z',
}


@LOCMEM_CACHE
class APACCurrencyEndpointTests(APITestCase):
    """End-to-end coverage for the 9-currency APAC addition, per spec:
    new currencies must appear in /rates/, work as a base in
    /rates/{currency}/, and work in /convert/."""

    def setUp(self):
        _disable_throttling(self)
        patcher = patch.object(ExchangeRateService, 'get_rates', return_value=FIXED_RATES_WITH_APAC)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_new_currencies_appear_in_get_all_rates(self):
        response = self.client.get('/api/v1/rates/')
        self.assertEqual(response.status_code, 200)
        for currency in ('AUD', 'KRW', 'PHP'):
            self.assertIn(currency, response.data['rates'])
            self.assertNotEqual(response.data['rates'][currency], 0.0)

    def test_new_currency_can_be_base(self):
        response = self.client.get('/api/v1/rates/AUD/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['currency'], 'AUD')
        self.assertIn('USD', response.data['rate'])
        self.assertIn('IDR', response.data['rate'])

    def test_krw_as_base_does_not_collapse_targets(self):
        # KRW is ~1423/USD, the same low-value-per-unit shape as IDR/JPY —
        # exercises the same widening path #7 fixed for those.
        response = self.client.get('/api/v1/rates/KRW/')
        self.assertEqual(response.status_code, 200)
        self.assertNotEqual(response.data['rate']['EUR'], 0.0)

    def test_new_currency_usable_in_convert(self):
        response = self.client.get('/api/v1/convert/?pair=USDAUD&amount=100')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['to_currency'], 'AUD')
        self.assertEqual(response.data['result'], round(100 * 1.42, 2))

    def test_convert_between_two_new_currencies(self):
        response = self.client.get('/api/v1/convert/?pair=AUDPHP')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['from_currency'], 'AUD')
        self.assertEqual(response.data['to_currency'], 'PHP')
