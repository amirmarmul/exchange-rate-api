from datetime import timedelta

from django.utils import timezone
from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import AuthenticationFailed, PermissionDenied

from .models import APIKey, TRIAL_PERIOD_DAYS

API_KEY_HEADER = 'HTTP_X_API_KEY'


class APIKeyAuthentication(BaseAuthentication):
    """Resolves a User from the `X-API-Key` header.

    No header at all -> returns None, so the request proceeds as an
    anonymous guest (guest throttle rate applies). A header carrying an
    unknown/inactive key -> 401, never a silent fallback to guest. A valid
    key whose owner hasn't verified their email within the 7-day trial
    window -> 403, explicit rather than a quiet downgrade — both error
    cases follow the same "bad credential state is never silent" rule.
    """

    def authenticate(self, request):
        key = request.META.get(API_KEY_HEADER)
        if not key:
            return None

        try:
            api_key = APIKey.objects.select_related('user__profile').get(key=key, is_active=True)
        except APIKey.DoesNotExist:
            raise AuthenticationFailed('Invalid or inactive API key.')

        profile = api_key.user.profile
        trial_expired = (
            not profile.email_verified
            and timezone.now() > profile.registered_at + timedelta(days=TRIAL_PERIOD_DAYS)
        )
        if trial_expired:
            raise PermissionDenied({
                'error': 'email_verification_required',
                'detail': 'Verify your email to continue Starter access.',
            })

        return (api_key.user, api_key)

    def authenticate_header(self, request):
        # Required so a bad key maps to 401 rather than DRF's default
        # downgrade of AuthenticationFailed to 403 when this is left unset.
        return 'X-API-Key'
