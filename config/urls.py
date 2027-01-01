from django.contrib import admin
from django.urls import path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView, SpectacularRedocView

from auctions import views

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger"),
    path("api/redoc/", SpectacularRedocView.as_view(url_name="schema"), name="redoc"),
    path("api/auth/register/", views.RegisterView.as_view(), name="register"),
    path("api/auth/token/", views.LoginView.as_view(), name="token"),
    path("api/auth/token/refresh/", views.RefreshView.as_view(), name="token-refresh"),
    path("api/auth/logout/", views.LogoutView.as_view(), name="logout"),
    path("api/me/", views.MeView.as_view(), name="me"),
    path("api/categories/", views.CategoryList.as_view(), name="categories"),
    path("api/auctions/", views.AuctionList.as_view(), name="auction-list"),
    path("api/auctions/<int:pk>/", views.AuctionDetail.as_view(), name="auction-detail"),
    path("api/auctions/<int:pk>/bids/", views.BidList.as_view(), name="bid-list"),
    path("api/auctions/<int:pk>/place-bid/", views.PlaceBidView.as_view(), name="place-bid"),
    path("api/my/auctions/", views.MyAuctions.as_view(), name="my-auctions"),
    path("api/my/bids/", views.MyBids.as_view(), name="my-bids"),
]
