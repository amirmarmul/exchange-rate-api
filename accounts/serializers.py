from rest_framework import serializers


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
