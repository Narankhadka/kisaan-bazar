from decimal import Decimal

from django.db import transaction
from rest_framework import serializers

from apps.listings.models import Listing
from .models import Order


def check_fields(data, allowed):
    errors = {field: "This field cannot be supplied." for field in set(data) - allowed}
    if errors:
        raise serializers.ValidationError(errors)


def check_inventory(listing, buyer_id, quantity):
    if listing.farmer_id == buyer_id:
        raise serializers.ValidationError({"listing": "You cannot order your own listing."})
    if not listing.is_active or not listing.is_available:
        raise serializers.ValidationError({"listing": "Listing is unavailable."})
    if quantity <= 0 or quantity > listing.quantity_kg:
        raise serializers.ValidationError({"quantity_kg": "Invalid quantity or insufficient stock."})


class OrderSerializer(serializers.ModelSerializer):
    quantity_kg = serializers.DecimalField(max_digits=8, decimal_places=2, min_value=Decimal("0.01"))
    buyer_name    = serializers.CharField(source="buyer.display_name",          read_only=True)
    buyer_phone = serializers.SerializerMethodField()
    crop_name     = serializers.CharField(source="listing.crop.name_nepali", read_only=True)
    crop_emoji    = serializers.CharField(source="listing.crop.emoji",       read_only=True)
    farmer_name   = serializers.CharField(source="listing.farmer.display_name",  read_only=True)
    farmer_phone = serializers.SerializerMethodField()
    farmer_district = serializers.CharField(source="listing.district",       read_only=True)
    asking_price  = serializers.DecimalField(
        source="unit_price", max_digits=8, decimal_places=2, read_only=True, allow_null=True
    )

    def validate(self, attrs):
        check_fields(self.initial_data, {"listing", "quantity_kg", "message"})
        return attrs

    @transaction.atomic
    def create(self, validated_data):
        # Re-read under lock after DRF resolves the submitted primary key.
        try:
            listing = Listing.objects.select_for_update().get(pk=validated_data["listing"].pk)
        except Listing.DoesNotExist:
            raise serializers.ValidationError({"listing": "Listing no longer exists."})
        quantity = validated_data["quantity_kg"]
        check_inventory(listing, validated_data["buyer"].pk, quantity)
        if Order.calculate_total(quantity, listing.asking_price) <= 0:
            raise serializers.ValidationError({"quantity_kg": "Order total must be at least 0.01."})
        validated_data["listing"] = listing
        return Order.objects.create(**validated_data)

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
            "asking_price", "unit_price", "total_amount", "is_active",
            "quantity_kg", "status", "message",
            "payment_status", "payment_method", "amount_paid",
            "created_at",
        )
        read_only_fields = (
            "id", "buyer_name", "buyer_phone",
            "crop_name", "crop_emoji",
            "farmer_name", "farmer_phone", "farmer_district",
            "asking_price", "unit_price", "total_amount", "is_active", "status",
            "payment_status", "payment_method", "amount_paid",
            "created_at",
        )


class OrderStatusSerializer(serializers.ModelSerializer):
    class Meta:
        model = Order
        fields = ("status",)

    def validate(self, attrs):
        check_fields(self.initial_data, {"status"})
        current = self.instance.status
        allowed = {
            Order.Status.PENDING: (Order.Status.ACCEPTED, Order.Status.REJECTED),
            Order.Status.ACCEPTED: (Order.Status.COMPLETED,),
        }
        if attrs.get("status") not in allowed.get(current, ()):
            raise serializers.ValidationError({"status": "Invalid order transition."})
        return attrs

    def update(self, order, validated_data):
        # The view locks both rows before checking the transition.
        target = validated_data["status"]
        if target == Order.Status.ACCEPTED:
            if order.total_amount is None:
                raise serializers.ValidationError({"detail": "Historical price is unknown. Request a new order."})
            listing = order.listing
            check_inventory(listing, order.buyer_id, order.quantity_kg)
            listing.quantity_kg -= order.quantity_kg
            listing.inventory_version += 1
            if listing.quantity_kg == 0:
                listing.is_available = False
            listing.save(update_fields=["quantity_kg", "inventory_version", "is_available", "updated_at"])
        order.status = target
        order.save(update_fields=["status", "updated_at"])
        return order
