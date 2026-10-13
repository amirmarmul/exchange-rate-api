"""Unit tests for rates/services.py: pure rate math plus the fetch/fallback chain."""
from unittest.mock import patch, Mock

from django.test import TestCase, override_settings

from rates.models import HealthCheckLog
from rates.services import (
    ExchangeRateService,
    FALLBACK_RATES,
    SUPPORTED_CURRENCIES,
    BASE_CURRENCY,
    LOW_PRECISION_CURRENCIES,
    rate_precision,
    compute_cross_rates,
    check_service_health,
    capture_health_check,
)

APAC_CURRENCIES = {'AUD', 'NZD', 'HKD', 'CNY', 'INR', 'KRW', 'MYR', 'THB', 'PHP'}

# Isolates cache-backed tests from the real Redis instance the dev container
# uses, so running tests never clobbers the live cached rates or throttle
# counters other people are curling against.
LOCMEM_CACHE = override_settings(CACHES={
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}
})


class RatePrecisionTests(TestCase):

    def test_low_precision_currencies_default_to_2dp(self):
        self.assertEqual(rate_precision('JPY'), 2)
        self.assertEqual(rate_precision('IDR'), 2)
        self.assertEqual(rate_precision('KRW'), 2)  # grouped with JPY/IDR: large value-per-unit

    def test_other_currencies_default_to_4dp(self):
        self.assertEqual(rate_precision('EUR'), 4)
        self.assertEqual(rate_precision('USD'), 4)

    def test_no_value_returns_baseline(self):
        self.assertEqual(rate_precision('EUR', value=None), 4)
        self.assertEqual(rate_precision('JPY', value=None), 2)

    def test_zero_value_returns_baseline(self):
        # 0 is falsy, so it's treated the same as "no value given" rather
        # than a magnitude to widen around.
        self.assertEqual(rate_precision('EUR', value=0), 4)

    def test_normal_magnitude_value_unaffected(self):
        # magnitude >= 0 (value >= 1) never widens past the baseline.
        self.assertEqual(rate_precision('EUR', value=158.21), 4)
        self.assertEqual(rate_precision('JPY', value=1.0), 2)

    def test_widens_small_magnitude_to_keep_significant_digits(self):
        # This is the case that used to round EUR to 0.0 when IDR was base.
        self.assertEqual(rate_precision('EUR', value=4.834e-05), 8)

    def test_widening_never_drops_below_baseline(self):
        # magnitude=-1 (0.1 <= value < 1) computes to exactly 4, which is
        # already >= both baselines, so the floor is what's actually visible
        # here rather than a reduction.
        self.assertEqual(rate_precision('EUR', value=0.867), 4)
        self.assertEqual(rate_precision('JPY', value=0.5), 4)


class ComputeCrossRatesTests(TestCase):

    def setUp(self):
        self.usd_rates = {
            'EUR': 0.867, 'GBP': 0.743, 'JPY': 158.21, 'SGD': 1.28,
            'IDR': 17936.3, BASE_CURRENCY: 1.0,
        }

    def test_cross_rate_math(self):
        result = compute_cross_rates(self.usd_rates, 'EUR')
        self.assertAlmostEqual(result['USD'], round(1.0 / 0.867, 4))
        self.assertAlmostEqual(result['GBP'], round(0.743 / 0.867, 4))

    def test_base_currency_excluded_from_result(self):
        result = compute_cross_rates(self.usd_rates, 'EUR')
        self.assertNotIn('EUR', result)

    def test_symbols_filter_restricts_targets(self):
        result = compute_cross_rates(self.usd_rates, 'EUR', currencies=['USD', 'IDR'])
        self.assertEqual(set(result.keys()), {'USD', 'IDR'})

    def test_low_value_base_does_not_collapse_targets_to_zero(self):
        result = compute_cross_rates(self.usd_rates, 'IDR')
        self.assertNotEqual(result['EUR'], 0.0)
        self.assertAlmostEqual(result['EUR'], 0.867 / 17936.3, places=8)


class ExchangeRateServiceConvertTests(TestCase):

    def setUp(self):
        self.rates = {
            'base': BASE_CURRENCY,
            'timestamp': '2026-01-01T00:00:00Z',
            'rates': {'EUR': 0.867, 'GBP': 0.743, 'JPY': 158.21, 'SGD': 1.28, 'IDR': 17936.3},
            'source': 'exchangerate-api.com',
            'expires_at': '2026-01-01T01:00:00Z',
        }
        patcher = patch.object(ExchangeRateService, 'get_rates', return_value=self.rates)
        self.mock_get_rates = patcher.start()
        self.addCleanup(patcher.stop)

    def test_convert_usd_to_target(self):
        result = ExchangeRateService.convert('USD', 'EUR', 100)
        self.assertEqual(result['result'], round(100 * 0.867, 2))
        self.assertEqual(result['rate'], 0.867)

    def test_convert_arbitrary_pair_not_involving_usd(self):
        result = ExchangeRateService.convert('EUR', 'IDR', 50)
        expected_rate = 17936.3 / 0.867
        self.assertAlmostEqual(result['rate'], expected_rate)
        self.assertEqual(result['result'], round(50 * expected_rate, 2))

    def test_convert_target_can_be_usd(self):
        # Previously rejected outright since `to` had to be in SUPPORTED_CURRENCIES,
        # which excluded USD.
        result = ExchangeRateService.convert('EUR', 'USD', 100)
        expected_rate = 1.0 / 0.867
        self.assertAlmostEqual(result['rate'], expected_rate)

    def test_convert_identity(self):
        result = ExchangeRateService.convert('USD', 'USD', 42)
        self.assertEqual(result['rate'], 1.0)
        self.assertEqual(result['result'], 42.0)

    def test_convert_unsupported_currency_returns_none(self):
        self.assertIsNone(ExchangeRateService.convert('USD', 'XXX', 10))
        self.assertIsNone(ExchangeRateService.convert('XXX', 'USD', 10))


@LOCMEM_CACHE
class ExchangeRateServiceFallbackChainTests(TestCase):

    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.addCleanup(cache.clear)

    def _mock_response(self, rates):
        response = Mock()
        response.raise_for_status = Mock()
        response.json.return_value = {'rates': rates}
        return response

    @patch('rates.services.requests.get')
    def test_primary_api_success(self, mock_get):
        mock_get.return_value = self._mock_response({'EUR': 0.9})
        rates = ExchangeRateService.get_rates()
        self.assertEqual(rates['source'], 'exchangerate-api.com')
        self.assertEqual(rates['rates']['EUR'], 0.9)
        mock_get.assert_called_once()

    @patch('rates.services.requests.get')
    def test_primary_fails_falls_back_to_secondary(self, mock_get):
        mock_get.side_effect = [
            Exception('primary down'),
            self._mock_response({'EUR': 0.95}),
        ]
        rates = ExchangeRateService.get_rates()
        self.assertEqual(rates['source'], 'open.er-api.com')
        self.assertEqual(rates['rates']['EUR'], 0.95)
        self.assertEqual(mock_get.call_count, 2)

    @patch('rates.services.requests.get')
    def test_both_apis_fail_uses_hardcoded_fallback(self, mock_get):
        mock_get.side_effect = Exception('all down')
        rates = ExchangeRateService.get_rates()
        self.assertEqual(rates['source'], 'fallback')
        self.assertEqual(rates['rates'], FALLBACK_RATES)

    @patch('rates.services.requests.get')
    def test_cached_result_skips_network_entirely(self, mock_get):
        mock_get.return_value = self._mock_response({'EUR': 0.9})
        ExchangeRateService.get_rates()
        mock_get.reset_mock()

        ExchangeRateService.get_rates()
        mock_get.assert_not_called()


@LOCMEM_CACHE
class OpenExchangeRatesSourceTests(TestCase):
    """OpenExchangeRates is preferred ahead of the keyless sources only when
    OPENEXCHANGERATES_APP_ID is configured; otherwise the chain is unchanged."""

    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.addCleanup(cache.clear)

    def _mock_response(self, rates):
        response = Mock()
        response.raise_for_status = Mock()
        response.json.return_value = {'rates': rates}
        return response

    @override_settings(OPENEXCHANGERATES_APP_ID='test-app-id')
    @patch('rates.services.requests.get')
    def test_openexchangerates_preferred_when_app_id_set(self, mock_get):
        mock_get.return_value = self._mock_response({'EUR': 0.88})
        rates = ExchangeRateService.get_rates()
        self.assertEqual(rates['source'], 'openexchangerates.org')
        self.assertEqual(rates['rates']['EUR'], 0.88)
        # First (and only) call hits the OXR endpoint with the app_id param.
        args, kwargs = mock_get.call_args
        self.assertEqual(args[0], ExchangeRateService.OPENEXCHANGERATES_API)
        self.assertEqual(kwargs['params'], {'app_id': 'test-app-id'})
        mock_get.assert_called_once()

    @override_settings(OPENEXCHANGERATES_APP_ID='test-app-id')
    @patch('rates.services.requests.get')
    def test_openexchangerates_failure_falls_back_to_keyless_primary(self, mock_get):
        mock_get.side_effect = [
            Exception('oxr down'),
            self._mock_response({'EUR': 0.9}),
        ]
        rates = ExchangeRateService.get_rates()
        self.assertEqual(rates['source'], 'exchangerate-api.com')
        self.assertEqual(mock_get.call_count, 2)

    @override_settings(OPENEXCHANGERATES_APP_ID='')
    @patch('rates.services.requests.get')
    def test_openexchangerates_skipped_when_app_id_unset(self, mock_get):
        mock_get.return_value = self._mock_response({'EUR': 0.9})
        rates = ExchangeRateService.get_rates()
        self.assertEqual(rates['source'], 'exchangerate-api.com')
        self.assertEqual(mock_get.call_args[0][0], ExchangeRateService.PRIMARY_API)
        mock_get.assert_called_once()


@LOCMEM_CACHE
class APACCurrencyExpansionTests(TestCase):
    """The 9-currency APAC addition: all 15 currencies must have a fallback
    value and be listed as supported, with KRW grouped for low precision
    like JPY/IDR."""

    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.addCleanup(cache.clear)

    def test_all_apac_currencies_have_fallback_values(self):
        for currency in APAC_CURRENCIES:
            self.assertIn(currency, FALLBACK_RATES)
            self.assertIn(currency, SUPPORTED_CURRENCIES)

    def test_krw_grouped_with_low_precision_currencies(self):
        self.assertIn('KRW', LOW_PRECISION_CURRENCIES)

    def test_other_new_currencies_use_default_precision(self):
        for currency in APAC_CURRENCIES - {'KRW'}:
            self.assertNotIn(currency, LOW_PRECISION_CURRENCIES)
            self.assertEqual(rate_precision(currency), 4)

    def test_fallback_chain_includes_new_currencies_when_all_apis_down(self):
        with patch('rates.services.requests.get') as mock_get:
            mock_get.side_effect = Exception('all down')
            rates = ExchangeRateService.get_rates()
        for currency in APAC_CURRENCIES:
            self.assertIn(currency, rates['rates'])
            self.assertGreater(rates['rates'][currency], 0)


# A sample of widely-used currencies that were previously filtered out by
# the old 15-entry allowlist, spanning several precision buckets.
SAMPLE_EXPANDED_CURRENCIES = {'CHF', 'MXN', 'ZAR', 'SEK', 'TRY', 'RUB', 'VND', 'BRL', 'CAD'}

# ISO 4217 currencies with no practical minor unit (T1.1 addition to
# LOW_PRECISION_CURRENCIES), disjoint from JPY/IDR/KRW.
ZERO_DECIMAL_CURRENCIES = {
    'BIF', 'CLP', 'DJF', 'GNF', 'ISK', 'KMF', 'PYG', 'RWF', 'UGX', 'VND', 'VUV', 'XAF', 'XOF', 'XPF',
}


@LOCMEM_CACHE
class CurrencyExpansionTests(TestCase):
    """T1.1: SUPPORTED_CURRENCIES driven by the full upstream currency set,
    not a 15-item allowlist."""

    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.addCleanup(cache.clear)

    def test_supported_currencies_exceeds_150(self):
        self.assertGreater(len(SUPPORTED_CURRENCIES), 150)
        self.assertEqual(len(SUPPORTED_CURRENCIES), len(FALLBACK_RATES))

    def test_sample_expanded_currencies_have_fallback_values(self):
        for currency in SAMPLE_EXPANDED_CURRENCIES:
            self.assertIn(currency, FALLBACK_RATES)
            self.assertIn(currency, SUPPORTED_CURRENCIES)
            self.assertGreater(FALLBACK_RATES[currency], 0)

    def test_zero_decimal_currencies_grouped_for_low_precision(self):
        for currency in ZERO_DECIMAL_CURRENCIES:
            self.assertIn(currency, LOW_PRECISION_CURRENCIES)
            self.assertEqual(rate_precision(currency), 2)

    def test_zero_decimal_currencies_disjoint_from_original_three(self):
        self.assertFalse(ZERO_DECIMAL_CURRENCIES & {'JPY', 'IDR', 'KRW'})

    def test_fallback_chain_includes_expanded_currencies_when_all_apis_down(self):
        with patch('rates.services.requests.get') as mock_get:
            mock_get.side_effect = Exception('all down')
            rates = ExchangeRateService.get_rates()
        for currency in SAMPLE_EXPANDED_CURRENCIES:
            self.assertIn(currency, rates['rates'])
            self.assertGreater(rates['rates'][currency], 0)


@LOCMEM_CACHE
class HealthCheckServiceTests(TestCase):
    """check_service_health/capture_health_check back both the live
    /health/ endpoint and the /status/ page's recorded history — see
    rates/views.py::health_check and views.py::capture_health_cron."""

    FIXED_RATES = {
        'base': BASE_CURRENCY, 'timestamp': '2026-08-10T00:00:00Z',
        'rates': {'EUR': 0.9}, 'source': 'exchangerate-api.com',
        'expires_at': '2026-08-10T01:00:00Z',
    }

    def test_ok_when_source_is_live(self):
        with patch.object(ExchangeRateService, 'get_rates', return_value=self.FIXED_RATES):
            result = check_service_health()
        self.assertEqual(result['status'], 'ok')
        self.assertTrue(result['cache_healthy'])
        self.assertEqual(result['source'], 'exchangerate-api.com')

    def test_degraded_when_source_is_fallback(self):
        degraded = {**self.FIXED_RATES, 'source': 'fallback'}
        with patch.object(ExchangeRateService, 'get_rates', return_value=degraded):
            result = check_service_health()
        self.assertEqual(result['status'], 'degraded')

    def test_capture_health_check_persists_a_log_row(self):
        with patch.object(ExchangeRateService, 'get_rates', return_value=self.FIXED_RATES):
            log = capture_health_check()
        self.assertEqual(HealthCheckLog.objects.count(), 1)
        self.assertEqual(log.status, 'ok')
        self.assertEqual(log.source, 'exchangerate-api.com')
