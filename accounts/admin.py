from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.models import User
from django.core.cache import cache
from django.utils.html import format_html
from datetime import datetime, timedelta

from .models import Profile, APIKey


def get_recent_usage_count(user):
    """Compute request count for a user in the last hour from throttle cache.

    DRF's UserRateThrottle stores request history in the cache. The cache key
    format is 'throttle_{scope}_{ident}', where scope='user' and ident is the
    user ID or API key depending on authentication type.

    For authenticated users accessing via API key, DRF resolves request.user
    but the throttle key may vary. This attempts to read the cache key format
    used by DRF's UserRateThrottle for this user.
    """
    # DRF UserRateThrottle uses cache key: 'throttle_{scope}_{ident}'
    # For an authenticated user, ident is typically the user ID
    cache_key = f'throttle_user_{user.id}'

    try:
        throttle_data = cache.get(cache_key)
        if throttle_data:
            # throttle_data is a tuple: (num_requests, throttle_reset_time)
            if isinstance(throttle_data, (tuple, list)) and len(throttle_data) >= 1:
                return int(throttle_data[0])
    except (ValueError, TypeError):
        pass

    # If cache is empty or data not found, return 0 (no recent requests tracked)
    return 0


class APIKeyInline(admin.TabularInline):
    model = APIKey
    fields = ('masked_key_display', 'created_at', 'is_active')
    readonly_fields = ('masked_key_display', 'created_at', 'key')
    extra = 0

    @admin.display(description='key')
    def masked_key_display(self, obj):
        return f'{obj.key[:8]}…' if obj else '—'

    def has_add_permission(self, request, obj=None):
        # Keys are issued via registration or regenerate, not added manually
        return False

    def has_delete_permission(self, request, obj=None):
        # Deactivate instead of deleting, via admin action
        return False


class ProfileInline(admin.StackedInline):
    model = Profile
    fields = ('tier', 'email_verified', 'registered_at')
    readonly_fields = ('registered_at',)
    extra = 0


class UserAdmin(BaseUserAdmin):
    inlines = (ProfileInline, APIKeyInline)
    # Keep existing UserAdmin fields, just add our inlines
    list_display = ('email', 'username', 'get_tier', 'is_active', 'date_joined')

    @admin.display(description='tier')
    def get_tier(self, obj):
        if hasattr(obj, 'profile'):
            return obj.profile.tier
        return '—'


# Unregister the default User admin and register our enhanced one
admin.site.unregister(User)
admin.site.register(User, UserAdmin)


@admin.register(Profile)
class ProfileAdmin(admin.ModelAdmin):
    list_display = ('user_email', 'tier', 'email_verified', 'recent_usage', 'registered_at')
    list_filter = ('tier', 'email_verified')
    search_fields = ('user__email', 'user__username')
    actions = ['promote_to_starter']

    @admin.display(description='email')
    def user_email(self, obj):
        return obj.user.email

    @admin.display(description='requests (1h)')
    def recent_usage(self, obj):
        count = get_recent_usage_count(obj.user)
        if obj.tier == Profile.TIER_STARTER:
            limit = 100
        else:
            limit = 10
        return format_html(
            '<span style="font-weight: bold;">{}</span> / {}',
            count, limit
        )

    @admin.action(
        description='Promote selected profiles to Starter tier',
        permissions=['change']
    )
    def promote_to_starter(self, request, queryset):
        updated = queryset.exclude(tier=Profile.TIER_STARTER).update(
            tier=Profile.TIER_STARTER
        )
        self.message_user(request, f'{updated} profile(s) promoted to Starter.')


@admin.register(APIKey)
class APIKeyAdmin(admin.ModelAdmin):
    list_display = ('user_email', 'masked_key', 'created_at', 'is_active', 'status_badge')
    list_filter = ('is_active', 'created_at')
    search_fields = ('user__email', 'user__username', 'key')
    actions = ['deactivate_keys']

    @admin.display(description='email')
    def user_email(self, obj):
        return obj.user.email

    @admin.display(description='key')
    def masked_key(self, obj):
        return f'{obj.key[:8]}…'

    @admin.display(description='status')
    def status_badge(self, obj):
        if obj.is_active:
            return format_html(
                '<span style="color: green; font-weight: bold;">●</span> Active'
            )
        return format_html(
            '<span style="color: gray; font-weight: bold;">●</span> Inactive'
        )

    @admin.action(
        description='Deactivate selected API keys',
        permissions=['change']
    )
    def deactivate_keys(self, request, queryset):
        updated = queryset.filter(is_active=True).update(is_active=False)
        self.message_user(request, f'{updated} API key(s) deactivated.')

    def has_add_permission(self, request):
        # Keys are issued via registration, not added manually
        return False

    def has_delete_permission(self, request, obj=None):
        # Deactivate instead of deleting to keep audit trail
        return False

    readonly_fields = ('key', 'created_at')
    fields = ('user', 'key', 'created_at', 'is_active')
