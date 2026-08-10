"""Integration coverage for Phase 1 tiered throttling on the existing rates
endpoints: guest vs. Starter, invalid key, and trial-lapse — extending the
LocMemCache isolation pattern already used in test_views.py.
"""
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase
from rest_framework.throttling import AnonRateThrottle, UserRateThrottle

from accounts.models import Profile, APIKey
from rates.services import ExchangeRateService, BASE_CURRENCY

FIXED_RATES = {
    'base': BASE_CURRENCY,
    'timestamp': '2026-01-01T00:00:00Z',
    'rates': {'EUR': 0.867, 'GBP': 0.743, 'JPY': 158.21, 'SGD': 1.28, 'IDR': 17936.3},
    'source': 'exchangerate-api.com',
    'expires_at': '2026-01-01T01:00:00Z',
}

LOCMEM_CACHE = override_settings(CACHES={
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}
})
# NOTE: override_settings(REST_FRAMEWORK={'DEFAULT_THROTTLE_RATES': ...}) does
# NOT work here — DRF resolves DEFAULT_THROTTLE_RATES into
# SimpleRateThrottle.THROTTLE_RATES once at process start (see the note in
# rates/tests/test_views.py), so it's deaf to per-test overrides. Patching
# each throttle class's `rate` attribute directly is what actually takes
# effect, and gives small, unambiguous numbers to assert on without needing
# dozens of requests per test. Started per-test rather than as a class
# decorator since unittest.mock.patch injects the mock as an extra
# positional arg into every test method when used that way.
def _set_small_tiered_rates(testcase):
    for throttle_class, rate in ((AnonRateThrottle, '2/hour'), (UserRateThrottle, '3/hour')):
        patcher = patch.object(throttle_class, 'rate', rate, create=True)
        patcher.start()
        testcase.addCleanup(patcher.stop)


@LOCMEM_CACHE
class TieredThrottleTests(APITestCase):

    def setUp(self):
        cache.clear()  # throttle counters persist across tests on a shared LocMemCache
        self.addCleanup(cache.clear)

        _set_small_tiered_rates(self)

        patcher = patch.object(ExchangeRateService, 'get_rates', return_value=FIXED_RATES)
        patcher.start()
        self.addCleanup(patcher.stop)

        self.user = User.objects.create(username='starter@example.com', email='starter@example.com')
        Profile.objects.create(user=self.user, email_verified=True)
        self.api_key = APIKey.objects.create(user=self.user)

    def test_guest_gets_anon_rate_then_429(self):
        for _ in range(2):
            self.assertEqual(self.client.get('/api/v1/rates/').status_code, 200)
        self.assertEqual(self.client.get('/api/v1/rates/').status_code, 429)

    def test_valid_key_gets_independent_higher_limit(self):
        # Exhaust the guest bucket first...
        for _ in range(2):
            self.client.get('/api/v1/rates/')
        self.assertEqual(self.client.get('/api/v1/rates/').status_code, 429)

        # ...an authenticated request is unaffected, counted separately by user pk.
        for _ in range(3):
            response = self.client.get('/api/v1/rates/', HTTP_X_API_KEY=self.api_key.key)
            self.assertEqual(response.status_code, 200)
        response = self.client.get('/api/v1/rates/', HTTP_X_API_KEY=self.api_key.key)
        self.assertEqual(response.status_code, 429)

    def test_invalid_key_returns_401_not_counted_as_guest(self):
        response = self.client.get('/api/v1/rates/', HTTP_X_API_KEY='not-a-real-key')
        self.assertEqual(response.status_code, 401)
        # The rejected request shouldn't have consumed a guest slot either.
        for _ in range(2):
            self.assertEqual(self.client.get('/api/v1/rates/').status_code, 200)

    def test_trial_lapsed_key_returns_403(self):
        lapsed_user = User.objects.create(username='lapsed@example.com', email='lapsed@example.com')
        Profile.objects.create(
            user=lapsed_user, email_verified=False,
            registered_at=timezone.now() - timedelta(days=8),
        )
        lapsed_key = APIKey.objects.create(user=lapsed_user)

        response = self.client.get('/api/v1/rates/', HTTP_X_API_KEY=lapsed_key.key)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.data['error'], 'email_verification_required')

    def test_unverified_key_within_trial_still_gets_starter_access(self):
        fresh_user = User.objects.create(username='fresh@example.com', email='fresh@example.com')
        Profile.objects.create(user=fresh_user, email_verified=False)  # registered_at defaults to now
        fresh_key = APIKey.objects.create(user=fresh_user)

        response = self.client.get('/api/v1/rates/', HTTP_X_API_KEY=fresh_key.key)
        self.assertEqual(response.status_code, 200)

    def test_convert_and_single_rate_endpoints_also_respect_tiering(self):
        response = self.client.get('/api/v1/convert/?pair=USDIDR', HTTP_X_API_KEY=self.api_key.key)
        self.assertEqual(response.status_code, 200)
        response = self.client.get('/api/v1/rates/EUR/', HTTP_X_API_KEY=self.api_key.key)
        self.assertEqual(response.status_code, 200)

    def test_history_endpoint_also_respects_tiering(self):
        for _ in range(2):
            self.assertEqual(self.client.get('/api/v1/rates/history/?target=IDR').status_code, 200)
        self.assertEqual(self.client.get('/api/v1/rates/history/?target=IDR').status_code, 429)

        for _ in range(3):
            response = self.client.get('/api/v1/rates/history/?target=IDR', HTTP_X_API_KEY=self.api_key.key)
            self.assertEqual(response.status_code, 200)

    def test_fluctuation_endpoint_also_respects_tiering(self):
        for _ in range(2):
            self.assertEqual(self.client.get('/api/v1/rates/fluctuation/?target=IDR').status_code, 200)
        self.assertEqual(self.client.get('/api/v1/rates/fluctuation/?target=IDR').status_code, 429)

        for _ in range(3):
            response = self.client.get('/api/v1/rates/fluctuation/?target=IDR', HTTP_X_API_KEY=self.api_key.key)
            self.assertEqual(response.status_code, 200)

    def test_batch_convert_endpoint_also_respects_tiering(self):
        body = {'conversions': [{'pair': 'USDIDR'}]}
        for _ in range(2):
            self.assertEqual(self.client.post('/api/v1/convert/batch/', body, format='json').status_code, 200)
        self.assertEqual(self.client.post('/api/v1/convert/batch/', body, format='json').status_code, 429)

        for _ in range(3):
            response = self.client.post(
                '/api/v1/convert/batch/', body, format='json', HTTP_X_API_KEY=self.api_key.key
            )
            self.assertEqual(response.status_code, 200)
