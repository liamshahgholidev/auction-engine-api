"""The database, not the cache, is the source of truth."""
from django.db import transaction
from django.utils import timezone

from .models import Auction, Bid, MAX_AMOUNT


class BidRejected(Exception):
    """A bid failed a domain rule."""


@transaction.atomic
def place_bid(*, auction_id, bidder, amount):
    # PostgreSQL row locking serializes bids AND settlement on the same lot.
    auction = Auction.objects.select_for_update().get(pk=auction_id)
    now = timezone.now()
    if auction.outcome != Auction.Outcome.OPEN or not auction.starts_at <= now < auction.ends_at:
        raise BidRejected("Auction is not accepting bids.")
    if not bidder.is_authenticated or not bidder.is_active:
        raise BidRejected("Authentication required.")
    if auction.seller_id == bidder.pk:
        raise BidRejected("A seller cannot bid on their own auction.")
    floor = auction.current_price + auction.minimum_increment
    if amount < floor or amount > MAX_AMOUNT:
        raise BidRejected(f"Bid must be at least {floor} and not exceed the supported amount.")
    bid = Bid.objects.create(auction=auction, bidder=bidder, amount=amount)
    auction.current_price = amount
    auction.save(update_fields=("current_price",))
    return bid


@transaction.atomic
def finalize_auction(auction_id):
    """Settle exactly once after expiry; duplicate jobs are harmless."""
    auction = Auction.objects.select_for_update().get(pk=auction_id)
    if auction.outcome != Auction.Outcome.OPEN or timezone.now() < auction.ends_at:
        return False
    top = auction.bids.order_by("-amount", "id").first()
    if top and (auction.reserve_price is None or top.amount >= auction.reserve_price):
        auction.outcome = Auction.Outcome.SOLD
        auction.winning_bid = top
    else:
        auction.outcome = Auction.Outcome.UNSOLD
    auction.finalized_at = timezone.now()
    auction.save(update_fields=("outcome", "winning_bid", "finalized_at"))
    return True


def finalize_expired_batch(limit=200):
    ids = list(Auction.objects.filter(outcome=Auction.Outcome.OPEN, ends_at__lte=timezone.now())
               .order_by("ends_at", "id").values_list("pk", flat=True)[:limit])
    return sum(finalize_auction(pk) for pk in ids)
