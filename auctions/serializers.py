from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils import timezone
from django.db import IntegrityError, transaction
from rest_framework import serializers

from .models import Auction, Bid, Category, MAX_AMOUNT

User = get_user_model()


class RegisterSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, min_length=12, max_length=128, trim_whitespace=False)

    class Meta:
        model = User
        fields = ("id", "username", "email", "password")
        read_only_fields = ("id",)

    def validate(self, attrs):
        candidate = User(username=attrs["username"], email=attrs.get("email", ""))
        try:
            validate_password(attrs["password"], candidate)
        except DjangoValidationError as exc:
            raise serializers.ValidationError({"password": exc.messages}) from exc
        return attrs

    def create(self, attrs):
        try:
            with transaction.atomic():
                return User.objects.create_user(**attrs)
        except IntegrityError as exc:
            raise serializers.ValidationError({"username": "This username is already registered."}) from exc


class MeSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ("id", "username", "email")
        read_only_fields = fields


class CategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Category
        fields = ("id", "slug", "name")


class PublicBidSerializer(serializers.ModelSerializer):
    # No bidder identifier, email, username or phone in public projections.
    class Meta:
        model = Bid
        fields = ("id", "amount", "created_at")
        read_only_fields = fields


class OwnBidSerializer(PublicBidSerializer):
    class Meta(PublicBidSerializer.Meta):
        fields = (*PublicBidSerializer.Meta.fields, "auction", "is_winner")
        read_only_fields = fields

    is_winner = serializers.SerializerMethodField()

    def get_is_winner(self, obj) -> bool:
        return obj.auction.winning_bid_id == obj.pk


class AuctionSerializer(serializers.ModelSerializer):
    category = CategorySerializer(read_only=True)
    state = serializers.CharField(read_only=True)
    winning_amount = serializers.IntegerField(source="winning_bid.amount", read_only=True, allow_null=True)

    class Meta:
        model = Auction
        fields = ("id", "category", "title", "description", "currency", "starting_price",
                  "current_price", "minimum_increment", "starts_at", "ends_at", "state",
                  "winning_amount", "finalized_at", "created_at")
        read_only_fields = fields


class AuctionCreateSerializer(serializers.ModelSerializer):
    starting_price = serializers.IntegerField(min_value=1, max_value=MAX_AMOUNT)
    minimum_increment = serializers.IntegerField(min_value=1, max_value=MAX_AMOUNT, default=1)
    reserve_price = serializers.IntegerField(min_value=1, max_value=MAX_AMOUNT, allow_null=True, required=False)

    class Meta:
        model = Auction
        fields = ("id", "category", "title", "description", "currency", "starting_price",
                  "minimum_increment", "reserve_price", "starts_at", "ends_at")
        read_only_fields = ("id",)
        extra_kwargs = {"reserve_price": {"write_only": True}}

    def validate(self, attrs):
        if attrs["ends_at"] <= attrs["starts_at"]:
            raise serializers.ValidationError({"ends_at": "End time must be after start time."})
        if attrs["starts_at"] < timezone.now():
            raise serializers.ValidationError({"starts_at": "Start time must be in the future."})
        reserve = attrs.get("reserve_price")
        if reserve is not None and reserve < attrs["starting_price"]:
            raise serializers.ValidationError({"reserve_price": "Reserve cannot be less than starting price."})
        return attrs

    def create(self, attrs):
        return Auction.objects.create(current_price=attrs["starting_price"], **attrs)


class SellerAuctionSerializer(AuctionSerializer):
    class Meta(AuctionSerializer.Meta):
        fields = (*AuctionSerializer.Meta.fields, "reserve_price")
        read_only_fields = fields


class BidInputSerializer(serializers.Serializer):
    amount = serializers.IntegerField(min_value=1, max_value=MAX_AMOUNT)
