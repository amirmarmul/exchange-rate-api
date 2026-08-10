from rest_framework import serializers

from .models import Profile


class RegisterSerializer(serializers.Serializer):
    email = serializers.EmailField()

    def validate_email(self, value):
        return value.strip().lower()


class RegisterResponseSerializer(serializers.Serializer):
    email = serializers.EmailField()
    api_key = serializers.CharField()
    tier = serializers.CharField()
    email_verified = serializers.BooleanField()
    trial_expires_at = serializers.DateTimeField()


class ProfileSerializer(serializers.ModelSerializer):
    email = serializers.EmailField(source='user.email', read_only=True)

    class Meta:
        model = Profile
        fields = ['email', 'full_name', 'address', 'tier', 'email_verified', 'registered_at']
        read_only_fields = ['tier', 'email_verified', 'registered_at']


class UsageSerializer(serializers.Serializer):
    tier = serializers.CharField()
    used = serializers.IntegerField()
    limit = serializers.IntegerField()
    remaining = serializers.IntegerField()
