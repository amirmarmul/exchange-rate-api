"""Unit tests for accounts/authentication.py, calling authenticate() directly
against a minimal stand-in request rather than going through the full view
stack — this class only ever touches request.META.
"""
from datetime import timedelta
from unittest.mock import Mock

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone
from rest_framework.exceptions import AuthenticationFailed, PermissionDenied

from accounts.authentication import APIKeyAuthentication, API_KEY_HEADER
from accounts.models import Profile, APIKey


def _request_with_key(key):
    return Mock(META={API_KEY_HEADER: key} if key else {})


class APIKeyAuthenticationTests(TestCase):

    def setUp(self):
        self.auth = APIKeyAuthentication()
        self.user = User.objects.create(username='u@example.com', email='u@example.com')

    def test_no_header_returns_none(self):
        self.assertIsNone(self.auth.authenticate(_request_with_key(None)))

    def test_unknown_key_raises_authentication_failed(self):
        with self.assertRaises(AuthenticationFailed):
            self.auth.authenticate(_request_with_key('does-not-exist'))

    def test_inactive_key_raises_authentication_failed(self):
        Profile.objects.create(user=self.user, email_verified=True)
        key = APIKey.objects.create(user=self.user, is_active=False)
        with self.assertRaises(AuthenticationFailed):
            self.auth.authenticate(_request_with_key(key.key))

    def test_verified_user_authenticates(self):
        Profile.objects.create(user=self.user, email_verified=True)
        key = APIKey.objects.create(user=self.user)
        result = self.auth.authenticate(_request_with_key(key.key))
        self.assertEqual(result, (self.user, key))

    def test_unverified_within_trial_authenticates(self):
        Profile.objects.create(user=self.user, email_verified=False)  # registered_at defaults to now
        key = APIKey.objects.create(user=self.user)
        result = self.auth.authenticate(_request_with_key(key.key))
        self.assertEqual(result, (self.user, key))

    def test_unverified_past_trial_raises_permission_denied(self):
        Profile.objects.create(
            user=self.user, email_verified=False,
            registered_at=timezone.now() - timedelta(days=8),
        )
        key = APIKey.objects.create(user=self.user)
        with self.assertRaises(PermissionDenied):
            self.auth.authenticate(_request_with_key(key.key))

    def test_verified_past_trial_still_authenticates(self):
        # Verifying at any point lifts the trial gate permanently.
        Profile.objects.create(
            user=self.user, email_verified=True,
            registered_at=timezone.now() - timedelta(days=30),
        )
        key = APIKey.objects.create(user=self.user)
        result = self.auth.authenticate(_request_with_key(key.key))
        self.assertEqual(result, (self.user, key))

    def test_authenticate_header_is_set(self):
        # Required for AuthenticationFailed to map to 401 rather than DRF's
        # default downgrade to 403 when no auth header is advertised.
        self.assertTrue(self.auth.authenticate_header(_request_with_key(None)))
