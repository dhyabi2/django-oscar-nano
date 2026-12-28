from django.core.management.base import BaseCommand

from oscar_nano.core import check, config, rpc
from oscar_nano.models import NanoQuote
from oscar_nano.rpc import NodeError


class Command(BaseCommand):
    help = "Ask your Nano node about unpaid quotes and record the payments that arrived."

    def add_arguments(self, parser):
        parser.add_argument("--days", type=int, default=7, help="only quotes from the last N days")

    def handle(self, *args, days, **options):
        from datetime import timedelta

        from django.utils import timezone

        conf = config()
        node = rpc(conf)
        since = timezone.now() - timedelta(days=days)
        paid = 0
        for quote in NanoQuote.objects.filter(block_hash__isnull=True, created__gte=since):
            try:
                if check(quote, node, conf):
                    paid += 1
                    self.stdout.write(f"{quote.order_number}: paid by {quote.block_hash}")
            except NodeError as exc:
                self.stderr.write(f"{quote.order_number}: {exc}")
        self.stdout.write(f"{paid} payment(s) recorded")
