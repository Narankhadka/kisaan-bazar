from django.contrib import admin
from .models import Listing


@admin.register(Listing)
class ListingAdmin(admin.ModelAdmin):
    list_display = ("farmer", "crop", "quantity_kg", "asking_price", "district", "is_available", "is_active")
    list_filter = ("district", "is_available", "is_active", "crop__category")
    search_fields = ("farmer__username", "crop__name_nepali", "district")

    def get_readonly_fields(self, request, obj=None):
        if obj:
            # Stock edits require the farmer API's inventory version check.
            return ("farmer", "crop", "quantity_kg", "is_available")
        return ()

    def save_model(self, request, obj, form, change):
        if change:
            # Never write an old copy of inventory from an admin form.
            obj.save(update_fields=[*form.changed_data, "updated_at"])
        else:
            super().save_model(request, obj, form, change)
