from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

MAX_AMOUNT = 10**12


class Category(models.Model):
    name = models.CharField(max_length=100, unique=True)
    slug = models.SlugField(max_length=100, unique=True)

    class Meta:
        ordering = ("name",)

    def __str__(self):
        return self.name


class Auction(models.Model):
    class Outcome(models.TextChoices):
        OPEN = "open", "Open"
        SOLD = "sold", "Sold"
        UNSOLD = "unsold", "Unsold"

    class Currency(models.TextChoices):
        USD = "USD", "USD"
        EUR = "EUR", "EUR"
        GBP = "GBP", "GBP"
        CAD = "CAD", "CAD"
        IRR = "IRR", "IRR"

    seller = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="auctions")
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="auctions")
    title = models.CharField(max_length=200)
    description = models.TextField(max_length=5000, blank=True)
    currency = models.CharField(max_length=3, choices=Currency.choices, default=Currency.USD)
    starting_price = models.PositiveBigIntegerField()
    current_price = models.PositiveBigIntegerField()
    reserve_price = models.PositiveBigIntegerField(null=True, blank=True)
    minimum_increment = models.PositiveBigIntegerField(default=1)
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    outcome = models.CharField(max_length=6, choices=Outcome.choices, default=Outcome.OPEN)
    winning_bid = models.OneToOneField("Bid", null=True, blank=True, on_delete=models.PROTECT, related_name="won_auction")
    finalized_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at", "-id")
        indexes = [models.Index(fields=("outcome", "ends_at")), models.Index(fields=("starts_at", "ends_at"))]
        constraints = [
            models.CheckConstraint(condition=Q(starts_at__lt=F("ends_at")), name="auction_valid_window"),
            models.CheckConstraint(condition=Q(starting_price__gte=1, starting_price__lte=MAX_AMOUNT), name="auction_valid_start_price"),
            models.CheckConstraint(condition=Q(current_price__gte=F("starting_price"), current_price__lte=MAX_AMOUNT), name="auction_valid_current_price"),
            models.CheckConstraint(condition=Q(minimum_increment__gte=1, minimum_increment__lte=MAX_AMOUNT), name="auction_valid_increment"),
            models.CheckConstraint(condition=Q(reserve_price__isnull=True) | Q(reserve_price__gte=F("starting_price"), reserve_price__lte=MAX_AMOUNT), name="auction_valid_reserve"),
            models.CheckConstraint(condition=(
                Q(outcome="open", finalized_at__isnull=True, winning_bid__isnull=True)
                | Q(outcome="unsold", finalized_at__isnull=False, winning_bid__isnull=True)
                | Q(outcome="sold", finalized_at__isnull=False, winning_bid__isnull=False)
            ), name="auction_finalization_consistency"),
        ]

    @property
    def state(self):
        if self.outcome != self.Outcome.OPEN:
            return self.outcome
        now = timezone.now()
        if now < self.starts_at:
            return "scheduled"
        if now >= self.ends_at:
            return "awaiting_finalization"
        return "active"

    def __str__(self):
        return self.title


class Bid(models.Model):
    auction = models.ForeignKey(Auction, on_delete=models.PROTECT, related_name="bids")
    bidder = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="bids")
    amount = models.PositiveBigIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-amount", "id")
        constraints = [
            models.CheckConstraint(condition=Q(amount__gte=1, amount__lte=MAX_AMOUNT), name="bid_valid_amount"),
            models.UniqueConstraint(fields=("auction", "amount"), name="bid_unique_price_per_auction"),
        ]
        indexes = [models.Index(fields=("auction", "-amount"))]
