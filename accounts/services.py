"""Account creation and email-sending logic shared by the JSON API
(accounts/views.py) and the web portal (accounts/portal.py), so the portal's
register/login pages are thin wrappers rather than a separate implementation.
"""
from django.conf import settings
from django.contrib.auth.models import User
from django.core import signing
from django.core.mail import send_mail
from django.urls import reverse

from .models import Profile, APIKey, TRIAL_PERIOD_DAYS

VERIFICATION_SALT = 'accounts.email-verification'
LOGIN_SALT = 'accounts.magic-login'
LOGIN_LINK_MAX_AGE = 900  # 15 minutes — unlike the verification link, this grants a session


class EmailAlreadyRegistered(Exception):
    pass


def create_account(email):
    """Create a User + Profile + initial APIKey for `email`.

    Raises EmailAlreadyRegistered if the email is already in use — callers
    decide how to surface that (JSON 400 vs. a form error).
    """
    if User.objects.filter(email__iexact=email).exists():
        raise EmailAlreadyRegistered(email)

    user = User.objects.create(username=email, email=email)
    user.set_unusable_password()
    user.save()

    profile = Profile.objects.create(user=user)
    api_key = APIKey.issue_for(user)
    return user, profile, api_key


def get_or_create_profile(user):
    """Any authenticated Django user should be able to use the portal/API,
    including one created outside create_account() (e.g. Django's own
    `createsuperuser`, which has no Profile row). Lazily backfills a Profile
    — and an API key if the user has never had one — the first time they're
    needed, instead of the dashboard/profile views crashing on a missing
    OneToOneField.
    """
    profile, created = Profile.objects.get_or_create(user=user)
    if created and not APIKey.objects.filter(user=user).exists():
        APIKey.issue_for(user)
    return profile


def send_verification_email(request, user):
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


def send_login_link_email(request, user):
    token = signing.dumps({'user_id': user.pk}, salt=LOGIN_SALT)
    login_url = request.build_absolute_uri(reverse('portal-login-confirm', args=[token]))
    minutes = LOGIN_LINK_MAX_AGE // 60
    send_mail(
        subject='Your Exchange Rate API login link',
        message=f'Log in (this link expires in {minutes} minutes):\n\n{login_url}',
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[user.email],
    )
