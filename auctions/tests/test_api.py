from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APITestCase

from auctions.models import Auction, Bid, Category
from auctions.services import finalize_auction

User = get_user_model()


@override_settings(SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class APITests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.seller = User.objects.create_user("seller", email="private-seller@example.invalid", password="A!unique-Seller-Pass-21")
        cls.bidder = User.objects.create_user("bidder", email="private-bidder@example.invalid", password="A!unique-Bidder-Pass-21")
        cls.other = User.objects.create_user("other", email="other@example.invalid", password="A!unique-Other-Pass-21")
        cls.category = Category.objects.create(name="Collectibles", slug="collectibles")
        now = timezone.now()
        cls.active = Auction.objects.create(seller=cls.seller, category=cls.category, title="Demo lot",
            starting_price=100, current_price=100, reserve_price=150, minimum_increment=10,
            starts_at=now - timedelta(minutes=1), ends_at=now + timedelta(hours=1))
        cls.future = Auction.objects.create(seller=cls.seller, category=cls.category, title="Future lot",
            starting_price=100, current_price=100, starts_at=now + timedelta(hours=1), ends_at=now + timedelta(hours=2))
        cls.expired = Auction.objects.create(seller=cls.seller, category=cls.category, title="Expired lot",
            starting_price=100, current_price=100, starts_at=now - timedelta(hours=2), ends_at=now - timedelta(hours=1))

    def setUp(self):
        cache.clear()

    def login_as(self, user):
        self.client.force_authenticate(user=user)

    def bid(self, amount, pk=None):
        return self.client.post(reverse("place-bid", kwargs={"pk": pk or self.active.pk}), {"amount": amount}, format="json")

    def test_public_can_list_and_filter(self):
        result = self.client.get(reverse("auction-list"), {"state": "active", "category": self.category.slug})
        self.assertEqual(result.status_code, 200)
        self.assertEqual([x["id"] for x in result.data["results"]], [self.active.pk])
        self.assertEqual(self.client.get(reverse("auction-list"), {"state": "invalid"}).status_code, 400)
        future = self.client.get(reverse("auction-list"), {"state": "scheduled"})
        self.assertEqual([x["id"] for x in future.data["results"]], [self.future.pk])

    def test_expired_auction_not_active(self):
        result = self.client.get(reverse("auction-list"), {"state": "awaiting_finalization"})
        self.assertEqual([x["id"] for x in result.data["results"]], [self.expired.pk])

    def test_public_does_not_expose_reserve_or_participants(self):
        self.login_as(self.bidder)
        self.assertEqual(self.bid(160).status_code, 201)
        self.client.force_authenticate(user=None)
        detail = self.client.get(reverse("auction-detail", kwargs={"pk": self.active.pk}))
        bids = self.client.get(reverse("bid-list", kwargs={"pk": self.active.pk}))
        self.assertEqual(detail.status_code, 200)
        self.assertNotIn("reserve_price", detail.data)
        self.assertNotIn("seller", detail.data)
        self.assertEqual(set(bids.data["results"][0]), {"id", "amount", "created_at"})
        self.assertNotIn(self.bidder.email, str(bids.data))
        self.assertNotIn(self.seller.email, str(detail.data))

    def test_authentication_required_for_mutations(self):
        self.assertEqual(self.bid(120).status_code, 401)
        self.assertEqual(self.client.post(reverse("auction-list"), {}).status_code, 401)
        self.assertEqual(self.client.get(reverse("my-auctions")).status_code, 401)

    def test_valid_bid_updates_price(self):
        self.login_as(self.bidder)
        response = self.bid(110)
        self.assertEqual(response.status_code, 201)
        self.active.refresh_from_db()
        self.assertEqual(self.active.current_price, 110)
        self.assertEqual(Bid.objects.get(auction=self.active).bidder, self.bidder)

    def test_invalid_amounts_rejected(self):
        self.login_as(self.bidder)
        for amount in [0, -1, "abc", 10**12+1]:
            with self.subTest(amount=amount):
                self.assertEqual(self.bid(amount).status_code, 400)
        self.assertEqual(self.bid(109).status_code, 409)
        self.assertFalse(Bid.objects.exists())

    def test_equal_or_lower_bid_rejected(self):
        self.login_as(self.bidder)
        self.assertEqual(self.bid(150).status_code, 201)
        self.login_as(self.other)
        for amount in [150, 140, 159]:
            self.assertEqual(self.bid(amount).status_code, 409)
        self.assertEqual(Bid.objects.count(), 1)

    def test_seller_cannot_bid(self):
        self.login_as(self.seller)
        self.assertEqual(self.bid(150).status_code, 409)

    def test_scheduled_and_expired_reject_bid(self):
        self.login_as(self.bidder)
        self.assertEqual(self.bid(110, self.future.pk).status_code, 409)
        self.assertEqual(self.bid(110, self.expired.pk).status_code, 409)
        self.assertEqual(self.bid(110, 999999).status_code, 404)

    def test_private_seller_and_bidder_lists(self):
        self.login_as(self.bidder)
        self.assertEqual(self.bid(160).status_code, 201)
        self.assertEqual(self.client.get(reverse("my-auctions")).data["count"], 0)
        self.assertEqual(self.client.get(reverse("my-bids")).data["count"], 1)
        self.login_as(self.other)
        self.assertEqual(self.client.get(reverse("my-bids")).data["count"], 0)
        self.login_as(self.seller)
        response = self.client.get(reverse("my-auctions"))
        self.assertEqual(response.data["count"], 3)
        row = next(x for x in response.data["results"] if x["id"] == self.active.pk)
        self.assertEqual(row["reserve_price"], 150)

    def test_cannot_set_seller_current_price_or_outcome(self):
        self.login_as(self.bidder)
        now = timezone.now()
        response = self.client.post(reverse("auction-list"), {
            "title": "New lot", "category": self.category.pk, "starting_price": 100,
            "starts_at": now + timedelta(hours=1), "ends_at": now + timedelta(hours=2),
            "seller": self.other.pk, "outcome": "sold", "current_price": 1,
        }, format="json")
        self.assertEqual(response.status_code, 201)
        auction = Auction.objects.get(pk=response.data["id"])
        self.assertEqual(auction.seller, self.bidder)
        self.assertEqual(auction.current_price, 100)
        self.assertEqual(auction.outcome, "open")

    def test_invalid_auction_times_and_reserve(self):
        self.login_as(self.seller)
        now = timezone.now()
        base = {"title": "New", "category": self.category.pk, "starting_price": 100,
                "starts_at": now + timedelta(hours=1), "ends_at": now + timedelta(hours=2)}
        for changes in [{"reserve_price": 99}, {"ends_at": now}, {"starts_at": now - timedelta(seconds=1)}]:
            self.assertEqual(self.client.post(reverse("auction-list"), {**base, **changes}, format="json").status_code, 400)

    def test_register_never_returns_password_and_checks_strength(self):
        response = self.client.post(reverse("register"), {"username": "newuser", "password": "123456789012"}, format="json")
        self.assertEqual(response.status_code, 400)
        response = self.client.post(reverse("register"), {"username": "newuser", "email": "example@example.invalid", "password": "Very!Unique-Strong-7984"}, format="json")
        self.assertEqual(response.status_code, 201)
        self.assertNotIn("password", response.data)
        self.assertTrue(User.objects.get(username="newuser").check_password("Very!Unique-Strong-7984"))

    def test_jwt_refresh_and_blacklist(self):
        result = self.client.post(reverse("token"), {"username": "bidder", "password": "A!unique-Bidder-Pass-21"}, format="json")
        self.assertEqual(result.status_code, 200)
        refresh = result.data["refresh"]
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {result.data['access']}")
        self.assertEqual(self.client.get(reverse("me")).data["username"], "bidder")
        rotated = self.client.post(reverse("token-refresh"), {"refresh": refresh}, format="json")
        self.assertEqual(rotated.status_code, 200)
        self.assertEqual(self.client.post(reverse("token-refresh"), {"refresh": refresh}, format="json").status_code, 401)
        self.assertEqual(self.client.post(reverse("logout"), {"refresh": rotated.data["refresh"]}, format="json").status_code, 200)
        self.assertEqual(self.client.post(reverse("token-refresh"), {"refresh": rotated.data["refresh"]}, format="json").status_code, 401)

    def test_throttled_auth_endpoint(self):
        for _ in range(10):
            r = self.client.post(reverse("token"), {"username": "missing", "password": "bad"}, format="json")
            self.assertIn(r.status_code, (400, 401))
        self.assertEqual(self.client.post(reverse("token"), {"username": "missing", "password": "bad"}, format="json").status_code, 429)

    def test_winner_read_is_public_but_identity_private(self):
        self.login_as(self.bidder)
        self.assertEqual(self.bid(160).status_code, 201)
        Auction.objects.filter(pk=self.active.pk).update(starts_at=timezone.now()-timedelta(hours=2), ends_at=timezone.now()-timedelta(hours=1))
        finalize_auction(self.active.pk)
        mine = self.client.get(reverse("my-bids"))
        self.assertTrue(mine.data["results"][0]["is_winner"])
        self.client.force_authenticate(user=None)
        detail = self.client.get(reverse("auction-detail", kwargs={"pk": self.active.pk}))
        self.assertEqual(detail.data["winning_amount"], 160)
        self.assertEqual(detail.data["state"], "sold")
        self.assertNotIn("winner", detail.data)
        self.assertNotIn(self.bidder.email, str(detail.data))

    def test_cannot_revoke_another_users_refresh(self):
        from rest_framework_simplejwt.tokens import RefreshToken

        refresh = str(RefreshToken.for_user(self.other))
        self.login_as(self.bidder)
        self.assertEqual(self.client.post(reverse("logout"), {"refresh": refresh}, format="json").status_code, 403)
        self.client.force_authenticate(user=None)
        self.assertEqual(self.client.post(reverse("token-refresh"), {"refresh": refresh}, format="json").status_code, 200)
