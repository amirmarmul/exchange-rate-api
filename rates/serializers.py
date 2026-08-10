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


class RateHistoryPointSerializer(serializers.Serializer):
    """A single day's rate in a history series."""
    date = serializers.DateField()
    rate = serializers.FloatField()


class RateHistorySerializer(serializers.Serializer):
    """Serializer for a base->target rate history series."""
    base = serializers.CharField()
    target = serializers.CharField()
    from_date = serializers.DateField()
    to_date = serializers.DateField()
    count = serializers.IntegerField()
    data = RateHistoryPointSerializer(many=True)


class RateFluctuationSerializer(serializers.Serializer):
    """Serializer for a base->target rate fluctuation over a date range."""
    base = serializers.CharField()
    target = serializers.CharField()
    from_date = serializers.DateField()
    to_date = serializers.DateField()
    start_date = serializers.DateField(allow_null=True)
    end_date = serializers.DateField(allow_null=True)
    start_rate = serializers.FloatField(allow_null=True)
    end_rate = serializers.FloatField(allow_null=True)
    change = serializers.FloatField(allow_null=True)
    change_pct = serializers.FloatField(allow_null=True)


class BatchConversionResultSerializer(serializers.Serializer):
    """One item in a batch conversion response: either a successful
    conversion (index + the same fields as ConversionSerializer) or
    {index, error} for an item that failed validation/conversion.
    """
    index = serializers.IntegerField()
    error = serializers.CharField(required=False)
    from_currency = serializers.CharField(required=False)
    to_currency = serializers.CharField(required=False)
    pair = serializers.CharField(required=False)
    amount = serializers.FloatField(required=False)
    result = serializers.FloatField(required=False)
    rate = serializers.FloatField(required=False)
    timestamp = serializers.CharField(required=False)


class BatchConversionResponseSerializer(serializers.Serializer):
    """Serializer for the /convert/batch/ response."""
    count = serializers.IntegerField()
    results = BatchConversionResultSerializer(many=True)
