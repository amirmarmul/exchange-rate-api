"""Integration tests for the web portal (accounts/portal.py) — plain Django
views, tested with Django's test Client rather than DRF's APIClient since
there's no DRF involved here.
"""
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core import mail, signing
from django.test import TestCase, override_settings
from django.utils import timezone

from accounts.models import Profile, APIKey
from accounts.services import LOGIN_SALT

LOCMEM_CACHE = override_settings(CACHES={
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}
})
# Same rationale as accounts/tests/test_views.py: override_settings can't
# touch DRF's baked-in throttle classes/rates, but the portal views aren't
# DRF views at all — they're plain Django views with no throttling attached,
# so nothing here needs disabling. Only used where a portal view internally
# calls into shared services that also power the throttled DRF endpoints.


@LOCMEM_CACHE
class LandingAndLlmsTxtTests(TestCase):

    def test_landing_page_loads(self):
        response = self.client.get('/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Exchange Rate API')

    def test_llms_txt_is_plain_text(self):
        response = self.client.get('/llms.txt')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'text/plain; charset=utf-8')
        self.assertIn(b'/api/v1/', response.content)


@LOCMEM_CACHE
class RegisterPageTests(TestCase):

    def test_get_shows_form(self):
        response = self.client.get('/accounts/register/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '<form')

    def test_post_creates_account_and_shows_key(self):
        response = self.client.post('/accounts/register/', {'email': 'webform@example.com'})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(User.objects.filter(email='webform@example.com').exists())
        user = User.objects.get(email='webform@example.com')
        key = APIKey.objects.get(user=user)
        self.assertContains(response, key.key)

    def test_post_sends_verification_email(self):
        self.client.post('/accounts/register/', {'email': 'webform2@example.com'})
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('webform2@example.com', mail.outbox[0].to)

    def test_duplicate_email_shows_error_not_500(self):
        self.client.post('/accounts/register/', {'email': 'dup-web@example.com'})
        response = self.client.post('/accounts/register/', {'email': 'dup-web@example.com'})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'already registered')

    def test_missing_email_shows_error(self):
        response = self.client.post('/accounts/register/', {})
        self.assertContains(response, 'Email is required')


@LOCMEM_CACHE
class LoginFlowTests(TestCase):

    def setUp(self):
        self.user = User.objects.create(username='login@example.com', email='login@example.com')
        Profile.objects.create(user=self.user)

    def test_get_shows_form(self):
        response = self.client.get('/accounts/login/')
        self.assertEqual(response.status_code, 200)

    def test_post_known_email_sends_link(self):
        response = self.client.post('/accounts/login/', {'email': 'login@example.com'})
        self.assertContains(response, 'login link was just sent')
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('login/confirm/', mail.outbox[0].body)

    def test_post_unknown_email_gives_same_message_no_enumeration(self):
        response = self.client.post('/accounts/login/', {'email': 'nobody@example.com'})
        self.assertContains(response, 'login link was just sent')
        self.assertEqual(len(mail.outbox), 0)  # nothing actually sent, just no different message

    def test_valid_token_logs_in_and_redirects_to_dashboard(self):
        token = signing.dumps({'user_id': self.user.pk}, salt=LOGIN_SALT)
        response = self.client.get(f'/accounts/login/confirm/{token}/')
        self.assertRedirects(response, '/accounts/dashboard/')
        self.assertEqual(int(self.client.session['_auth_user_id']), self.user.pk)

    def test_invalid_token_rejected(self):
        response = self.client.get('/accounts/login/confirm/garbage/')
        self.assertContains(response, 'invalid or has expired')

    def test_expired_token_rejected(self):
        with patch('django.core.signing.time.time', return_value=timezone.now().timestamp() - 1000):
            token = signing.dumps({'user_id': self.user.pk}, salt=LOGIN_SALT)
        response = self.client.get(f'/accounts/login/confirm/{token}/')
        self.assertContains(response, 'invalid or has expired')


@LOCMEM_CACHE
class DashboardAndKeyManagementTests(TestCase):

    def setUp(self):
        self.user = User.objects.create(username='dash@example.com', email='dash@example.com')
        Profile.objects.create(user=self.user, email_verified=True)
        self.key = APIKey.issue_for(self.user)

    def test_dashboard_requires_login(self):
        response = self.client.get('/accounts/dashboard/')
        self.assertEqual(response.status_code, 302)
        self.assertIn('/accounts/login/', response.url)

    def test_dashboard_shows_key_and_usage(self):
        self.client.force_login(self.user)
        response = self.client.get('/accounts/dashboard/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.key.key)
        self.assertContains(response, 'dash@example.com')

    def test_regenerate_key_issues_new_key_and_deactivates_old(self):
        self.client.force_login(self.user)
        old_key = self.key.key
        response = self.client.post('/accounts/regenerate-key/')
        self.assertRedirects(response, '/accounts/dashboard/')

        self.key.refresh_from_db()
        self.assertFalse(self.key.is_active)
        new_key = APIKey.objects.get(user=self.user, is_active=True)
        self.assertNotEqual(new_key.key, old_key)

    def test_regenerate_key_requires_login(self):
        response = self.client.post('/accounts/regenerate-key/')
        self.assertEqual(response.status_code, 302)

    def test_logout_ends_session(self):
        self.client.force_login(self.user)
        self.client.post('/accounts/logout/')
        response = self.client.get('/accounts/dashboard/')
        self.assertEqual(response.status_code, 302)


@LOCMEM_CACHE
class ProfilelessUserTests(TestCase):
    """Regression coverage: a User created outside create_account() — e.g.
    Django's createsuperuser — has no Profile row. The dashboard and
    regenerate-key views used to crash on request.user.profile instead of
    lazily backfilling one."""

    def setUp(self):
        self.user = User.objects.create_superuser('admin', 'admin@example.com', 'pw')
        self.assertFalse(hasattr(self.user, 'profile'))

    def test_dashboard_backfills_profile_and_key_instead_of_crashing(self):
        self.client.force_login(self.user)
        response = self.client.get('/accounts/dashboard/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'starter')

        self.user.refresh_from_db()
        self.assertTrue(hasattr(self.user, 'profile'))
        self.assertTrue(APIKey.objects.filter(user=self.user, is_active=True).exists())

    def test_regenerate_key_backfills_profile_instead_of_crashing(self):
        self.client.force_login(self.user)
        response = self.client.post('/accounts/regenerate-key/')
        self.assertRedirects(response, '/accounts/dashboard/')
        self.assertTrue(Profile.objects.filter(user=self.user).exists())
