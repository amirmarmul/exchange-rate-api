"""Integration tests for the web portal (accounts/portal.py) — plain Django
views, tested with Django's test Client rather than DRF's APIClient since
there's no DRF involved here.
"""
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core import mail, signing
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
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

    def test_landing_links_to_mcp_page_not_raw_github(self):
        response = self.client.get('/')
        self.assertContains(response, '/mcp/')
        self.assertNotContains(response, 'github.com/amirmarmul/exchange-rate-api/tree/master/mcp_server')

    def test_llms_txt_links_to_mcp_page_not_raw_github(self):
        response = self.client.get('/llms.txt')
        self.assertIn(b'/mcp/', response.content)
        self.assertNotIn(b'github.com/amirmarmul/exchange-rate-api/tree/master/mcp_server', response.content)

    def test_landing_frames_three_ways_to_use(self):
        response = self.client.get('/')
        for heading in ('Human', 'Agent — HTTP', 'Agent — MCP'):
            self.assertContains(response, heading)


class MCPPageTests(TestCase):

    def test_loads(self):
        response = self.client.get('/mcp/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'MCP Server')

    def test_lists_all_four_tools(self):
        response = self.client.get('/mcp/')
        for tool in ('get_rates', 'convert', 'get_history', 'get_fluctuation'):
            self.assertContains(response, f'<code>{tool}</code>')

    def test_shows_copy_paste_client_config(self):
        response = self.client.get('/mcp/')
        self.assertContains(response, 'mcpServers')
        self.assertContains(response, 'EXCHANGE_RATE_API_KEY')
        self.assertContains(response, 'mcp_server/server.py')

    def test_links_to_registration_for_api_key(self):
        response = self.client.get('/mcp/')
        self.assertContains(response, reverse('portal-register'))

    def test_nav_links_to_mcp_page(self):
        response = self.client.get('/')
        self.assertContains(response, reverse('mcp-page'))

    def test_shows_rest_api_section(self):
        response = self.client.get('/mcp/')
        self.assertContains(response, 'REST API')
        self.assertContains(response, 'Authentication')

    def test_shows_guest_vs_key_curl_examples(self):
        response = self.client.get('/mcp/')
        self.assertContains(response, 'X-API-Key')
        self.assertContains(response, '/api/v1/rates/')

    def test_lists_all_rest_endpoints(self):
        response = self.client.get('/mcp/')
        for path in (
            '/api/v1/rates/', '/api/v1/convert/', '/api/v1/convert/batch/',
            '/api/v1/rates/history/', '/api/v1/rates/fluctuation/',
            '/api/v1/health/', '/api/v1/usage/', '/api/v1/register/', '/api/v1/profile/',
        ):
            self.assertContains(response, path)

    def test_links_to_swagger_redoc_postman_schema(self):
        response = self.client.get('/mcp/')
        self.assertContains(response, '/swagger/')
        self.assertContains(response, '/redoc/')
        self.assertContains(response, '/api/schema/')
        self.assertContains(response, 'postman/exchange-rate-api.postman_collection.json')


@LOCMEM_CACHE
class StatusPageTests(TestCase):
    """rates.models.HealthCheckLog / rates.services.check_service_health
    back this page — imported lazily here since these tests exercise the
    portal route, not the rates app directly."""

    def tearDown(self):
        # LocMemCache's default location is shared process-wide, not
        # per-TestCase — without this, an earlier test's cached rates leak
        # into the next one's check_service_health() call (same gotcha
        # rates/tests/test_views.py::HealthCheckViewTests works around).
        cache.clear()

    def test_loads_with_no_history_yet(self):
        response = self.client.get('/status/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'No recorded checks yet')
        self.assertContains(response, 'No history recorded yet')

    def test_shows_operational_when_live_source(self):
        from rates.services import ExchangeRateService
        FIXED_RATES = {
            'base': 'USD', 'timestamp': '2026-08-10T00:00:00Z',
            'rates': {'EUR': 0.9}, 'source': 'exchangerate-api.com',
            'expires_at': '2026-08-10T01:00:00Z',
        }
        with patch.object(ExchangeRateService, 'get_rates', return_value=FIXED_RATES):
            response = self.client.get('/status/')
        self.assertContains(response, 'Operational')

    def test_shows_degraded_when_fallback_source(self):
        from rates.services import ExchangeRateService
        DEGRADED_RATES = {
            'base': 'USD', 'timestamp': '2026-08-10T00:00:00Z',
            'rates': {'EUR': 0.9}, 'source': 'fallback',
            'expires_at': '2026-08-10T01:00:00Z',
        }
        with patch.object(ExchangeRateService, 'get_rates', return_value=DEGRADED_RATES):
            response = self.client.get('/status/')
        self.assertContains(response, 'Degraded')

    def test_uptime_percentage_reflects_recorded_history(self):
        from rates.models import HealthCheckLog
        HealthCheckLog.objects.create(status='ok', cache_healthy=True, source='exchangerate-api.com')
        HealthCheckLog.objects.create(status='ok', cache_healthy=True, source='exchangerate-api.com')
        HealthCheckLog.objects.create(status='degraded', cache_healthy=False, source='fallback')

        response = self.client.get('/status/')
        self.assertContains(response, '66.67%')

    def test_history_outside_window_is_excluded(self):
        from rates.models import HealthCheckLog
        stale = HealthCheckLog.objects.create(status='ok', cache_healthy=True, source='exchangerate-api.com')
        HealthCheckLog.objects.filter(pk=stale.pk).update(checked_at=timezone.now() - timedelta(days=45))

        response = self.client.get('/status/')
        self.assertContains(response, 'No recorded checks yet')

    def test_linked_from_landing_and_nav(self):
        response = self.client.get('/')
        self.assertContains(response, 'href="/status/"')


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


@LOCMEM_CACHE
class ProfileFormTests(TestCase):
    """The dashboard's real HTML form for updating full_name/address —
    replaces the old 'call the API yourself' instruction, per Amir's
    request that human users on the HTML page get an actual form."""

    def setUp(self):
        self.user = User.objects.create(username='formuser@example.com', email='formuser@example.com')
        self.profile = Profile.objects.create(user=self.user, email_verified=True)

    def test_dashboard_shows_prefilled_form(self):
        self.profile.full_name = 'Existing Name'
        self.profile.address = 'Existing Address'
        self.profile.save()

        self.client.force_login(self.user)
        response = self.client.get('/accounts/dashboard/')
        self.assertContains(response, 'Existing Name')
        self.assertContains(response, 'Existing Address')
        self.assertContains(response, '<form method="post" action="/accounts/profile/"')

    def test_dashboard_profile_section_links_to_llms_txt_not_swagger(self):
        # The page's nav bar legitimately links to /swagger/ ("API docs") —
        # this checks the Profile section specifically stopped telling
        # human users to go call the API themselves via Swagger.
        self.client.force_login(self.user)
        response = self.client.get('/accounts/dashboard/')
        content = response.content.decode()
        profile_section = content.split('<h2>Profile</h2>', 1)[1]
        self.assertIn('/llms.txt', profile_section)
        self.assertNotIn('/swagger/', profile_section)

    def test_submitting_form_updates_profile_and_shows_confirmation(self):
        self.client.force_login(self.user)
        response = self.client.post('/accounts/profile/', {
            'full_name': 'Ada Lovelace', 'address': '1 Analytical Engine Way',
        }, follow=True)

        self.profile.refresh_from_db()
        self.assertEqual(self.profile.full_name, 'Ada Lovelace')
        self.assertEqual(self.profile.address, '1 Analytical Engine Way')
        self.assertContains(response, 'Profile updated')

    def test_update_profile_requires_login(self):
        response = self.client.post('/accounts/profile/', {'full_name': 'X'})
        self.assertEqual(response.status_code, 302)
        self.assertIn('/accounts/login/', response.url)

    def test_update_profile_requires_post(self):
        self.client.force_login(self.user)
        response = self.client.get('/accounts/profile/')
        self.assertEqual(response.status_code, 405)

    def test_invalid_value_shows_error_and_does_not_save(self):
        self.client.force_login(self.user)
        response = self.client.post('/accounts/profile/', {
            'full_name': 'A' * 200,  # exceeds max_length=150
        }, follow=True)

        self.profile.refresh_from_db()
        self.assertEqual(self.profile.full_name, '')
        self.assertContains(response, 'Could not update profile')

    def test_update_profile_backfills_profile_for_user_without_one(self):
        admin = User.objects.create_superuser('admin2', 'admin2@example.com', 'pw')
        self.client.force_login(admin)
        response = self.client.post('/accounts/profile/', {'full_name': 'Admin Name'}, follow=True)
        self.assertContains(response, 'Profile updated')
        self.assertEqual(Profile.objects.get(user=admin).full_name, 'Admin Name')
