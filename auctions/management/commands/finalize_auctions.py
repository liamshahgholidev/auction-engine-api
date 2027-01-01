from django.core.management.base import BaseCommand
from auctions.services import finalize_expired_batch


class Command(BaseCommand):
    help = "Finalize a batch of expired open auctions (safe to repeat)."

    def handle(self, *args, **options):
        count = finalize_expired_batch()
        self.stdout.write(self.style.SUCCESS(f"Finalized {count} auction(s)."))
