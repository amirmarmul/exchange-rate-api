"""Coverage for the ensure_admin management command — idempotent admin
bootstrap for hosts like Vercel with no shell to run createsuperuser.
"""
import os
from io import StringIO
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase

from accounts.models import Profile

ADMIN_EMAIL = 'admin@example.com'
ADMIN_PASSWORD = 'a-strong-admin-password'


def _run():
    call_command('ensure_admin', stdout=StringIO())


class EnsureAdminNoopTests(TestCase):

    @patch.dict(os.environ, {}, clear=False)
    def test_noop_when_both_env_vars_unset(self):
        os.environ.pop('ADMIN_EMAIL', None)
        os.environ.pop('ADMIN_PASSWORD', None)
        _run()
        self.assertEqual(User.objects.count(), 0)

    @patch.dict(os.environ, {'ADMIN_EMAIL': ADMIN_EMAIL}, clear=False)
    def test_noop_when_password_unset(self):
        os.environ.pop('ADMIN_PASSWORD', None)
        _run()
        self.assertEqual(User.objects.count(), 0)

    @patch.dict(os.environ, {'ADMIN_PASSWORD': ADMIN_PASSWORD}, clear=False)
    def test_noop_when_email_unset(self):
        os.environ.pop('ADMIN_EMAIL', None)
        _run()
        self.assertEqual(User.objects.count(), 0)


@patch.dict(os.environ, {'ADMIN_EMAIL': ADMIN_EMAIL, 'ADMIN_PASSWORD': ADMIN_PASSWORD})
class EnsureAdminCreatesSuperuserTests(TestCase):

    def test_creates_superuser_with_verified_profile(self):
        _run()

        user = User.objects.get(email=ADMIN_EMAIL)
        self.assertTrue(user.is_staff)
        self.assertTrue(user.is_superuser)
        self.assertTrue(user.check_password(ADMIN_PASSWORD))

        profile = Profile.objects.get(user=user)
        self.assertTrue(profile.email_verified)

    def test_rerun_is_idempotent_and_does_not_reset_password(self):
        _run()
        user = User.objects.get(email=ADMIN_EMAIL)
        original_hash = user.password

        with patch.dict(os.environ, {'ADMIN_PASSWORD': 'a-different-password'}):
            _run()

        self.assertEqual(User.objects.filter(email=ADMIN_EMAIL).count(), 1)
        user.refresh_from_db()
        self.assertEqual(user.password, original_hash)
        self.assertTrue(user.check_password(ADMIN_PASSWORD))
        self.assertFalse(user.check_password('a-different-password'))


@patch.dict(os.environ, {'ADMIN_EMAIL': ADMIN_EMAIL, 'ADMIN_PASSWORD': ADMIN_PASSWORD})
class EnsureAdminPromotesExistingUserTests(TestCase):

    def test_existing_non_admin_user_promoted_without_password_reset(self):
        user = User.objects.create(username=ADMIN_EMAIL, email=ADMIN_EMAIL, is_staff=False, is_superuser=False)
        user.set_password('original-password')
        user.save()
        original_hash = user.password

        _run()

        user.refresh_from_db()
        self.assertTrue(user.is_staff)
        self.assertTrue(user.is_superuser)
        self.assertEqual(user.password, original_hash)
        self.assertTrue(user.check_password('original-password'))

        profile = Profile.objects.get(user=user)
        self.assertTrue(profile.email_verified)

    def test_existing_admin_user_untouched(self):
        user = User.objects.create(username=ADMIN_EMAIL, email=ADMIN_EMAIL, is_staff=True, is_superuser=True)
        user.set_password('original-password')
        user.save()
        Profile.objects.create(user=user, email_verified=True)
        original_hash = user.password

        _run()

        user.refresh_from_db()
        self.assertEqual(user.password, original_hash)
        self.assertEqual(User.objects.count(), 1)
