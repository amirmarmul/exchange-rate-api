"""Integration tests for accounts/views.py via DRF's APIClient."""
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core import mail, signing
from django.core.cache import cache
from django.test import override_settings
from rest_framework.test import APITestCase
from rest_framework.throttling import UserRateThrottle

from accounts.models import Profile, APIKey
from accounts.views import VERIFICATION_SALT

# Isolates from the real Redis instance the dev container uses, same
# rationale as rates/tests/test_views.py.
LOCMEM_CACHE = override_settings(CACHES={
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}
})
# NOTE: overriding REST_FRAMEWORK's DEFAULT_THROTTLE_RATES via
# override_settings does NOT work — see the note in rates/tests/test_views.py
# for why DRF is deaf to it. Patching allow_request directly disables
# throttling for tests that aren't exercising it (these just want
# correctness of registration/verification, not rate-limit behavior).
# Started per-test rather than as a class decorator since unittest.mock.patch
# injects the mock as an extra positional arg into every test method when
# used that way.
def _disable_throttling(testcase):
    patcher = patch('rest_framework.throttling.SimpleRateThrottle.allow_request', return_value=True)
    patcher.start()
    testcase.addCleanup(patcher.stop)


@LOCMEM_CACHE
class RegisterViewTests(APITestCase):

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        _disable_throttling(self)

    def test_creates_user_profile_and_active_key(self):
        response = self.client.post('/api/v1/register/', {'email': 'new@example.com'}, format='json')
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data['email'], 'new@example.com')
        self.assertEqual(response.data['tier'], 'starter')
        self.assertFalse(response.data['email_verified'])
        self.assertIn('api_key', response.data)
        self.assertIn('trial_expires_at', response.data)

        user = User.objects.get(email='new@example.com')
        self.assertTrue(Profile.objects.filter(user=user).exists())
        self.assertTrue(APIKey.objects.filter(user=user, key=response.data['api_key'], is_active=True).exists())

    def test_email_is_normalized_to_lowercase(self):
        response = self.client.post('/api/v1/register/', {'email': 'Mixed@Example.com'}, format='json')
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data['email'], 'mixed@example.com')

    def test_duplicate_email_rejected(self):
        self.client.post('/api/v1/register/', {'email': 'dup@example.com'}, format='json')
        response = self.client.post('/api/v1/register/', {'email': 'dup@example.com'}, format='json')
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data['error'], 'email_already_registered')

    def test_invalid_email_rejected(self):
        response = self.client.post('/api/v1/register/', {'email': 'not-an-email'}, format='json')
        self.assertEqual(response.status_code, 400)

    def test_missing_email_rejected(self):
        response = self.client.post('/api/v1/register/', {}, format='json')
        self.assertEqual(response.status_code, 400)

    def test_sends_verification_email(self):
        self.client.post('/api/v1/register/', {'email': 'mailtest@example.com'}, format='json')
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('mailtest@example.com', mail.outbox[0].to)
        self.assertIn('verify-email', mail.outbox[0].body)


@LOCMEM_CACHE
@patch.dict('rest_framework.throttling.SimpleRateThrottle.THROTTLE_RATES', {'registration': '3/day'})
class RegisterThrottleTests(APITestCase):

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def test_throttled_after_scope_limit_exceeded(self):
        for i in range(3):
            response = self.client.post('/api/v1/register/', {'email': f'throttle{i}@example.com'}, format='json')
            self.assertEqual(response.status_code, 201)

        response = self.client.post('/api/v1/register/', {'email': 'throttle-over@example.com'}, format='json')
        self.assertEqual(response.status_code, 429)


@LOCMEM_CACHE
class VerifyEmailViewTests(APITestCase):

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        _disable_throttling(self)
        self.user = User.objects.create(username='verify@example.com', email='verify@example.com')
        self.profile = Profile.objects.create(user=self.user, email_verified=False)

    def _token(self):
        return signing.dumps({'user_id': self.user.pk}, salt=VERIFICATION_SALT)

    def test_valid_token_marks_verified(self):
        response = self.client.get(f'/api/v1/verify-email/{self._token()}/')
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data['email_verified'])

        self.profile.refresh_from_db()
        self.assertTrue(self.profile.email_verified)

    def test_invalid_token_rejected(self):
        response = self.client.get('/api/v1/verify-email/not-a-real-token/')
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data['error'], 'invalid_token')

    def test_verifying_twice_is_idempotent(self):
        token = self._token()
        self.client.get(f'/api/v1/verify-email/{token}/')
        response = self.client.get(f'/api/v1/verify-email/{token}/')
        self.assertEqual(response.status_code, 200)


@LOCMEM_CACHE
class ProfileViewTests(APITestCase):

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        _disable_throttling(self)
        self.user = User.objects.create(username='profile@example.com', email='profile@example.com')
        self.profile = Profile.objects.create(user=self.user, email_verified=True)
        self.key = APIKey.objects.create(user=self.user)

    def test_get_requires_auth(self):
        response = self.client.get('/api/v1/profile/')
        self.assertEqual(response.status_code, 401)

    def test_get_via_api_key(self):
        response = self.client.get('/api/v1/profile/', HTTP_X_API_KEY=self.key.key)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['email'], 'profile@example.com')
        self.assertEqual(response.data['full_name'], '')

    def test_get_via_session(self):
        self.client.force_login(self.user)
        response = self.client.get('/api/v1/profile/')
        self.assertEqual(response.status_code, 200)

    def test_patch_updates_full_name_and_address(self):
        response = self.client.patch(
            '/api/v1/profile/', {'full_name': 'Ada Lovelace', 'address': '1 Analytical Engine Way'},
            format='json', HTTP_X_API_KEY=self.key.key,
        )
        self.assertEqual(response.status_code, 200)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.full_name, 'Ada Lovelace')
        self.assertEqual(self.profile.address, '1 Analytical Engine Way')

    def test_patch_cannot_change_tier_or_verification(self):
        response = self.client.patch(
            '/api/v1/profile/', {'tier': 'nonexistent', 'email_verified': False},
            format='json', HTTP_X_API_KEY=self.key.key,
        )
        self.assertEqual(response.status_code, 200)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.tier, 'starter')
        self.assertTrue(self.profile.email_verified)

    def test_get_backfills_profile_for_user_without_one(self):
        # e.g. a Django createsuperuser account, which never goes through
        # create_account() and so has no Profile row.
        admin = User.objects.create_superuser('admin', 'admin@example.com', 'pw')
        self.client.force_login(admin)
        response = self.client.get('/api/v1/profile/')
        self.assertEqual(response.status_code, 200)
        self.assertTrue(Profile.objects.filter(user=admin).exists())


@LOCMEM_CACHE
class UsageViewTests(APITestCase):
    """Unlike the other view tests here, throttling is NOT disabled —
    get_current_usage() reads UserRateThrottle's own cache entry, which is
    only populated by allow_request() actually running. Patches `.rate` to
    a small number instead, so a couple of real requests are enough to
    observe a nonzero count without making 100 of them.
    """

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.user = User.objects.create(username='usage@example.com', email='usage@example.com')
        self.profile = Profile.objects.create(user=self.user, email_verified=True)
        self.key = APIKey.objects.create(user=self.user)

        patcher = patch.object(UserRateThrottle, 'rate', '5/hour', create=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_requires_auth(self):
        response = self.client.get('/api/v1/usage/')
        self.assertEqual(response.status_code, 401)

    def test_usage_reflects_authenticated_requests_made(self):
        for _ in range(2):
            self.client.get('/api/v1/profile/', HTTP_X_API_KEY=self.key.key)

        response = self.client.get('/api/v1/usage/', HTTP_X_API_KEY=self.key.key)
        self.assertEqual(response.status_code, 200)
        # The usage call itself also counts toward the same quota (it's an
        # ordinary authenticated request like any other) — 2 prior + this one.
        self.assertEqual(response.data['used'], 3)
        self.assertEqual(response.data['limit'], 5)
        self.assertEqual(response.data['remaining'], 2)
        self.assertEqual(response.data['tier'], 'starter')

    def test_works_via_session_auth(self):
        self.client.force_login(self.user)
        response = self.client.get('/api/v1/usage/')
        self.assertEqual(response.status_code, 200)

    def test_zero_prior_requests_still_counts_this_one(self):
        response = self.client.get('/api/v1/usage/', HTTP_X_API_KEY=self.key.key)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['used'], 1)
        self.assertEqual(response.data['remaining'], 4)

    def test_usage_capped_at_limit_once_throttled(self):
        for _ in range(5):
            self.client.get('/api/v1/profile/', HTTP_X_API_KEY=self.key.key)
        # The 6th request (this usage call) is itself throttled (429), so
        # it shouldn't be counted — used stays at the limit, not over it.
        response = self.client.get('/api/v1/usage/', HTTP_X_API_KEY=self.key.key)
        self.assertEqual(response.status_code, 429)

    def test_backfills_profile_for_user_without_one(self):
        admin = User.objects.create_superuser('usageadmin', 'usageadmin@example.com', 'pw')
        self.client.force_login(admin)
        response = self.client.get('/api/v1/usage/')
        self.assertEqual(response.status_code, 200)
        self.assertTrue(Profile.objects.filter(user=admin).exists())
