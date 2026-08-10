"""Coverage for GET/POST /api/v1/internal/capture-snapshot/ — the
CRON_SECRET-protected endpoint Vercel Cron hits daily since Vercel has no
worker that can run `manage.py capture_rate_snapshot` on a schedule.
"""
import json
from unittest.mock import patch

from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from rates.models import RateSnapshot
from rates.services import ExchangeRateService, BASE_CURRENCY

FIXED_RATES = {
    'base': BASE_CURRENCY,
    'timestamp': '2026-08-10T00:00:00Z',
    'rates': {'EUR': 0.9, 'GBP': 0.75, 'JPY': 150.0, 'SGD': 1.3, 'IDR': 16500.0},
    'source': 'exchangerate-api.com',
    'expires_at': '2026-08-10T01:00:00Z',
}

LOCMEM_CACHE = override_settings(CACHES={
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}
})


@LOCMEM_CACHE
@override_settings(CRON_SECRET='test-cron-secret')
class CronSnapshotEndpointTests(APITestCase):

    def setUp(self):
        patcher = patch.object(ExchangeRateService, 'get_rates', return_value=FIXED_RATES)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_missing_secret_returns_401(self):
        response = self.client.get('/api/v1/internal/capture-snapshot/')
        self.assertEqual(response.status_code, 401)
        self.assertEqual(RateSnapshot.objects.count(), 0)

    def test_wrong_secret_returns_401(self):
        response = self.client.get(
            '/api/v1/internal/capture-snapshot/', HTTP_AUTHORIZATION='Bearer not-the-secret'
        )
        self.assertEqual(response.status_code, 401)
        self.assertEqual(RateSnapshot.objects.count(), 0)

    @override_settings(CRON_SECRET='')
    def test_unconfigured_secret_always_401s(self):
        # Even a request with no Authorization header at all must not slip
        # through just because CRON_SECRET happens to be an empty string.
        response = self.client.get(
            '/api/v1/internal/capture-snapshot/', HTTP_AUTHORIZATION='Bearer '
        )
        self.assertEqual(response.status_code, 401)

    def test_correct_secret_captures_and_returns_summary(self):
        response = self.client.get(
            '/api/v1/internal/capture-snapshot/', HTTP_AUTHORIZATION='Bearer test-cron-secret'
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['created'], len(FIXED_RATES['rates']))
        self.assertEqual(response.data['updated'], 0)
        self.assertEqual(response.data['source'], 'exchangerate-api.com')
        self.assertEqual(str(response.data['captured_date']), str(timezone.now().date()))

        today = timezone.now().date()
        self.assertEqual(RateSnapshot.objects.filter(captured_date=today).count(), len(FIXED_RATES['rates']))

    def test_post_also_works(self):
        response = self.client.post(
            '/api/v1/internal/capture-snapshot/', HTTP_AUTHORIZATION='Bearer test-cron-secret'
        )
        self.assertEqual(response.status_code, 200)

    def test_rerun_same_day_updates_not_duplicates(self):
        self.client.get('/api/v1/internal/capture-snapshot/', HTTP_AUTHORIZATION='Bearer test-cron-secret')

        updated_rates = {**FIXED_RATES, 'rates': {**FIXED_RATES['rates'], 'IDR': 16600.0}}
        with patch.object(ExchangeRateService, 'get_rates', return_value=updated_rates):
            response = self.client.get(
                '/api/v1/internal/capture-snapshot/', HTTP_AUTHORIZATION='Bearer test-cron-secret'
            )

        self.assertEqual(response.data['created'], 0)
        self.assertEqual(response.data['updated'], len(FIXED_RATES['rates']))
        today = timezone.now().date()
        self.assertEqual(RateSnapshot.objects.filter(captured_date=today).count(), len(FIXED_RATES['rates']))
        self.assertEqual(RateSnapshot.objects.get(currency='IDR', captured_date=today).usd_rate, 16600.0)

    def test_not_throttled_even_after_many_hits(self):
        # AnonRateThrottle default is 10/hour; this endpoint must ignore it
        # entirely since it's an internal system trigger, not a guest call.
        for _ in range(15):
            response = self.client.get(
                '/api/v1/internal/capture-snapshot/', HTTP_AUTHORIZATION='Bearer test-cron-secret'
            )
            self.assertEqual(response.status_code, 200)

    def test_excluded_from_public_swagger_schema(self):
        response = self.client.get('/api/schema/?format=json')
        self.assertEqual(response.status_code, 200)
        schema = json.loads(response.content)
        self.assertNotIn('/api/v1/internal/capture-snapshot/', schema['paths'])
