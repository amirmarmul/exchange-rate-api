"""Plain Django views for the web portal: register/login/dashboard/logout.

No DRF here by design — this is server-rendered HTML for a human in a
browser, not a JSON API surface. It calls into accounts/services.py for the
actual account-creation/email logic, the same functions accounts/views.py's
JSON endpoints use, so there's exactly one implementation of "create an
account" and "send a login link."
"""
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.core import signing
from django.core.cache import cache
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from .models import APIKey
from .serializers import ProfileSerializer
from .services import (
    EmailAlreadyRegistered, LOGIN_LINK_MAX_AGE, LOGIN_SALT,
    create_account, get_or_create_profile, send_login_link_email, send_verification_email,
)

STATUS_HISTORY_DAYS = 30


def landing(request):
    return render(request, 'accounts/landing.html')


def status_page(request):
    from rates.models import HealthCheckLog
    from rates.services import check_service_health

    current = check_service_health()

    since = timezone.now() - timedelta(days=STATUS_HISTORY_DAYS)
    history = HealthCheckLog.objects.filter(checked_at__gte=since)
    total = history.count()
    ok_count = history.filter(status='ok').count()
    uptime_pct = round((ok_count / total) * 100, 2) if total else None

    return render(request, 'accounts/status.html', {
        'current': current,
        'uptime_pct': uptime_pct,
        'history_days': STATUS_HISTORY_DAYS,
        'checks': history.order_by('-checked_at')[:30],
    })


def llms_txt(request):
    # An explicit content_type overrides Django's default charset-append
    # behavior, so the em dashes in the template were served with no
    # declared charset and browsers guessed Latin-1, mangling them.
    return render(request, 'accounts/llms.txt', content_type='text/plain; charset=utf-8')


def register_page(request):
    if request.method != 'POST':
        return render(request, 'accounts/register.html')

    email = request.POST.get('email', '').strip().lower()
    if not email:
        return render(request, 'accounts/register.html', {'error': 'Email is required.'})

    try:
        user, profile, api_key = create_account(email)
    except EmailAlreadyRegistered:
        return render(request, 'accounts/register.html', {
            'error': 'This email is already registered. Try logging in instead.',
        })

    send_verification_email(request, user)
    return render(request, 'accounts/register.html', {'api_key': api_key.key, 'email': email})


def login_page(request):
    if request.method != 'POST':
        return render(request, 'accounts/login.html')

    email = request.POST.get('email', '').strip().lower()
    # Always show the same message regardless of whether the email is
    # registered — avoids leaking which emails have accounts.
    user = User.objects.filter(email__iexact=email).first()
    if user:
        send_login_link_email(request, user)
    return render(request, 'accounts/login.html', {'sent': True, 'email': email})


def login_confirm(request, token):
    try:
        data = signing.loads(token, salt=LOGIN_SALT, max_age=LOGIN_LINK_MAX_AGE)
        user = User.objects.get(pk=data['user_id'])
    except (signing.BadSignature, signing.SignatureExpired, User.DoesNotExist):
        return render(request, 'accounts/login.html', {
            'error': 'This login link is invalid or has expired. Request a new one below.',
        })

    login(request, user, backend='django.contrib.auth.backends.ModelBackend')
    return redirect('portal-dashboard')


@login_required
def dashboard(request):
    profile = get_or_create_profile(request.user)
    active_key = request.user.api_keys.filter(is_active=True).first()
    return render(request, 'accounts/dashboard.html', {
        'profile': ProfileSerializer(profile).data,
        'api_key': active_key.key if active_key else None,
        'usage': _current_usage(request.user),
    })


@login_required
@require_POST
def update_profile(request):
    # Same ProfileSerializer GET/PATCH /api/v1/profile/ uses — one
    # implementation of "update a profile," not a parallel one for the form.
    profile = get_or_create_profile(request.user)
    serializer = ProfileSerializer(profile, data=request.POST, partial=True)
    if serializer.is_valid():
        serializer.save()
        messages.success(request, 'Profile updated.')
    else:
        messages.error(request, 'Could not update profile — please check the values and try again.')
    return redirect('portal-dashboard')


@login_required
@require_POST
def regenerate_key(request):
    get_or_create_profile(request.user)
    APIKey.issue_for(request.user)
    return redirect('portal-dashboard')


@login_required
@require_POST
def logout_view(request):
    logout(request)
    return redirect('landing')


def _current_usage(user):
    """Reads the same cache key DRF's UserRateThrottle writes to, rather than
    keeping a second counter — see rates' DEFAULT_THROTTLE_CLASSES for why
    UserRateThrottle keys authenticated requests by user pk.
    """
    from rest_framework.throttling import UserRateThrottle

    throttle = UserRateThrottle()
    cache_key = throttle.cache_format % {'scope': throttle.scope, 'ident': user.pk}
    history = cache.get(cache_key, [])
    num_requests, _duration = throttle.parse_rate(throttle.rate)
    return {'used': len(history), 'limit': num_requests}
