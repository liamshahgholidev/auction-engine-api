from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

from django.contrib.auth import get_user_model
from django.db import IntegrityError, close_old_connections, connection, transaction
from django.test import TestCase, TransactionTestCase, override_settings, skipUnlessDBFeature
from django.utils import timezone

from auctions.models import Auction, Bid, Category
from auctions.services import BidRejected, finalize_auction, finalize_expired_batch, place_bid
from auctions.tasks import finalize_expired_auctions

User = get_user_model()


def fixture():
    seller = User.objects.create_user("seller")
    first = User.objects.create_user("first")
    second = User.objects.create_user("second")
    category = Category.objects.create(name="Demo", slug="demo")
    now = timezone.now()
    auction = Auction.objects.create(seller=seller, category=category, title="Test lot",
        starting_price=100, current_price=100, reserve_price=150, minimum_increment=10,
        starts_at=now-timedelta(hours=1), ends_at=now+timedelta(hours=1))
    return seller, first, second, auction


def expire(auction):
    now = timezone.now()
    Auction.objects.filter(pk=auction.pk).update(starts_at=now-timedelta(hours=2), ends_at=now-timedelta(minutes=1))


class ServiceTests(TestCase):
    def setUp(self):
        self.seller, self.first, self.second, self.auction = fixture()

    def test_finalize_early_does_not_mutate(self):
        self.assertFalse(finalize_auction(self.auction.pk))
        self.auction.refresh_from_db()
        self.assertIsNone(self.auction.finalized_at)
        self.assertEqual(self.auction.outcome, "open")

    def test_no_bid_unsold_and_idempotent(self):
        expire(self.auction)
        self.assertTrue(finalize_auction(self.auction.pk))
        self.auction.refresh_from_db()
        self.assertEqual(self.auction.outcome, "unsold")
        self.assertIsNone(self.auction.winning_bid)
        finalized_at = self.auction.finalized_at
        self.assertFalse(finalize_auction(self.auction.pk))
        self.auction.refresh_from_db()
        self.assertEqual(self.auction.finalized_at, finalized_at)

    def test_reserve_not_met_unsold(self):
        place_bid(auction_id=self.auction.pk, bidder=self.first, amount=140)
        expire(self.auction)
        self.assertTrue(finalize_auction(self.auction.pk))
        self.auction.refresh_from_db()
        self.assertEqual(self.auction.outcome, "unsold")
        self.assertIsNone(self.auction.winning_bid)

    def test_highest_bid_wins_and_cannot_bid_afterward(self):
        place_bid(auction_id=self.auction.pk, bidder=self.first, amount=150)
        best = place_bid(auction_id=self.auction.pk, bidder=self.second, amount=170)
        expire(self.auction)
        self.assertEqual(finalize_expired_batch(), 1)
        self.auction.refresh_from_db()
        self.assertEqual(self.auction.winning_bid, best)
        self.assertEqual(self.auction.outcome, "sold")
        with self.assertRaises(BidRejected):
            place_bid(auction_id=self.auction.pk, bidder=self.first, amount=180)

    def test_worker_calls_same_idempotent_service(self):
        expire(self.auction)
        self.assertEqual(finalize_expired_auctions.run(), 1)
        self.assertEqual(finalize_expired_auctions.run(), 0)

    def test_constraints_reject_invalid_database_values(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Auction.objects.filter(pk=self.auction.pk).update(current_price=1)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Auction.objects.filter(pk=self.auction.pk).update(outcome="sold")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Bid.objects.create(auction=self.auction, bidder=self.first, amount=0)
        Bid.objects.create(auction=self.auction, bidder=self.first, amount=110)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Bid.objects.create(auction=self.auction, bidder=self.second, amount=110)

    def test_inactive_bidder_rejected_in_service(self):
        self.first.is_active = False
        with self.assertRaises(BidRejected):
            place_bid(auction_id=self.auction.pk, bidder=self.first, amount=110)


@skipUnlessDBFeature("has_select_for_update")
class PostgreSQLConcurrencyTests(TransactionTestCase):
    """Separate connections and a barrier exercise actual row locking."""

    def setUp(self):
        self.seller, self.first, self.second, self.auction = fixture()

    def parallel(self, functions):
        barrier = Barrier(len(functions))

        def execute(fn):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                return fn()
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=len(functions)) as pool:
            futures = [pool.submit(execute, fn) for fn in functions]
            return [future.result(timeout=20) for future in futures]

    def test_equal_simultaneous_bids_only_one_accepted(self):
        def bid(user_id):
            try:
                place_bid(auction_id=self.auction.pk, bidder=User.objects.get(pk=user_id), amount=150)
                return True
            except BidRejected:
                return False
        accepted = self.parallel([lambda: bid(self.first.pk), lambda: bid(self.second.pk)])
        self.assertEqual(sorted(accepted), [False, True])
        self.auction.refresh_from_db()
        self.assertEqual(self.auction.current_price, 150)
        self.assertEqual(Bid.objects.filter(auction=self.auction).count(), 1)

    def test_concurrent_finalization_only_one_settles(self):
        place_bid(auction_id=self.auction.pk, bidder=self.first, amount=160)
        expire(self.auction)
        settled = self.parallel([lambda: finalize_auction(self.auction.pk), lambda: finalize_auction(self.auction.pk)])
        self.assertEqual(sorted(settled), [False, True])
        self.auction.refresh_from_db()
        self.assertEqual(self.auction.outcome, "sold")
        self.assertEqual(self.auction.winning_bid.amount, 160)

    def test_mixed_bid_values_preserve_maximum(self):
        def bid(user_id, amount):
            try:
                place_bid(auction_id=self.auction.pk, bidder=User.objects.get(pk=user_id), amount=amount)
            except BidRejected:
                pass
        self.parallel([lambda: bid(self.first.pk, 150), lambda: bid(self.second.pk, 200)])
        self.auction.refresh_from_db()
        self.assertEqual(self.auction.current_price, 200)
        self.assertEqual(self.auction.bids.order_by("-amount").first().amount, 200)

    def test_expired_bid_racing_finalization_cannot_change_outcome(self):
        place_bid(auction_id=self.auction.pk, bidder=self.first, amount=160)
        expire(self.auction)
        def stale_bid():
            try:
                place_bid(auction_id=self.auction.pk, bidder=User.objects.get(pk=self.second.pk), amount=200)
            except BidRejected:
                return False
            return True
        result = self.parallel([stale_bid, lambda: finalize_auction(self.auction.pk)])
        self.assertEqual(result, [False, True])
        self.auction.refresh_from_db()
        self.assertEqual(self.auction.winning_bid.amount, 160)
