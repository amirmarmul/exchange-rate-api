from django.core.management.base import BaseCommand

from rates.services import capture_todays_snapshots


class Command(BaseCommand):
    """Persist today's rates as one RateSnapshot per currency.

    Idempotent (update_or_create on the currency+date unique key) so it's
    safe to run more than once a day, e.g. from a cron/Celery beat schedule
    Swarm wires up, or by hand while backfilling a missed day.
    """
    help = "Capture today's exchange rates into RateSnapshot for history queries."

    def handle(self, *args, **options):
        result = capture_todays_snapshots()
        self.stdout.write(self.style.SUCCESS(
            f"Captured {result['captured_date']}: {result['created']} created, "
            f"{result['updated']} updated (source={result['source']})."
        ))
