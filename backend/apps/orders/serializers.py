from rest_framework import serializers
from .models import Order


class OrderSerializer(serializers.ModelSerializer):
    buyer_name    = serializers.CharField(source="buyer.display_name",          read_only=True)
    buyer_phone = serializers.SerializerMethodField()
    crop_name     = serializers.CharField(source="listing.crop.name_nepali", read_only=True)
    crop_emoji    = serializers.CharField(source="listing.crop.emoji",       read_only=True)
    farmer_name   = serializers.CharField(source="listing.farmer.display_name",  read_only=True)
    farmer_phone = serializers.SerializerMethodField()
    farmer_district = serializers.CharField(source="listing.district",       read_only=True)
    asking_price  = serializers.DecimalField(
        source="listing.asking_price", max_digits=8, decimal_places=2, read_only=True
    )

    def _can_share_contact(self, order):
        request = self.context.get("request")
        return (
            request and request.user.is_authenticated
            and request.user.pk in (order.buyer_id, order.listing.farmer_id)
            and order.is_active
            and order.status in (Order.Status.ACCEPTED, Order.Status.COMPLETED)
        )

    def get_buyer_phone(self, order):
        return order.buyer.phone if self._can_share_contact(order) else None

    def get_farmer_phone(self, order):
        return order.listing.farmer.phone if self._can_share_contact(order) else None

    class Meta:
        model = Order
        fields = (
            "id", "buyer_name", "buyer_phone", "listing",
            "crop_name", "crop_emoji",
            "farmer_name", "farmer_phone", "farmer_district",
            "asking_price",
            "quantity_kg", "status", "message",
            "payment_status", "payment_method", "amount_paid",
            "created_at",
        )
        read_only_fields = (
            "id", "buyer_name", "buyer_phone",
            "crop_name", "crop_emoji",
            "farmer_name", "farmer_phone", "farmer_district",
            "asking_price", "status",
            "payment_status", "payment_method", "amount_paid",
            "created_at",
        )


class OrderStatusSerializer(serializers.ModelSerializer):
    class Meta:
        model = Order
        fields = ("status",)
