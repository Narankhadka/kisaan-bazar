import base64
import hashlib
import hmac
import json
import uuid as uuid_module
from decimal import Decimal, InvalidOperation

import requests
from django.conf import settings
from django.db import transaction
from rest_framework import generics, permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.users.authentication import eligibility_error
from .models import Order
from .serializers import OrderSerializer, OrderStatusSerializer


def _esewa_signature(total_amount_str, transaction_uuid, product_code):
    """Compute HMAC-SHA256 signature for eSewa v2 API.

    eSewa requires the message to be exactly:
      total_amount={v},transaction_uuid={v},product_code={v}
    No spaces. signed_field_names order must match exactly.
    """
    message = (
        f"total_amount={total_amount_str},"
        f"transaction_uuid={transaction_uuid},"
        f"product_code={product_code}"
    )
    secret = settings.ESEWA_SECRET_KEY
    sig = hmac.new(
        secret.encode('utf-8'),
        message.encode('utf-8'),
        hashlib.sha256,
    ).digest()
    signature = base64.b64encode(sig).decode('utf-8')

    return signature


class IsBuyer(permissions.BasePermission):
    def has_permission(self, request, view):
        user = request.user
        return user.is_authenticated and user.role == "BUYER" and eligibility_error(user) is None


class OrderCreateView(generics.CreateAPIView):
    """POST /api/orders/"""
    serializer_class = OrderSerializer
    permission_classes = (IsBuyer,)

    def perform_create(self, serializer):
        serializer.save(buyer=self.request.user)


class MyOrderListView(generics.ListAPIView):
    """GET /api/orders/my/"""
    serializer_class = OrderSerializer
    permission_classes = (permissions.IsAuthenticated,)

    def get_queryset(self):
        user = self.request.user
        orders = Order.objects.filter(is_active=True).select_related(
            "buyer", "listing__crop", "listing__farmer",
        )
        if user.role == "BUYER":
            return orders.filter(buyer=user)
        if user.role == "FARMER":
            return orders.filter(listing__farmer=user)
        return orders.none()


class IsFarmer(permissions.BasePermission):
    def has_permission(self, request, view):
        return request.user.is_authenticated and request.user.is_active and request.user.role == "FARMER"


class OrderStatusUpdateView(generics.UpdateAPIView):
    """PATCH /api/orders/<id>/status/ — owner accepts, rejects or completes."""
    serializer_class = OrderStatusSerializer
    permission_classes = (IsFarmer,)
    http_method_names = ["patch"]

    @transaction.atomic
    def update(self, request, *args, **kwargs):
        return super().update(request, *args, **kwargs)

    def get_queryset(self):
        # PostgreSQL locks both the order and its joined listing, including
        # when different orders compete for the last stock on one listing.
        return Order.objects.select_related("listing").select_for_update().filter(
            listing__farmer=self.request.user, is_active=True,
        )


class BuyerCancelOrderView(APIView):
    """DELETE /api/orders/<id>/ — buyer cancels a PENDING order (soft delete)"""
    permission_classes = (IsBuyer,)

    @transaction.atomic
    def delete(self, request, pk):
        order = generics.get_object_or_404(
            Order.objects.select_for_update(), pk=pk, buyer=request.user,
            status=Order.Status.PENDING, is_active=True,
        )
        order.is_active = False
        order.save(update_fields=["is_active", "updated_at"])
        return Response(status=status.HTTP_204_NO_CONTENT)


class InitiatePaymentView(APIView):
    """POST /api/orders/<id>/initiate-payment/ — returns eSewa form fields"""
    permission_classes = (IsBuyer,)

    @transaction.atomic
    def post(self, request, pk):
        order = generics.get_object_or_404(
            Order.objects.select_for_update(), pk=pk, buyer=request.user, is_active=True
        )
        if order.status != Order.Status.ACCEPTED:
            return Response(
                {"detail": "Order must be ACCEPTED before payment."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if order.payment_status == Order.PaymentStatus.PAID:
            return Response(
                {"detail": "Order is already paid."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if order.total_amount is None or order.total_amount <= 0:
            return Response(
                {"detail": "Order amount is unknown. Payment cannot be initiated."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        total_amount_str = f"{order.total_amount:.2f}"

        transaction_uuid = str(uuid_module.uuid4())
        product_code     = settings.ESEWA_MERCHANT_ID
        signature        = _esewa_signature(total_amount_str, transaction_uuid, product_code)

        # Store uuid on order so we can match it during verification
        order.esewa_transaction_id = transaction_uuid
        order.payment_method       = Order.PaymentMethod.ESEWA
        order.save(update_fields=["esewa_transaction_id", "payment_method"])

        return Response({
            "esewa_url":               f"{settings.ESEWA_URL}/api/epay/main/v2/form",
            "amount":                  total_amount_str,
            "tax_amount":              "0",
            "total_amount":            total_amount_str,
            "transaction_uuid":        transaction_uuid,
            "product_code":            product_code,
            "product_service_charge":  "0",
            "product_delivery_charge": "0",
            "success_url":             settings.ESEWA_SUCCESS_URL,
            "failure_url":             settings.ESEWA_FAILURE_URL,
            "signed_field_names":      "total_amount,transaction_uuid,product_code",
            "signature":               signature,
        })


class VerifyPaymentView(APIView):
    """POST /api/orders/verify-payment/ — verifies eSewa callback data"""
    permission_classes = (permissions.IsAuthenticated,)

    def post(self, request):
        encoded_data = request.data.get("data", "")
        if not encoded_data:
            return Response({"detail": "Missing data parameter."}, status=status.HTTP_400_BAD_REQUEST)

        try:
            decoded = base64.b64decode(encoded_data).decode("utf-8")
            payload = json.loads(decoded)
        except Exception:
            return Response({"detail": "Invalid payment data."}, status=status.HTTP_400_BAD_REQUEST)

        # Verify signature
        signed_fields = payload.get("signed_field_names", "").split(",")
        message_parts = [f"{f}={payload.get(f, '')}" for f in signed_fields]
        message       = ",".join(message_parts)
        expected_sig  = base64.b64encode(
            hmac.new(
                settings.ESEWA_SECRET_KEY.encode(),
                message.encode(),
                hashlib.sha256,
            ).digest()
        ).decode()

        if payload.get("signature") != expected_sig:
            return Response({"detail": "Signature verification failed."}, status=status.HTTP_400_BAD_REQUEST)

        transaction_uuid = payload.get("transaction_uuid", "")
        total_amount     = payload.get("total_amount", "")
        product_code     = payload.get("product_code", settings.ESEWA_MERCHANT_ID)

        # Only a transaction issued for this buyer may update an order.
        if not transaction_uuid:
            return Response({"detail": "Missing transaction ID."}, status=status.HTTP_400_BAD_REQUEST)
        orders = Order.objects.filter(
            esewa_transaction_id=transaction_uuid, buyer=request.user, is_active=True,
        )
        order = generics.get_object_or_404(orders)
        try:
            amount = Decimal(str(total_amount).replace(",", ""))
        except InvalidOperation:
            return Response({"detail": "Invalid payment amount."}, status=status.HTTP_400_BAD_REQUEST)
        if not amount.is_finite() or amount != order.total_amount:
            return Response({"detail": "Amount does not match the order."}, status=status.HTTP_400_BAD_REQUEST)

        # Confirm with eSewa status API
        try:
            esewa_resp = requests.get(
                f"{settings.ESEWA_URL}/api/epay/transaction/status/",
                params={
                    "product_code":     product_code,
                    "total_amount":     total_amount,
                    "transaction_uuid": transaction_uuid,
                },
                timeout=10,
            )
            esewa_data = esewa_resp.json()
        except Exception:
            return Response({"detail": "Could not reach eSewa to verify payment."}, status=status.HTTP_502_BAD_GATEWAY)

        if esewa_data.get("status") != "COMPLETE":
            # Mark as failed if we have an order for this UUID
            orders.exclude(payment_status=Order.PaymentStatus.PAID).update(
                payment_status=Order.PaymentStatus.FAILED
            )
            return Response(
                {"detail": "Payment not completed.", "esewa_status": esewa_data.get("status")},
                status=status.HTTP_402_PAYMENT_REQUIRED,
            )

        # Payment confirmed — update order
        ref_id = esewa_data.get("ref_id") or payload.get("transaction_code", "")
        # Recheck the transaction ID after the network call without holding
        # a database lock while waiting for the provider.
        updated = orders.filter(pk=order.pk).update(
            payment_status=Order.PaymentStatus.PAID, esewa_ref_id=ref_id,
            amount_paid=order.total_amount,
        )
        if not updated:
            return Response({"detail": "Order not found for this transaction."}, status=status.HTTP_404_NOT_FOUND)

        return Response({
            "status":           "PAID",
            "order_id":         order.id,
            "ref_id":           ref_id,
            "amount_paid":      str(order.total_amount),
            "crop_name":        order.listing.crop.name_nepali,
            "farmer_name":      order.listing.farmer.display_name,
        })
