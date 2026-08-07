from rest_framework import serializers


class ExchangeRateSerializer(serializers.Serializer):
    """Serializer for exchange rate data."""
    base = serializers.CharField()
    timestamp = serializers.CharField()
    rates = serializers.DictField(child=serializers.FloatField())
    source = serializers.CharField()
    expires_at = serializers.CharField()


class SingleRateSerializer(serializers.Serializer):
    """Serializer for cross-rates of a single base currency."""
    currency = serializers.CharField()
    updated_at = serializers.CharField()
    rate = serializers.DictField(child=serializers.FloatField())


class ConversionSerializer(serializers.Serializer):
    """Serializer for currency conversion."""
    from_currency = serializers.CharField()
    to_currency = serializers.CharField()
    pair = serializers.CharField()
    amount = serializers.FloatField()
    result = serializers.FloatField()
    rate = serializers.FloatField()
    timestamp = serializers.CharField()


class HealthSerializer(serializers.Serializer):
    """Serializer for health check."""
    status = serializers.CharField()
    cache_healthy = serializers.BooleanField()
    source = serializers.CharField(allow_null=True)
    last_update = serializers.CharField()
    supported_currencies = serializers.ListField(child=serializers.CharField())
