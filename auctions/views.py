from django.utils import timezone
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema
from rest_framework import generics, permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView, TokenBlacklistView
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.serializers import TokenBlacklistSerializer
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.settings import api_settings
from rest_framework.exceptions import PermissionDenied

from .models import Auction, Bid, Category
from .serializers import (
    AuctionCreateSerializer, AuctionSerializer, BidInputSerializer, CategorySerializer,
    MeSerializer, OwnBidSerializer, PublicBidSerializer, RegisterSerializer, SellerAuctionSerializer,
)
from .services import BidRejected, place_bid


class RegisterView(generics.CreateAPIView):
    serializer_class = RegisterSerializer
    permission_classes = [permissions.AllowAny]
    throttle_scope = "auth"


class LoginView(TokenObtainPairView):
    throttle_scope = "auth"


class RefreshView(TokenRefreshView):
    throttle_scope = "auth"


class OwnedTokenBlacklistSerializer(TokenBlacklistSerializer):
    def validate(self, attrs):
        token = RefreshToken(attrs["refresh"])
        user = self.context["request"].user
        if str(token.get(api_settings.USER_ID_CLAIM)) != str(getattr(user, api_settings.USER_ID_FIELD)):
            raise PermissionDenied("Refresh token belongs to another account.")
        return super().validate(attrs)


class LogoutView(TokenBlacklistView):
    authentication_classes = [JWTAuthentication]
    serializer_class = OwnedTokenBlacklistSerializer
    permission_classes = [permissions.IsAuthenticated]
    throttle_scope = "auth"


class MeView(generics.RetrieveAPIView):
    serializer_class = MeSerializer

    def get_object(self):
        return self.request.user


class CategoryList(generics.ListAPIView):
    queryset = Category.objects.all()
    serializer_class = CategorySerializer
    permission_classes = [permissions.AllowAny]


def public_auctions():
    return Auction.objects.select_related("category", "winning_bid")


class AuctionList(generics.ListCreateAPIView):
    permission_classes = [permissions.AllowAny]

    def get_permissions(self):
        if self.request.method == "POST":
            return [permissions.IsAuthenticated()]
        return super().get_permissions()

    def get_serializer_class(self):
        return AuctionCreateSerializer if self.request.method == "POST" else AuctionSerializer

    def get_queryset(self):
        query = public_auctions()
        now = timezone.now()
        state = self.request.query_params.get("state")
        if state == "scheduled":
            query = query.filter(outcome="open", starts_at__gt=now)
        elif state == "active":
            query = query.filter(outcome="open", starts_at__lte=now, ends_at__gt=now)
        elif state == "awaiting_finalization":
            query = query.filter(outcome="open", ends_at__lte=now)
        elif state in {"sold", "unsold"}:
            query = query.filter(outcome=state)
        elif state is not None:
            from rest_framework.exceptions import ValidationError
            raise ValidationError({"state": "Unsupported auction state."})
        category = self.request.query_params.get("category")
        if category:
            query = query.filter(category__slug=category)
        return query

    def perform_create(self, serializer):
        serializer.save(seller=self.request.user)


class AuctionDetail(generics.RetrieveAPIView):
    queryset = public_auctions()
    serializer_class = AuctionSerializer
    permission_classes = [permissions.AllowAny]


class BidList(generics.ListAPIView):
    serializer_class = PublicBidSerializer
    permission_classes = [permissions.AllowAny]

    def get_queryset(self):
        auction = get_object_or_404(Auction, pk=self.kwargs["pk"])
        return auction.bids.all()


class PlaceBidView(APIView):
    permission_classes = [permissions.IsAuthenticated]
    throttle_scope = "bid"

    @extend_schema(request=BidInputSerializer, responses={201: OwnBidSerializer, 409: None})
    def post(self, request, pk):
        serializer = BidInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            bid = place_bid(auction_id=pk, bidder=request.user, amount=serializer.validated_data["amount"])
        except Auction.DoesNotExist:
            from rest_framework.exceptions import NotFound
            raise NotFound("Auction not found.") from None
        except BidRejected as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        return Response(OwnBidSerializer(bid).data, status=status.HTTP_201_CREATED)


class MyAuctions(generics.ListAPIView):
    serializer_class = SellerAuctionSerializer

    def get_queryset(self):
        return public_auctions().filter(seller=self.request.user)


class MyBids(generics.ListAPIView):
    serializer_class = OwnBidSerializer

    def get_queryset(self):
        return Bid.objects.select_related("auction").filter(bidder=self.request.user).order_by("-created_at", "-id")
