import secrets

from django.conf import settings
from django.db import models
from django.utils import timezone

# Grace period an unverified account keeps Starter access for before it's
# gated behind email verification (Section 4b of the tiering PRD).
TRIAL_PERIOD_DAYS = 7


class Profile(models.Model):
    """Per-user tier state. Guests have no row here — only registered users do."""

    TIER_STARTER = 'starter'
    TIER_CHOICES = [
        (TIER_STARTER, 'Starter'),
    ]

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='profile')
    tier = models.CharField(max_length=20, choices=TIER_CHOICES, default=TIER_STARTER)
    email_verified = models.BooleanField(default=False)
    registered_at = models.DateTimeField(default=timezone.now)
    # Deliberately not collected at registration (Amir: keep registration to
    # just email) — filled in later via PATCH /api/v1/profile/ or the portal.
    full_name = models.CharField(max_length=150, blank=True, default='')
    address = models.TextField(blank=True, default='')

    def __str__(self):
        return f'{self.user.email} ({self.tier})'


def _generate_key():
    return secrets.token_urlsafe(32)


class APIKey(models.Model):
    """Exactly one active key per user for MVP; regenerating deactivates the old row
    instead of deleting it, so there's an audit trail."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='api_keys')
    key = models.CharField(max_length=64, unique=True, default=_generate_key)
    created_at = models.DateTimeField(auto_now_add=True)
    is_active = models.BooleanField(default=True)

    def __str__(self):
        return f'{self.key[:8]}... ({self.user.email})'

    @classmethod
    def issue_for(cls, user):
        """Deactivate any existing active key(s) for `user` and issue a fresh one."""
        cls.objects.filter(user=user, is_active=True).update(is_active=False)
        return cls.objects.create(user=user)
