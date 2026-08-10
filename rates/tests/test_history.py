"""Coverage for the GET /api/v1/rates/history/ endpoint (issue: historical /
time-series rates) — series correctness, validation, and empty-range
handling. compute_history_series itself only reads RateSnapshot, so unlike
test_views.py these don't need to mock ExchangeRateService.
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


# See rates/tests/test_views.py for why override_settings can't disable
# throttling and this patches SimpleRateThrottle.allow_request directly instead.
def _disable_throttling(testcase):
    patcher = patch('rest_framework.throttling.SimpleRateThrottle.allow_request', return_value=True)
    patcher.start()
    testcase.addCleanup(patcher.stop)


@LOCMEM_CACHE
class RateHistoryViewTests(APITestCase):

    def setUp(self):
        _disable_throttling(self)
        self.today = date(2026, 8, 10)

    def _seed(self, currency, day, usd_rate, source='exchangerate-api.com'):
        RateSnapshot.objects.create(currency=currency, captured_date=day, usd_rate=usd_rate, source=source)

    def test_series_for_usd_base_target(self):
        for offset, rate in [(2, 16400.0), (1, 16450.0), (0, 16500.0)]:
            self._seed('IDR', self.today - timedelta(days=offset), rate)

        response = self.client.get(
            f'/api/v1/rates/history/?target=IDR&from={self.today - timedelta(days=2)}&to={self.today}'
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['base'], 'USD')
        self.assertEqual(response.data['target'], 'IDR')
        self.assertEqual(response.data['count'], 3)
        self.assertEqual(
            [(str(p['date']), p['rate']) for p in response.data['data']],
            [
                (str(self.today - timedelta(days=2)), 16400.0),
                (str(self.today - timedelta(days=1)), 16450.0),
                (str(self.today), 16500.0),
            ],
        )

    def test_cross_pair_needs_both_currencies_same_day(self):
        day = self.today
        self._seed('EUR', day, 0.9)
        self._seed('IDR', day, 16500.0)
        # A day with only one leg captured must be skipped, not guessed at.
        self._seed('IDR', day - timedelta(days=1), 16450.0)

        response = self.client.get(
            f'/api/v1/rates/history/?base=EUR&target=IDR&from={day - timedelta(days=1)}&to={day}'
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['count'], 1)
        self.assertEqual(str(response.data['data'][0]['date']), str(day))
        self.assertAlmostEqual(response.data['data'][0]['rate'], 16500.0 / 0.9, places=2)

    def test_default_range_is_last_30_days_ending_today(self):
        response = self.client.get('/api/v1/rates/history/?target=IDR')
        self.assertEqual(response.status_code, 200)
        today = timezone.now().date()
        expected_from = today - timedelta(days=DEFAULT_HISTORY_RANGE_DAYS)
        self.assertEqual(str(response.data['from_date']), str(expected_from))
        self.assertEqual(str(response.data['to_date']), str(today))

    def test_no_snapshots_yet_returns_empty_series_not_error(self):
        response = self.client.get('/api/v1/rates/history/?target=IDR')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['count'], 0)
        self.assertEqual(response.data['data'], [])

    def test_missing_target_returns_400(self):
        response = self.client.get('/api/v1/rates/history/')
        self.assertEqual(response.status_code, 400)

    def test_unsupported_currency_returns_400(self):
        response = self.client.get('/api/v1/rates/history/?target=ZZZ')
        self.assertEqual(response.status_code, 400)
        response = self.client.get('/api/v1/rates/history/?base=ZZZ&target=IDR')
        self.assertEqual(response.status_code, 400)

    def test_invalid_date_format_returns_400(self):
        response = self.client.get('/api/v1/rates/history/?target=IDR&from=not-a-date')
        self.assertEqual(response.status_code, 400)

    def test_from_after_to_returns_400(self):
        response = self.client.get(
            f'/api/v1/rates/history/?target=IDR&from={self.today}&to={self.today - timedelta(days=1)}'
        )
        self.assertEqual(response.status_code, 400)

    def test_range_exceeding_max_returns_400(self):
        too_far_back = self.today - timedelta(days=MAX_HISTORY_RANGE_DAYS + 1)
        response = self.client.get(
            f'/api/v1/rates/history/?target=IDR&from={too_far_back}&to={self.today}'
        )
        self.assertEqual(response.status_code, 400)

    def test_case_insensitive_currency_params(self):
        self._seed('IDR', self.today, 16500.0)
        response = self.client.get(
            f'/api/v1/rates/history/?base=usd&target=idr&from={self.today}&to={self.today}'
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['count'], 1)


@LOCMEM_CACHE
class RateHistorySchemaTests(APITestCase):
    """Regression coverage matching OpenApiSchemaTests in test_views.py: the
    manually-parsed base/target/from/to params must be declared in Swagger,
    not just work at runtime.
    """

    def setUp(self):
        _disable_throttling(self)

    def test_schema_declares_history_params(self):
        response = self.client.get('/api/schema/?format=json')
        self.assertEqual(response.status_code, 200)
        schema = json.loads(response.content)

        params = {
            p['name'] for p in schema['paths']['/api/v1/rates/history/']['get'].get('parameters', [])
        }
        self.assertEqual(params, {'base', 'target', 'from', 'to'})
