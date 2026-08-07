"""Unit tests for accounts/services.py."""
from django.contrib.auth.models import User
from django.test import TestCase

from accounts.models import APIKey, Profile
from accounts.services import EmailAlreadyRegistered, create_account, get_or_create_profile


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
