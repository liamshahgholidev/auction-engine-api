from django.contrib import admin
from .models import Auction, Bid, Category


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "slug")
    prepopulated_fields = {"slug": ("name",)}


class ReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Auction)
class AuctionAdmin(ReadOnlyAdmin):
    list_display = ("title", "currency", "current_price", "outcome", "ends_at")
    list_filter = ("outcome", "currency")
    search_fields = ("title",)


@admin.register(Bid)
class BidAdmin(ReadOnlyAdmin):
    list_display = ("auction", "amount", "created_at")
