"""Coverage for GET/POST /api/v1/internal/capture-health/ — the
CRON_SECRET-protected endpoint Vercel Cron hits daily to record a
HealthCheckLog row backing the public /status/ page.
"""
import json
from unittest.mock import patch

from django.test import override_settings
from rest_framework.test import APITestCase

from rates.models import HealthCheckLog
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
class CronHealthEndpointTests(APITestCase):

    def setUp(self):
        patcher = patch.object(ExchangeRateService, 'get_rates', return_value=FIXED_RATES)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_missing_secret_returns_401(self):
        response = self.client.get('/api/v1/internal/capture-health/')
        self.assertEqual(response.status_code, 401)
        self.assertEqual(HealthCheckLog.objects.count(), 0)

    def test_wrong_secret_returns_401(self):
        response = self.client.get(
            '/api/v1/internal/capture-health/', HTTP_AUTHORIZATION='Bearer not-the-secret'
        )
        self.assertEqual(response.status_code, 401)
        self.assertEqual(HealthCheckLog.objects.count(), 0)

    @override_settings(CRON_SECRET='')
    def test_unconfigured_secret_always_401s(self):
        response = self.client.get(
            '/api/v1/internal/capture-health/', HTTP_AUTHORIZATION='Bearer '
        )
        self.assertEqual(response.status_code, 401)

    def test_correct_secret_records_ok_check(self):
        response = self.client.get(
            '/api/v1/internal/capture-health/', HTTP_AUTHORIZATION='Bearer test-cron-secret'
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['status'], 'ok')
        self.assertEqual(HealthCheckLog.objects.count(), 1)
        log = HealthCheckLog.objects.get()
        self.assertEqual(log.status, 'ok')
        self.assertTrue(log.cache_healthy)
        self.assertEqual(log.source, 'exchangerate-api.com')

    def test_degraded_source_records_degraded_check(self):
        degraded_rates = {**FIXED_RATES, 'source': 'fallback'}
        with patch.object(ExchangeRateService, 'get_rates', return_value=degraded_rates):
            response = self.client.get(
                '/api/v1/internal/capture-health/', HTTP_AUTHORIZATION='Bearer test-cron-secret'
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['status'], 'degraded')
        self.assertEqual(HealthCheckLog.objects.get().status, 'degraded')

    def test_post_also_works(self):
        response = self.client.post(
            '/api/v1/internal/capture-health/', HTTP_AUTHORIZATION='Bearer test-cron-secret'
        )
        self.assertEqual(response.status_code, 200)

    def test_rerun_creates_a_second_row_not_upsert(self):
        # Unlike capture_todays_snapshots, this is an append-only audit log —
        # every trigger is a distinct recorded check, not one row per day.
        self.client.get('/api/v1/internal/capture-health/', HTTP_AUTHORIZATION='Bearer test-cron-secret')
        self.client.get('/api/v1/internal/capture-health/', HTTP_AUTHORIZATION='Bearer test-cron-secret')
        self.assertEqual(HealthCheckLog.objects.count(), 2)

    def test_not_throttled_even_after_many_hits(self):
        for _ in range(15):
            response = self.client.get(
                '/api/v1/internal/capture-health/', HTTP_AUTHORIZATION='Bearer test-cron-secret'
            )
            self.assertEqual(response.status_code, 200)

    def test_excluded_from_public_swagger_schema(self):
        response = self.client.get('/api/schema/?format=json')
        self.assertEqual(response.status_code, 200)
        schema = json.loads(response.content)
        self.assertNotIn('/api/v1/internal/capture-health/', schema['paths'])
