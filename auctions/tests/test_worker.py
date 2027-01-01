import os
import time
from unittest import skipUnless

from celery.contrib.testing.worker import start_worker
from django.db import close_old_connections
from django.test import TransactionTestCase, skipUnlessDBFeature

from auctions.models import Auction
from auctions.services import place_bid
from auctions.tasks import finalize_expired_auctions
from config.celery import app
from .test_services import expire, fixture


@skipUnless(os.environ.get("RUN_BROKER_TESTS") == "1", "requires configured Redis broker")
@skipUnlessDBFeature("has_select_for_update")
class BrokerIntegrationTests(TransactionTestCase):
    def test_redis_delivers_settlement_job_to_celery_worker(self):
        _, bidder, _, lot = fixture()
        place_bid(auction_id=lot.pk, bidder=bidder, amount=160)
        expire(lot)
        with start_worker(app, perform_ping_check=False, pool="solo", loglevel="WARNING", shutdown_timeout=15):
            finalize_expired_auctions.delay()
            deadline = time.monotonic() + 12
            while time.monotonic() < deadline:
                close_old_connections()
                if Auction.objects.get(pk=lot.pk).outcome == Auction.Outcome.SOLD:
                    break
                time.sleep(0.1)
        lot.refresh_from_db()
        self.assertEqual(lot.outcome, Auction.Outcome.SOLD)
        self.assertEqual(lot.winning_bid.amount, 160)
