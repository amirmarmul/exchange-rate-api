"""Unit tests for accounts/services.py."""
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.throttling import UserRateThrottle

from accounts.models import APIKey, Profile
from accounts.services import EmailAlreadyRegistered, create_account, get_current_usage, get_or_create_profile

# Isolates from the real Redis instance the dev container uses, same
# rationale as accounts/tests/test_views.py.
LOCMEM_CACHE = override_settings(CACHES={
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}
})


class CreateAccountTests(TestCase):

    def test_creates_user_profile_and_key(self):
        user, profile, api_key = create_account('new@example.com')
        self.assertEqual(user.email, 'new@example.com')
        self.assertFalse(user.has_usable_password())
        self.assertEqual(profile.user, user)
        self.assertTrue(api_key.is_active)

    def test_duplicate_email_raises(self):
        create_account('dup@example.com')
        with self.assertRaises(EmailAlreadyRegistered):
            create_account('dup@example.com')

    def test_duplicate_email_case_insensitive(self):
        create_account('case@example.com')
        with self.assertRaises(EmailAlreadyRegistered):
            create_account('Case@Example.com')


class GetOrCreateProfileTests(TestCase):

    def test_creates_profile_and_key_for_user_without_one(self):
        user = User.objects.create_superuser('admin', 'admin@example.com', 'pw')
        self.assertFalse(hasattr(user, 'profile'))

        profile = get_or_create_profile(user)

        self.assertEqual(profile.user, user)
        self.assertEqual(profile.tier, Profile.TIER_STARTER)
        self.assertTrue(APIKey.objects.filter(user=user, is_active=True).exists())

    def test_returns_existing_profile_without_duplicating(self):
        user, existing_profile, existing_key = create_account('has-one@example.com')

        profile = get_or_create_profile(user)

        self.assertEqual(profile.pk, existing_profile.pk)
        self.assertEqual(APIKey.objects.filter(user=user).count(), 1)
        self.assertEqual(APIKey.objects.get(user=user).key, existing_key.key)

    def test_does_not_issue_extra_key_if_one_already_exists(self):
        # Edge case: a Profile-less user who somehow already has a key
        # (shouldn't happen via normal flows, but the helper shouldn't
        # double-issue if it does).
        user = User.objects.create_superuser('admin2', 'admin2@example.com', 'pw')
        pre_existing_key = APIKey.objects.create(user=user)

        get_or_create_profile(user)

        self.assertEqual(APIKey.objects.filter(user=user).count(), 1)
        self.assertEqual(APIKey.objects.get(user=user).key, pre_existing_key.key)


@LOCMEM_CACHE
class GetCurrentUsageTests(TestCase):

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.user, _, _ = create_account('usage-service@example.com')

    def test_no_history_returns_zero_used(self):
        usage = get_current_usage(self.user)
        self.assertEqual(usage, {'used': 0, 'limit': 100})

    def test_reads_the_same_cache_key_userratethrottle_writes(self):
        throttle = UserRateThrottle()
        cache_key = throttle.cache_format % {'scope': throttle.scope, 'ident': self.user.pk}
        cache.set(cache_key, [1000.0, 1001.0, 1002.0], 3600)

        usage = get_current_usage(self.user)
        self.assertEqual(usage['used'], 3)

    def test_limit_reflects_configured_user_rate(self):
        usage = get_current_usage(self.user)
        num_requests, _duration = UserRateThrottle().parse_rate(UserRateThrottle().rate)
        self.assertEqual(usage['limit'], num_requests)

    def test_different_users_have_independent_usage(self):
        other_user, _, _ = create_account('usage-other@example.com')
        throttle = UserRateThrottle()
        cache.set(
            throttle.cache_format % {'scope': throttle.scope, 'ident': self.user.pk},
            [1000.0], 3600,
        )

        self.assertEqual(get_current_usage(self.user)['used'], 1)
        self.assertEqual(get_current_usage(other_user)['used'], 0)
