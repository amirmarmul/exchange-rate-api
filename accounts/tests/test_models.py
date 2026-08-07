from django.contrib.auth.models import User
from django.test import TestCase

from accounts.models import APIKey


class APIKeyIssueForTests(TestCase):

    def setUp(self):
        self.user = User.objects.create(username='u@example.com', email='u@example.com')

    def test_issue_for_creates_active_key(self):
        key = APIKey.issue_for(self.user)
        self.assertTrue(key.is_active)
        self.assertEqual(key.user, self.user)

    def test_issue_for_deactivates_previous_key(self):
        first = APIKey.issue_for(self.user)
        second = APIKey.issue_for(self.user)

        first.refresh_from_db()
        self.assertFalse(first.is_active)
        self.assertTrue(second.is_active)
        self.assertNotEqual(first.key, second.key)

    def test_only_one_active_key_survives_multiple_issues(self):
        APIKey.issue_for(self.user)
        APIKey.issue_for(self.user)
        APIKey.issue_for(self.user)
        active_count = APIKey.objects.filter(user=self.user, is_active=True).count()
        self.assertEqual(active_count, 1)
