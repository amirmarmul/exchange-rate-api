from django.core.management.base import BaseCommand
from django.utils import timezone

from rates.models import RateSnapshot
from rates.services import ExchangeRateService, SUPPORTED_CURRENCIES


class Command(BaseCommand):
    """Persist today's rates as one RateSnapshot per currency.

    Idempotent (update_or_create on the currency+date unique key) so it's
    safe to run more than once a day, e.g. from a cron/Celery beat schedule
    Swarm wires up, or by hand while backfilling a missed day.
    """
    help = "Capture today's exchange rates into RateSnapshot for history queries."

    def handle(self, *args, **options):
        rates = ExchangeRateService.get_rates()
        today = timezone.now().date()

        created, updated = 0, 0
        for currency in SUPPORTED_CURRENCIES:
            usd_rate = rates['rates'].get(currency)
            if usd_rate is None:
                continue
            _, was_created = RateSnapshot.objects.update_or_create(
                currency=currency,
                captured_date=today,
                defaults={'usd_rate': usd_rate, 'source': rates['source']},
            )
            created += was_created
            updated += not was_created

        self.stdout.write(self.style.SUCCESS(
            f'Captured {today}: {created} created, {updated} updated (source={rates["source"]}).'
        ))
