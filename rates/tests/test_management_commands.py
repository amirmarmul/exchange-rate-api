from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from rates.models import RateSnapshot
from rates.services import ExchangeRateService, BASE_CURRENCY

FIXED_RATES = {
    'base': BASE_CURRENCY,
    'timestamp': '2026-08-10T00:00:00Z',
    'rates': {'EUR': 0.9, 'GBP': 0.75, 'JPY': 150.0, 'SGD': 1.3, 'IDR': 16500.0},
    'source': 'exchangerate-api.com',
    'expires_at': '2026-08-10T01:00:00Z',
}


class CaptureRateSnapshotTests(TestCase):

    def setUp(self):
        patcher = patch.object(ExchangeRateService, 'get_rates', return_value=FIXED_RATES)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_creates_one_snapshot_per_currency_for_today(self):
        call_command('capture_rate_snapshot', stdout=StringIO())

        today = timezone.now().date()
        self.assertEqual(RateSnapshot.objects.filter(captured_date=today).count(), len(FIXED_RATES['rates']))
        idr_snapshot = RateSnapshot.objects.get(currency='IDR', captured_date=today)
        self.assertEqual(idr_snapshot.usd_rate, 16500.0)
        self.assertEqual(idr_snapshot.source, 'exchangerate-api.com')

    def test_rerunning_same_day_updates_instead_of_duplicating(self):
        call_command('capture_rate_snapshot', stdout=StringIO())

        updated_rates = {**FIXED_RATES, 'rates': {**FIXED_RATES['rates'], 'IDR': 16600.0}}
        with patch.object(ExchangeRateService, 'get_rates', return_value=updated_rates):
            call_command('capture_rate_snapshot', stdout=StringIO())

        today = timezone.now().date()
        self.assertEqual(RateSnapshot.objects.filter(captured_date=today).count(), len(FIXED_RATES['rates']))
        self.assertEqual(RateSnapshot.objects.get(currency='IDR', captured_date=today).usd_rate, 16600.0)
