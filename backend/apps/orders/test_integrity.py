from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from threading import Barrier
from unittest.mock import patch

from django.contrib import admin
from django.db import IntegrityError, connection, connections, transaction
from django.db.migrations.executor import MigrationExecutor
from django.db.models import ProtectedError
from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from apps.crops.models import Crop
from apps.listings.models import Listing
from apps.users.models import User
from .models import Order


def client_for(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


class OrderFixtures:
    def setUp(self):
        super().setUp()
        self.farmer = User.objects.create(username="grower", role="FARMER", is_id_verified=True)
        self.buyer = User.objects.create(username="customer", is_phone_verified=True)
        self.other = User.objects.create(username="other", is_phone_verified=True)
        self.listing = Listing.objects.create(
            farmer=self.farmer, crop=Crop.objects.create(name_nepali="आलु"),
            quantity_kg=Decimal("25.00"), asking_price=Decimal("10.25"), district="काठमाडौं",
        )
        self.listing_url = f"/api/listings/{self.listing.pk}/"

    def place(self, quantity="15.00", user=None, **extra):
        data = {"listing": self.listing.pk, "quantity_kg": quantity, **extra}
        return client_for(user or self.buyer).post("/api/orders/", data, format="json")

    def pending(self, quantity="15.00", user=None):
        response = self.place(quantity, user)
        self.assertEqual(response.status_code, 201, response.data)
        return Order.objects.get(pk=response.data["id"])

    def transition(self, order, target="ACCEPTED", user=None, **extra):
        return client_for(user or self.farmer).patch(
            f"/api/orders/{order.pk}/status/", {"status": target, **extra}, format="json",
        )

    def cancel(self, order, user=None):
        return client_for(user or self.buyer).delete(f"/api/orders/{order.pk}/")

    def stock(self, expected, available=True):
        self.listing.refresh_from_db()
        self.assertEqual(self.listing.quantity_kg, Decimal(expected))
        self.assertEqual(self.listing.is_available, available)


class IntegrityTests(OrderFixtures, TestCase):
    def test_pending_does_not_reserve_fractional_or_full_quantity(self):
        self.pending("0.01")
        self.pending("25.00")
        self.stock("25")
        self.assertEqual(Order.objects.filter(status="PENDING").count(), 2)

    def test_invalid_quantity_and_insufficient_stock(self):
        for quantity in ("0", "-1", "0.001", "25.01", "NaN", None, "abc"):
            with self.subTest(quantity=quantity):
                response = self.place(quantity)
                self.assertEqual(response.status_code, 400)
                self.assertIn("quantity_kg", response.data)
        self.assertFalse(Order.objects.exists())

    def test_invalid_or_unchargeable_listing_prices(self):
        for price in ("0", "-1", "0.01"):
            Listing.objects.update(asking_price=price)
            self.assertEqual(self.place("0.01").status_code, 400)
        self.assertFalse(Order.objects.exists())

    def test_block_own_listing_even_after_role_change(self):
        Listing.objects.update(farmer=self.buyer)
        self.assertEqual(self.place().status_code, 400)
        self.assertFalse(Order.objects.exists())

    def test_phase_one_eligibility_still_applies_to_orders(self):
        client = APIClient()
        token = RefreshToken.for_user(self.buyer).access_token
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        for active in (False, True):
            User.objects.filter(pk=self.buyer.pk).update(
                is_active=active, is_phone_verified=False, date_joined=timezone.now() - timedelta(days=2),
            )
            response = client.post("/api/orders/", {"listing": self.listing.pk, "quantity_kg": "1"})
            self.assertEqual(response.status_code, 401)
        self.assertFalse(Order.objects.exists())

    def test_closed_listings_block_placement_and_acceptance(self):
        order = self.pending()
        for active, available in ((False, True), (True, False)):
            Listing.objects.update(is_active=active, is_available=available)
            self.assertEqual(self.place().status_code, 400)
            self.assertEqual(self.transition(order).status_code, 400)
            self.stock("25", available)
        order.refresh_from_db()
        self.assertEqual(order.status, "PENDING")
        self.assertEqual(self.transition(order, "REJECTED").status_code, 200)

    def test_client_cannot_supply_order_or_payment_fields(self):
        for field, value in {
            "buyer": self.other.pk, "status": "ACCEPTED", "unit_price": "1.00",
            "asking_price": "1.00", "total_amount": "1.00", "payment_status": "PAID",
            "amount_paid": 1, "is_active": False, "esewa_transaction_id": "fake",
        }.items():
            with self.subTest(field=field):
                self.assertEqual(self.place(**{field: value}).status_code, 400)
        self.assertFalse(Order.objects.exists())
        order = self.pending()
        self.assertEqual(self.transition(order, quantity_kg="1").status_code, 400)
        self.stock("25")

    def test_ownership_required_for_all_mutations(self):
        order = self.pending()
        stranger = User.objects.create(username="different", role="FARMER", is_id_verified=True)
        self.assertEqual(self.transition(order, user=stranger).status_code, 404)
        self.assertEqual(self.cancel(order, self.other).status_code, 404)
        self.assertEqual(self.cancel(order, self.farmer).status_code, 403)
        self.assertEqual(self.transition(order).status_code, 200)
        self.assertEqual(self.transition(order, "COMPLETED", stranger).status_code, 404)
        url = f"/api/orders/{order.pk}/initiate-payment/"
        self.assertEqual(client_for(self.other).post(url).status_code, 404)
        self.stock("10")

    def test_acceptance_rechecks_stock_and_completion_never_deducts_twice(self):
        first, second = self.pending(), self.pending(user=self.other)
        self.assertEqual(self.transition(first).status_code, 200)
        self.assertEqual(self.transition(second).status_code, 400)
        for target in ("ACCEPTED", "REJECTED", "PENDING"):
            self.assertEqual(self.transition(first, target).status_code, 400)
        self.assertEqual(self.cancel(first).status_code, 404)
        self.assertEqual(self.transition(first, "COMPLETED").status_code, 200)
        for target in Order.Status.values:
            self.assertEqual(self.transition(first, target).status_code, 400)
        self.stock("10")
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual((first.status, second.status), ("COMPLETED", "PENDING"))
        self.assertEqual(self.listing.inventory_version, 1)

    def test_rejection_is_terminal_and_does_not_reduce_inventory(self):
        order = self.pending()
        for target in ("PENDING", "COMPLETED", "CANCELLED"):
            self.assertEqual(self.transition(order, target).status_code, 400)
        url = f"/api/orders/{order.pk}/status/"
        self.assertEqual(client_for(self.farmer).patch(url, {}).status_code, 400)
        self.assertEqual(self.transition(order, "REJECTED").status_code, 200)
        for target in Order.Status.values:
            self.assertEqual(self.transition(order, target).status_code, 400)
        self.assertEqual(self.cancel(order).status_code, 404)
        self.stock("25")

    def test_cancel_is_soft_and_terminal(self):
        order = self.pending()
        self.assertEqual(self.cancel(order).status_code, 204)
        self.assertEqual(self.cancel(order).status_code, 404)
        self.assertEqual(self.transition(order).status_code, 404)
        self.stock("25")
        order.refresh_from_db()
        self.assertFalse(order.is_active)
        self.assertEqual(client_for(self.buyer).get("/api/orders/my/").data["count"], 0)
        staff = User.objects.create_superuser(username="operator")
        self.assertEqual(client_for(staff).get("/api/admin/stats/").data["pending_orders"], 0)
        self.assertFalse(client_for(staff).get("/api/admin/orders/").data["results"][0]["is_active"])

    def test_sellout_requires_explicit_restock(self):
        order = self.pending("25.00")
        self.assertEqual(self.transition(order).status_code, 200)
        self.stock("0", False)
        self.assertEqual(self.client.get("/api/listings/").data["count"], 0)
        self.assertEqual(self.place("1").status_code, 400)
        farmer = client_for(self.farmer)
        self.assertEqual(farmer.patch(self.listing_url, {"is_available": True}).status_code, 400)
        response = farmer.patch(self.listing_url, {
            "quantity_kg": "5.50", "inventory_version": 1, "is_available": True,
        }, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["inventory_version"], 2)
        self.stock("5.50")

    def test_stale_full_listing_edit_cannot_restore_sold_stock(self):
        farmer = client_for(self.farmer)
        data = {"quantity_kg": "25", "crop_id": self.listing.crop_id, "asking_price": "12.50"}
        self.assertEqual(self.transition(self.pending()).status_code, 200)
        self.assertEqual(farmer.put(self.listing_url, data).status_code, 400)
        self.assertEqual(farmer.put(self.listing_url, dict(data, inventory_version=0)).status_code, 400)
        self.assertEqual(farmer.patch(self.listing_url, {"description": "Updated"}).status_code, 200)
        self.stock("10")
        self.assertEqual(self.listing.asking_price, Decimal("10.25"))
        self.assertEqual(farmer.patch(self.listing_url, {
            "quantity_kg": "8", "inventory_version": 1,
        }).status_code, 200)
        self.assertEqual(farmer.patch(self.listing_url, {
            "quantity_kg": "9", "inventory_version": 1,
        }).status_code, 400)
        self.stock("8")

    def test_order_price_survives_price_changes_and_drives_payment(self):
        order = self.pending("1.25")
        farmer = client_for(self.farmer)
        self.assertEqual(farmer.patch(self.listing_url, {"asking_price": "50"}).status_code, 200)
        self.assertEqual(self.transition(order).status_code, 200)
        buyer = client_for(self.buyer)
        record = buyer.get("/api/orders/my/").data["results"][0]
        self.assertEqual(record["asking_price"], "10.25")
        self.assertEqual(record["unit_price"], "10.25")
        self.assertEqual(record["total_amount"], "12.81")
        payment = buyer.post(f"/api/orders/{order.pk}/initiate-payment/", {"amount": "0.01"})
        self.assertEqual(payment.status_code, 200)
        self.assertEqual(payment.data["amount"], "12.81")
        self.assertEqual(payment.data["total_amount"], "12.81")
        self.assertEqual(self.pending("1").unit_price, Decimal("50.00"))

    def test_legacy_orders_have_no_price_fallback(self):
        order = self.pending()
        Order.objects.filter(pk=order.pk).update(unit_price=None, total_amount=None)
        self.assertEqual(self.transition(order).status_code, 400)
        self.stock("25")
        Order.objects.filter(pk=order.pk).update(status="ACCEPTED")
        buyer = client_for(self.buyer)
        record = buyer.get("/api/orders/my/").data["results"][0]
        for field in ("unit_price", "total_amount", "asking_price"):
            self.assertIsNone(record[field])
        self.assertEqual(buyer.post(f"/api/orders/{order.pk}/initiate-payment/").status_code, 400)
        order.refresh_from_db()
        self.assertEqual(order.esewa_transaction_id, "")
        self.assertEqual(self.transition(order, "COMPLETED").status_code, 200)
        order.refresh_from_db()
        self.assertIsNone(order.total_amount)

    def test_farmer_archival_keeps_history_and_prevents_crop_replacement(self):
        order = self.pending()
        self.assertEqual(self.transition(order).status_code, 200)
        farmer = client_for(self.farmer)
        other_crop = Crop.objects.create(name_nepali="टमाटर")
        self.assertEqual(farmer.patch(self.listing_url, {"crop_id": other_crop.pk}).status_code, 400)
        self.assertEqual(farmer.delete(self.listing_url).status_code, 204)
        self.stock("10", False)
        self.assertEqual(self.transition(order, "COMPLETED").status_code, 200)
        for user in (self.farmer, self.buyer):
            self.assertEqual(client_for(user).get("/api/orders/my/").data["results"][0]["id"], order.pk)

    def test_admin_delete_archives_even_with_cancelled_order(self):
        order = self.pending()
        self.assertEqual(self.cancel(order).status_code, 204)
        staff = User.objects.create_superuser(username="operator")
        response = client_for(staff).delete(f"/api/admin/listings/{self.listing.pk}/")
        self.assertEqual(response.status_code, 204)
        self.stock("25", False)
        self.assertFalse(self.listing.is_active)
        self.assertTrue(Order.objects.filter(pk=order.pk).exists())
        with self.assertRaises(ProtectedError):
            self.listing.delete()
        with self.assertRaises(ProtectedError):
            self.buyer.delete()
        model_admin = admin.site._registry[Order]
        self.assertFalse(model_admin.has_delete_permission(None, order))
        self.assertFalse(model_admin.has_change_permission(None, order))
        self.assertFalse(model_admin.has_add_permission(None))

    def test_admin_edit_does_not_restore_inventory_from_stale_object(self):
        order = self.pending()
        stale = Listing.objects.get(pk=self.listing.pk)
        self.assertEqual(self.transition(order).status_code, 200)
        listing_admin = admin.site._registry[Listing]
        self.assertIn("quantity_kg", listing_admin.get_readonly_fields(None, stale))
        stale.description = "New text"
        form = listing_admin.get_form(None, stale, fields=["description"])(
            data={"description": "New text"}, instance=stale, initial={"description": "Old text"},
        )
        self.assertTrue(form.is_valid(), form.errors)
        listing_admin.save_model(None, stale, form, True)
        self.stock("10")
        self.assertEqual(self.listing.description, "New text")

    def test_stock_constraints_enforced_in_database(self):
        for quantity in (-1, 0):
            with self.assertRaises(IntegrityError), transaction.atomic():
                Listing.objects.filter(pk=self.listing.pk).update(quantity_kg=quantity)
        self.stock("25")

    def test_failed_status_save_rolls_back_inventory(self):
        order = self.pending()
        with patch.object(Order, "save", side_effect=RuntimeError("simulated failure")):
            with self.assertRaisesRegex(RuntimeError, "simulated failure"):
                self.transition(order)
        order.refresh_from_db()
        self.assertEqual(order.status, "PENDING")
        self.stock("25")
        self.assertEqual(self.listing.inventory_version, 0)


class ConcurrencyTests(OrderFixtures, TransactionTestCase):
    def race(self, first, second):
        # Start both writes at their first row-lock query. No shared test
        # transaction or mocked locking: each thread gets its own DB session.
        ready = Barrier(2, timeout=10)

        def run(action):
            waited = False

            def synchronize(execute, sql, params, many, context):
                nonlocal waited
                if not waited and "FOR UPDATE" in sql:
                    waited = True
                    ready.wait()
                return execute(sql, params, many, context)

            try:
                with connection.cursor() as cursor:
                    cursor.execute("SET statement_timeout = '15s'")
                    cursor.execute("SELECT pg_backend_pid()")
                    pid = cursor.fetchone()[0]
                with connection.execute_wrapper(synchronize):
                    response = action()
                self.assertTrue(waited)
                return pid, response.status_code
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as workers:
            futures = [workers.submit(run, action) for action in (first, second)]
            left, right = [future.result(timeout=30) for future in futures]
        self.assertNotEqual(left[0], right[0])
        return left[1], right[1]

    def test_two_fifteen_kg_orders_compete_for_twenty_five(self):
        first, second = self.pending(), self.pending(user=self.other)
        results = self.race(lambda: self.transition(first), lambda: self.transition(second))
        self.assertCountEqual(results, [200, 400])
        self.assertCountEqual(Order.objects.values_list("status", flat=True), ["ACCEPTED", "PENDING"])
        self.stock("10")
        self.assertEqual(self.listing.inventory_version, 1)

    def test_two_valid_orders_both_deduct_without_lost_updates(self):
        first, second = self.pending("10"), self.pending("15", self.other)
        results = self.race(lambda: self.transition(first), lambda: self.transition(second))
        self.assertEqual(results, (200, 200))
        self.stock("0", False)
        self.assertEqual(self.listing.inventory_version, 2)

    def test_duplicate_acceptance(self):
        order = self.pending("5")
        results = self.race(lambda: self.transition(order), lambda: self.transition(order))
        self.assertCountEqual(results, [200, 400])
        self.stock("20")
        order.refresh_from_db()
        self.assertEqual(order.status, "ACCEPTED")

    def test_cancel_against_accept(self):
        order = self.pending()
        results = self.race(lambda: self.cancel(order), lambda: self.transition(order))
        order.refresh_from_db()
        self.assertIn(results, ((204, 404), (404, 200)))
        if results == (204, 404):
            self.assertFalse(order.is_active)
            self.assertEqual(order.status, "PENDING")
            self.stock("25")
        else:
            self.assertTrue(order.is_active)
            self.assertEqual(order.status, "ACCEPTED")
            self.stock("10")

    def test_full_listing_edit_against_accept(self):
        order = self.pending()
        data = {"crop_id": self.listing.crop_id, "quantity_kg": "25.00", "asking_price": "11.00"}
        results = self.race(
            lambda: client_for(self.farmer).put(self.listing_url, data),
            lambda: self.transition(order),
        )
        self.assertIn(results, ((200, 200), (400, 200)))
        self.stock("10")
        order.refresh_from_db()
        self.assertEqual(order.status, "ACCEPTED")
        self.assertEqual(order.unit_price, Decimal("10.25"))


class LegacyMigrationTests(TransactionTestCase):
    def test_preserve_history_without_inventing_prices_or_replaying_deductions(self):
        executor = MigrationExecutor(connection)
        latest = executor.loader.graph.leaf_nodes()
        previous = [("orders", "0003_order_payment_fields"), ("listings", "0003_savedlisting")]
        self.addCleanup(lambda: MigrationExecutor(connection).migrate(latest))
        old = executor.migrate(previous).apps
        users = old.get_model("users", "User").objects
        farmer = users.create(username="old-farmer", role="FARMER")
        buyer = users.create(username="old-buyer", role="BUYER")
        crop = old.get_model("crops", "Crop").objects.create(name_nepali="आलु")
        listings = old.get_model("listings", "Listing").objects
        listing = listings.create(farmer=farmer, crop=crop, quantity_kg=25, asking_price=90)
        invalid = listings.create(farmer=farmer, crop=crop, quantity_kg=-1, asking_price=90)
        orders = old.get_model("orders", "Order").objects
        paid = orders.create(
            buyer=buyer, listing=listing, quantity_kg=2, status="COMPLETED",
            payment_status="PAID", amount_paid=Decimal("30.00"),
        )
        unpaid = orders.create(buyer=buyer, listing=listing, quantity_kg=15, status="ACCEPTED")
        MigrationExecutor(connection).migrate(latest)
        self.assertEqual(Listing.objects.get(pk=listing.pk).quantity_kg, 25)
        closed = Listing.objects.get(pk=invalid.pk)
        self.assertEqual(closed.quantity_kg, 0)
        self.assertFalse(closed.is_available)
        self.assertEqual(Order.objects.get(pk=paid.pk).amount_paid, Decimal("30.00"))
        self.assertEqual(Order.objects.filter(unit_price=None, total_amount=None).count(), 2)
        user = User.objects.get(pk=buyer.pk)
        response = client_for(user).post(f"/api/orders/{unpaid.pk}/initiate-payment/")
        self.assertEqual(response.status_code, 400)
