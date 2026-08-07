from datetime import timedelta

from django.contrib.auth.models import User
from django.core import signing
from django.core.mail import send_mail
from django.conf import settings
from django.urls import reverse

from rest_framework import status
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from drf_spectacular.utils import extend_schema

from .models import Profile, APIKey, TRIAL_PERIOD_DAYS
from .serializers import RegisterSerializer, RegisterResponseSerializer

VERIFICATION_SALT = 'accounts.email-verification'


def _send_verification_email(request, user):
    token = signing.dumps({'user_id': user.pk}, salt=VERIFICATION_SALT)
    verify_url = request.build_absolute_uri(reverse('verify-email', args=[token]))
    send_mail(
        subject='Verify your Exchange Rate API email',
        message=(
            'Verify your email to keep Starter-tier access beyond the '
            f'{TRIAL_PERIOD_DAYS}-day trial:\n\n{verify_url}'
        ),
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[user.email],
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

        if User.objects.filter(email__iexact=email).exists():
            return Response(
                {'error': 'email_already_registered', 'detail': 'This email is already registered.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        user = User.objects.create(username=email, email=email)
        user.set_unusable_password()
        user.save()

        profile = Profile.objects.create(user=user)
        api_key = APIKey.issue_for(user)

        _send_verification_email(request, user)

        response = RegisterResponseSerializer({
            'email': user.email,
            'api_key': api_key.key,
            'tier': profile.tier,
            'email_verified': profile.email_verified,
            'trial_expires_at': profile.registered_at + timedelta(days=TRIAL_PERIOD_DAYS),
        })
        return Response(response.data, status=status.HTTP_201_CREATED)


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
