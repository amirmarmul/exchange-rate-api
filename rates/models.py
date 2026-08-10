from django.db import models


class RateSnapshot(models.Model):
    """Daily USD-quoted rate snapshot, one row per (currency, date).

    Stores the same USD->currency convention as ExchangeRateService (see
    services.py) so history queries can reuse compute_cross_rates/
    rate_precision unchanged. USD itself is never stored here — it's the
    implicit 1.0 base, matching how the live endpoints treat BASE_CURRENCY.
    """
    currency = models.CharField(max_length=3, db_index=True)
    usd_rate = models.FloatField()
    captured_date = models.DateField(db_index=True)
    source = models.CharField(max_length=32)
    captured_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('currency', 'captured_date')
        ordering = ['captured_date']

    def __str__(self):
        return f'{self.currency}@{self.captured_date} = {self.usd_rate}'


class HealthCheckLog(models.Model):
    """One row per health check, captured by Vercel Cron hitting
    /internal/capture-health/ once a day (see services.capture_health_check).

    Backs the public /status/ page with real recorded history instead of an
    unverifiable uptime claim — every row here is a check that actually ran,
    not a marketing number.
    """
    STATUS_CHOICES = [('ok', 'ok'), ('degraded', 'degraded')]

    checked_at = models.DateTimeField(auto_now_add=True, db_index=True)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES)
    cache_healthy = models.BooleanField()
    source = models.CharField(max_length=32, null=True, blank=True)

    class Meta:
        ordering = ['-checked_at']

    def __str__(self):
        return f'{self.status}@{self.checked_at}'
