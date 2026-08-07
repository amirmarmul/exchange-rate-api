from django.contrib import admin
from .models import Profile, APIKey


@admin.register(Profile)
class ProfileAdmin(admin.ModelAdmin):
    list_display = ('user', 'tier', 'email_verified', 'registered_at')
    list_filter = ('tier', 'email_verified')
    search_fields = ('user__email', 'user__username')


@admin.register(APIKey)
class APIKeyAdmin(admin.ModelAdmin):
    list_display = ('user', 'masked_key', 'created_at', 'is_active')
    list_filter = ('is_active',)
    search_fields = ('user__email', 'user__username')

    @admin.display(description='key')
    def masked_key(self, obj):
        return f'{obj.key[:8]}…'
