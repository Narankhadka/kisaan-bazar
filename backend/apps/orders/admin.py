from django.contrib import admin
from .models import Order


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ("id", "buyer", "listing", "quantity_kg", "status", "created_at")
    list_filter = ("status",)
    search_fields = ("buyer__username",)

    # Order mutations must go through the ownership and inventory checks.
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
