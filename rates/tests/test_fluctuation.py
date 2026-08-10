"""Coverage for the GET /api/v1/rates/fluctuation/ endpoint (issue: T1.5
fluctuation/change endpoint) — math, validation, and empty-range handling.
Mirrors rates/tests/test_history.py, since compute_fluctuation is built on
top of compute_history_series and shares its query parsing/validation.
"""
import json
from datetime import date, timedelta
from unittest.mock import patch

from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from rates.models import RateSnapshot
from rates.views import DEFAULT_HISTORY_RANGE_DAYS, MAX_HISTORY_RANGE_DAYS

LOCMEM_CACHE = override_settings(CACHES={
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}
})


def _disable_throttling(testcase):
    patcher = patch('rest_framework.throttling.SimpleRateThrottle.allow_request', return_value=True)
    patcher.start()
    testcase.addCleanup(patcher.stop)


@LOCMEM_CACHE
class RateFluctuationViewTests(APITestCase):

    def setUp(self):
        _disable_throttling(self)
        self.today = date(2026, 8, 10)

    def _seed(self, currency, day, usd_rate, source='exchangerate-api.com'):
        RateSnapshot.objects.create(currency=currency, captured_date=day, usd_rate=usd_rate, source=source)

    def test_fluctuation_for_usd_base_target(self):
        for offset, rate in [(2, 16400.0), (1, 16450.0), (0, 16500.0)]:
            self._seed('IDR', self.today - timedelta(days=offset), rate)

        response = self.client.get(
            f'/api/v1/rates/fluctuation/?target=IDR&from={self.today - timedelta(days=2)}&to={self.today}'
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['base'], 'USD')
        self.assertEqual(response.data['target'], 'IDR')
        self.assertEqual(str(response.data['start_date']), str(self.today - timedelta(days=2)))
        self.assertEqual(str(response.data['end_date']), str(self.today))
        self.assertEqual(response.data['start_rate'], 16400.0)
        self.assertEqual(response.data['end_rate'], 16500.0)
        self.assertEqual(response.data['change'], 100.0)
        self.assertAlmostEqual(response.data['change_pct'], 100.0 / 16400.0 * 100, places=2)

    def test_negative_change_when_rate_drops(self):
        self._seed('IDR', self.today - timedelta(days=1), 16500.0)
        self._seed('IDR', self.today, 16400.0)

        response = self.client.get(
            f'/api/v1/rates/fluctuation/?target=IDR&from={self.today - timedelta(days=1)}&to={self.today}'
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['change'], -100.0)
        self.assertLess(response.data['change_pct'], 0)

    def test_single_snapshot_in_range_has_zero_change(self):
        self._seed('IDR', self.today, 16500.0)

        response = self.client.get(
            f'/api/v1/rates/fluctuation/?target=IDR&from={self.today}&to={self.today}'
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['start_rate'], response.data['end_rate'])
        self.assertEqual(response.data['change'], 0)
        self.assertEqual(response.data['change_pct'], 0)

    def test_cross_pair_needs_both_currencies_same_day(self):
        day = self.today
        self._seed('EUR', day, 0.9)
        self._seed('IDR', day, 16500.0)
        # A day with only one leg captured must be skipped, not guessed at,
        # so it can't become the fluctuation's start point.
        self._seed('IDR', day - timedelta(days=1), 16450.0)

        response = self.client.get(
            f'/api/v1/rates/fluctuation/?base=EUR&target=IDR&from={day - timedelta(days=1)}&to={day}'
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(str(response.data['start_date']), str(day))
        self.assertEqual(str(response.data['end_date']), str(day))
        self.assertAlmostEqual(response.data['start_rate'], 16500.0 / 0.9, places=2)

    def test_default_range_is_last_30_days_ending_today(self):
        response = self.client.get('/api/v1/rates/fluctuation/?target=IDR')
        self.assertEqual(response.status_code, 200)
        today = timezone.now().date()
        expected_from = today - timedelta(days=DEFAULT_HISTORY_RANGE_DAYS)
        self.assertEqual(str(response.data['from_date']), str(expected_from))
        self.assertEqual(str(response.data['to_date']), str(today))

    def test_no_snapshots_yet_returns_nulls_not_error(self):
        response = self.client.get('/api/v1/rates/fluctuation/?target=IDR')
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.data['start_date'])
        self.assertIsNone(response.data['end_date'])
        self.assertIsNone(response.data['start_rate'])
        self.assertIsNone(response.data['end_rate'])
        self.assertIsNone(response.data['change'])
        self.assertIsNone(response.data['change_pct'])

    def test_missing_target_returns_400(self):
        response = self.client.get('/api/v1/rates/fluctuation/')
        self.assertEqual(response.status_code, 400)

    def test_unsupported_currency_returns_400(self):
        response = self.client.get('/api/v1/rates/fluctuation/?target=ZZZ')
        self.assertEqual(response.status_code, 400)
        response = self.client.get('/api/v1/rates/fluctuation/?base=ZZZ&target=IDR')
        self.assertEqual(response.status_code, 400)

    def test_invalid_date_format_returns_400(self):
        response = self.client.get('/api/v1/rates/fluctuation/?target=IDR&from=not-a-date')
        self.assertEqual(response.status_code, 400)

    def test_from_after_to_returns_400(self):
        response = self.client.get(
            f'/api/v1/rates/fluctuation/?target=IDR&from={self.today}&to={self.today - timedelta(days=1)}'
        )
        self.assertEqual(response.status_code, 400)

    def test_range_exceeding_max_returns_400(self):
        too_far_back = self.today - timedelta(days=MAX_HISTORY_RANGE_DAYS + 1)
        response = self.client.get(
            f'/api/v1/rates/fluctuation/?target=IDR&from={too_far_back}&to={self.today}'
        )
        self.assertEqual(response.status_code, 400)

    def test_case_insensitive_currency_params(self):
        self._seed('IDR', self.today, 16500.0)
        response = self.client.get(
            f'/api/v1/rates/fluctuation/?base=usd&target=idr&from={self.today}&to={self.today}'
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['start_rate'], 16500.0)


@LOCMEM_CACHE
class RateFluctuationSchemaTests(APITestCase):
    """Regression coverage matching RateHistorySchemaTests: the manually
    parsed base/target/from/to params must be declared in Swagger, not just
    work at runtime.
    """

    def setUp(self):
        _disable_throttling(self)

    def test_schema_declares_fluctuation_params(self):
        response = self.client.get('/api/schema/?format=json')
        self.assertEqual(response.status_code, 200)
        schema = json.loads(response.content)

        params = {
            p['name'] for p in schema['paths']['/api/v1/rates/fluctuation/']['get'].get('parameters', [])
        }
        self.assertEqual(params, {'base', 'target', 'from', 'to'})
