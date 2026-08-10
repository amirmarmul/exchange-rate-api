from datetime import timedelta

from django.core import signing

from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from drf_spectacular.utils import extend_schema

from .models import Profile, TRIAL_PERIOD_DAYS
from .serializers import RegisterSerializer, RegisterResponseSerializer, ProfileSerializer, UsageSerializer
from .services import (
    EmailAlreadyRegistered, create_account, get_current_usage, get_or_create_profile,
    send_verification_email, VERIFICATION_SALT,
)


class RegisterView(APIView):
    """POST /api/v1/register/ — email-only self-serve registration.

    Returns an API key immediately (Starter tier, unverified). No auth
    required to call this, and it's throttled on its own scope rather than
    the guest/Starter rates, since it's a distinct abuse surface (account
    creation) from the rate-lookup endpoints.
    """
    authentication_classes = []
    permission_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'registration'

    @extend_schema(request=RegisterSerializer, responses=RegisterResponseSerializer)
    def post(self, request):
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data['email']

        try:
            user, profile, api_key = create_account(email)
        except EmailAlreadyRegistered:
            return Response(
                {'error': 'email_already_registered', 'detail': 'This email is already registered.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        send_verification_email(request, user)

        response = RegisterResponseSerializer({
            'email': user.email,
            'api_key': api_key.key,
            'tier': profile.tier,
            'email_verified': profile.email_verified,
            'trial_expires_at': profile.registered_at + timedelta(days=TRIAL_PERIOD_DAYS),
        })
        return Response(response.data, status=status.HTTP_201_CREATED)


class ProfileView(APIView):
    """GET/PATCH /api/v1/profile/ — the additional fields deliberately kept
    out of registration (Amir: keep registration to just email; add
    everything else here). Works for either an API-key caller or a
    session-authenticated portal user, since both authenticators are
    registered globally — no trial-lapse gate here, unlike the rate-lookup
    endpoints: managing your own account (including verifying it) has to
    stay reachable even if Starter API access is currently gated.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(ProfileSerializer(get_or_create_profile(request.user)).data)

    def patch(self, request):
        serializer = ProfileSerializer(get_or_create_profile(request.user), data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


class UsageView(APIView):
    """GET /api/v1/usage/ — current-hour request usage vs the Starter tier
    limit. Works for either an API-key caller or a session-authenticated
    portal user, same as ProfileView. Backed by get_current_usage(), which
    reads DRF's own UserRateThrottle cache entry rather than a second
    counter, so calling this adds no extra tracking on the hot request
    path — it does count toward that same quota, though, like any other
    authenticated call.
    """
    permission_classes = [IsAuthenticated]

    @extend_schema(responses=UsageSerializer)
    def get(self, request):
        profile = get_or_create_profile(request.user)
        usage = get_current_usage(request.user)
        serializer = UsageSerializer({
            'tier': profile.tier,
            'used': usage['used'],
            'limit': usage['limit'],
            'remaining': max(0, usage['limit'] - usage['used']),
        })
        return Response(serializer.data)


class VerifyEmailView(APIView):
    """GET /api/v1/verify-email/<token>/ — the link sent at registration.

    The token doesn't expire on its own (no max_age check) — only the
    7-day trial window computed from `registered_at` matters, and
    verifying is meant to work whether it's day 1 or day 30.

    Given its own throttle scope rather than the default guest rate: this
    is a one-time link click, not a rate-lookup call, and it shouldn't
    compete with — or get blocked by — a user's ordinary API usage burning
    through the same anonymous quota.
    """
    authentication_classes = []
    permission_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'email-verification'

    def get(self, request, token):
        try:
            data = signing.loads(token, salt=VERIFICATION_SALT)
            profile = Profile.objects.get(user_id=data['user_id'])
        except (signing.BadSignature, Profile.DoesNotExist):
            return Response(
                {'error': 'invalid_token', 'detail': 'This verification link is invalid.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        profile.email_verified = True
        profile.save(update_fields=['email_verified'])
        return Response({'email': profile.user.email, 'email_verified': True})
