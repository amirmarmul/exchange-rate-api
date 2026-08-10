import os

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

from accounts.services import get_or_create_profile


class Command(BaseCommand):
    """Idempotently ensure an admin superuser exists, for hosts like Vercel
    with no shell to run `createsuperuser` interactively.

    Deliberately NOT `createsuperuser --noinput`: that errors if the user
    already exists, which would fail every subsequent build. Safe to run on
    every deploy — existing users are promoted to staff/superuser and given
    a Profile if missing, but their password is never touched, so a manual
    password change via /admin/ survives the next redeploy.
    """
    help = 'Create/promote the admin superuser from ADMIN_EMAIL/ADMIN_PASSWORD env vars.'

    def handle(self, *args, **options):
        email = os.environ.get('ADMIN_EMAIL', '')
        password = os.environ.get('ADMIN_PASSWORD', '')

        if not email or not password:
            self.stdout.write('ensure_admin: ADMIN_EMAIL/ADMIN_PASSWORD not set, skipping.')
            return

        User = get_user_model()
        user = User.objects.filter(email__iexact=email).first()

        if user is None:
            user = User.objects.create_superuser(username=email, email=email, password=password)
            profile = get_or_create_profile(user)
            profile.email_verified = True
            profile.save()
            self.stdout.write(self.style.SUCCESS(f'ensure_admin: created superuser {email}.'))
            return

        changed = False
        if not user.is_staff:
            user.is_staff = True
            changed = True
        if not user.is_superuser:
            user.is_superuser = True
            changed = True
        if changed:
            user.save()

        profile = get_or_create_profile(user)
        if not profile.email_verified:
            profile.email_verified = True
            profile.save()

        self.stdout.write(self.style.SUCCESS(f'ensure_admin: {email} already exists, ensured admin state.'))
