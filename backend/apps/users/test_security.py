from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.conf import settings
from django.core.cache import cache
from django.core.files.storage import default_storage
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from apps.crops.models import Crop
from apps.listings.models import Listing
from apps.orders.models import Order
from .models import User
from .tests import STRONG_PASSWORD, _fake_photo, _reg


@override_settings(CACHES={"default": {
    "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
    "LOCATION": "security-tests",
}}, RATELIMIT_ENABLE=False, EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class SecurityTests(APITestCase):
    def setUp(self):
        cache.clear()
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        media = override_settings(MEDIA_ROOT=Path(temp.name) / "media")
        media.enable()
        self.addCleanup(media.disable)
        self.buyer = User.objects.create_user(
            username="9811111111", phone="9811111111", password=STRONG_PASSWORD,
        )
        self.farmer = User.objects.create_user(
            username="9822222222", phone="9822222222", password=STRONG_PASSWORD,
            role="FARMER", is_id_verified=True,
        )
        self.url = f"/api/admin/users/{self.farmer.pk}/verify/"

    def login(self, user):
        return self.client.post("/api/auth/login/", {
            "username": user.username, "password": STRONG_PASSWORD,
        })

    def test_public_admin_rejected(self):
        self.assertEqual(_reg(self.client, role="ADMIN").status_code, 400)
        self.assertFalse(User.objects.filter(role="ADMIN").exists())

    def test_registration_cannot_set_privileges_or_verification(self):
        response = _reg(
            self.client, role="BUYER", is_staff=True, is_superuser=True,
            is_id_verified=True, is_phone_verified=True, is_verified=True,
        )
        self.assertEqual(response.status_code, 201)
        user = User.objects.get(phone="9800000000")
        self.assertEqual(user.role, User.Role.BUYER)
        self.assertFalse(user.is_staff or user.is_superuser)
        self.assertFalse(user.is_verified or user.is_id_verified or user.is_phone_verified)

    def test_phone_required(self):
        response = self.client.post("/api/auth/register/", {
            "role": "BUYER", "password": STRONG_PASSWORD,
        })
        self.assertEqual(response.status_code, 400)
        self.assertIn("phone", response.data)

    def test_existing_login_cannot_be_reused(self):
        User.objects.create_user(username="9800000000")
        self.assertEqual(_reg(self.client, role="BUYER").status_code, 400)

    def test_profile_protected(self):
        self.client.force_authenticate(self.buyer)
        for key, value in {
            "role": "ADMIN", "username": "another", "phone": "9800000000",
            "is_phone_verified": True, "is_verified": True, "is_id_verified": True,
            "is_staff": True, "is_superuser": True, "is_active": False,
        }.items():
            with self.subTest(key=key):
                original = getattr(self.buyer, key)
                response = self.client.patch("/api/auth/me/", {key: value}, format="json")
                self.assertEqual(response.status_code, 400)
                self.buyer.refresh_from_db()
                self.assertEqual(getattr(self.buyer, key), original)

    def test_profile_can_echo_phone_and_edit_name(self):
        self.client.force_authenticate(self.buyer)
        response = self.client.patch("/api/auth/me/", {
            "full_name": "Sita", "phone": self.buyer.phone,
        })
        self.assertEqual(response.data["full_name"], "Sita")

    def test_profile_photo_rules(self):
        self.client.force_authenticate(self.buyer)
        response = self.client.patch("/api/auth/me/", {"profile_photo": _fake_photo("x.gif")})
        self.assertEqual(response.status_code, 400)

    def test_admin_role_alone_does_not_grant_access(self):
        self.buyer.role = "ADMIN"
        self.client.force_authenticate(self.buyer)
        self.assertEqual(self.client.get("/api/admin/users/").status_code, 403)

    def test_removed_staff_privileges_revoke_admin_login_and_tokens(self):
        admin = User.objects.create_superuser(username="admin", password=STRONG_PASSWORD)
        access = self.login(admin).data["access"]
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
        self.assertEqual(self.client.get("/api/admin/users/").status_code, 200)
        User.objects.filter(pk=admin.pk).update(is_staff=False, is_superuser=False)
        self.assertEqual(self.client.get("/api/admin/users/").status_code, 401)
        self.assertEqual(self.client.post("/api/auth/refresh/").status_code, 401)
        self.assertEqual(self.login(admin).status_code, 403)

    def test_explicit_decisions_only(self):
        admin = User.objects.create_superuser(username="admin", password=STRONG_PASSWORD)
        self.client.force_authenticate(admin)
        for data in ({}, {"action": "typo"}, {"is_id_verified": True}, {"is_id_verified": 0},
                     {"action": "verify", "is_id_verified": False}):
            self.assertEqual(self.client.patch(self.url, data, format="json").status_code, 400)
        response = self.client.patch(self.url, {"is_id_verified": False}, format="json")
        self.assertEqual(response.status_code, 200)
        self.farmer.refresh_from_db()
        self.assertFalse(self.farmer.is_id_verified)

    def test_revoked_farmer_loses_access_and_refresh(self):
        access = self.login(self.farmer).data["access"]
        self.farmer.is_id_verified = False
        self.farmer.save()
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
        self.assertEqual(self.client.get("/api/auth/me/").status_code, 401)
        self.assertEqual(self.client.post("/api/auth/refresh/").status_code, 401)

    def test_private_listing_and_order_contacts(self):
        listing = Listing.objects.create(
            farmer=self.farmer, crop=Crop.objects.create(name_nepali="आलु"),
            quantity_kg=20, asking_price=5, district="काठमाडौं",
        )
        response = self.client.get("/api/listings/")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("farmer_phone", response.data["results"][0])
        self.assertNotIn(self.farmer.phone, str(response.data))
        self.client.force_authenticate(self.buyer)
        order = Order.objects.create(listing=listing, buyer=self.buyer, quantity_kg=1)
        self.assertNotIn(self.farmer.phone, str(self.client.get("/api/orders/my/").data))
        order.status = Order.Status.ACCEPTED
        order.save()
        self.assertIn(self.farmer.phone, str(self.client.get("/api/orders/my/").data))
        self.client.force_authenticate(self.farmer)
        for state in (Order.Status.ACCEPTED, Order.Status.COMPLETED, Order.Status.REJECTED):
            order.status = state
            order.save(update_fields=["status"])
            data = self.client.get("/api/orders/my/").data["results"][0]
            if state == Order.Status.REJECTED:
                self.assertIsNone(data["buyer_phone"])
                self.assertIsNone(data["farmer_phone"])
            else:
                self.assertEqual(data["buyer_phone"], self.buyer.phone)
        self.client.force_authenticate(User.objects.create_user(username="other"))
        self.assertEqual(self.client.get("/api/orders/my/").data["results"], [])

    @patch("apps.users.otp.send_otp_sms", return_value=True)
    def test_grace_recovery_is_phone_only_and_single_use(self, sms):
        access = self.login(self.buyer).data["access"]
        self.buyer.date_joined = timezone.now() - timedelta(days=2)
        self.buyer.save()
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
        self.assertEqual(self.client.get("/api/auth/me/").status_code, 401)
        self.assertEqual(self.client.post("/api/auth/refresh/").status_code, 401)
        self.client.credentials()
        denied = self.login(self.buyer)
        self.assertEqual(denied.status_code, 403)
        self.assertNotIn("access", denied.data)
        self.assertNotIn("kisanbazar_refresh", denied.cookies)
        token = denied.data["verification_token"]
        self.client.credentials(HTTP_AUTHORIZATION=f"Verification {token}")
        self.assertEqual(self.client.get("/api/auth/me/").status_code, 401)
        self.assertEqual(self.client.post("/api/auth/send-otp/").status_code, 200)
        data = {"otp": sms.call_args.args[1]}
        self.assertEqual(self.client.post("/api/auth/verify-otp/", data).status_code, 200)
        self.assertEqual(self.client.post("/api/auth/verify-otp/", data).status_code, 401)
        self.client.credentials()
        self.assertEqual(self.login(self.buyer).status_code, 200)

    def test_recovery_requires_password_and_expires(self):
        self.buyer.date_joined = timezone.now() - timedelta(days=2)
        self.buyer.save()
        response = self.client.post("/api/auth/login/", {
            "username": self.buyer.username, "password": "wrong",
        })
        self.assertNotIn("verification_token", response.data)
        token = self.login(self.buyer).data["verification_token"]
        self.client.credentials(HTTP_AUTHORIZATION=f"Verification {token}")
        with patch("time.time", return_value=timezone.now().timestamp() + 901):
            self.assertEqual(self.client.post("/api/auth/send-otp/").status_code, 401)

    @patch("apps.users.otp.send_otp_sms", return_value=True)
    def test_attempt_budget_invalidates_code(self, sms):
        self.client.force_authenticate(self.buyer)
        self.client.post("/api/auth/send-otp/")
        for expected in (400, 400, 400, 400, 429):
            response = self.client.post("/api/auth/verify-otp/", {"otp": "000000"})
            self.assertEqual(response.status_code, expected)
        response = self.client.post("/api/auth/verify-otp/", {"otp": sms.call_args.args[1]})
        self.assertEqual(response.status_code, 400)
        self.buyer.refresh_from_db()
        self.assertFalse(self.buyer.is_phone_verified)

    @patch("apps.users.otp.send_otp_sms", return_value=True)
    def test_cooldown_and_hourly_limit(self, sms):
        self.client.force_authenticate(self.buyer)
        now = timezone.now().timestamp()
        for seconds, expected in ((0, 200), (1, 429), (61, 200), (122, 200),
                                  (183, 429), (3601, 200)):
            with patch("time.time", return_value=now + seconds):
                response = self.client.post("/api/auth/send-otp/")
                self.assertEqual(response.status_code, expected)
        self.assertEqual(sms.call_count, 4)

    @patch("apps.users.otp.send_otp_sms", return_value=True)
    def test_replacement_and_replay(self, sms):
        self.client.force_authenticate(self.buyer)
        with patch("apps.users.otp.secrets.randbelow", side_effect=[1, 2]):
            self.client.post("/api/auth/send-otp/")
            with patch("time.time", return_value=timezone.now().timestamp() + 61):
                self.client.post("/api/auth/send-otp/")
        old, new = [call.args[1] for call in sms.call_args_list]
        for code, expected in ((old, 400), (new, 200), (new, 400)):
            response = self.client.post("/api/auth/verify-otp/", {"otp": code})
            self.assertEqual(response.status_code, expected)

    @patch("apps.users.otp.send_otp_sms", return_value=False)
    def test_failed_sms_does_not_activate_challenge(self, sms):
        self.client.force_authenticate(self.buyer)
        response = self.client.post("/api/auth/send-otp/")
        self.assertEqual(response.status_code, 503)
        response = self.client.post("/api/auth/verify-otp/", {"otp": sms.call_args.args[1]})
        self.assertEqual(response.status_code, 400)

    @patch("apps.users.otp.send_otp_sms", return_value=True)
    def test_password_reset_invalidates_recovery_token_and_outstanding_code(self, sms):
        self.buyer.date_joined = timezone.now() - timedelta(days=2)
        self.buyer.save()
        token = self.login(self.buyer).data["verification_token"]
        self.client.credentials(HTTP_AUTHORIZATION=f"Verification {token}")
        self.assertEqual(self.client.post("/api/auth/send-otp/").status_code, 200)
        data = {"otp": sms.call_args.args[1]}
        self.buyer.set_password("NewSecurePass2")
        self.buyer.save(update_fields=["password"])
        self.assertEqual(self.client.post("/api/auth/verify-otp/", data).status_code, 401)
        fresh = self.client.post("/api/auth/login/", {
            "username": self.buyer.username, "password": "NewSecurePass2",
        }).data["verification_token"]
        self.client.credentials(HTTP_AUTHORIZATION=f"Verification {fresh}")
        self.assertEqual(self.client.post("/api/auth/verify-otp/", data).status_code, 400)
        self.buyer.refresh_from_db()
        self.assertFalse(self.buyer.is_phone_verified)

    def test_malformed_password_change_is_rejected(self):
        self.client.force_authenticate(self.buyer)
        for data in ([], {"current_password": STRONG_PASSWORD, "new_password": None,
                          "confirm_password": None}):
            response = self.client.post("/api/auth/change-password/", data, format="json")
            self.assertEqual(response.status_code, 400)
        self.buyer.refresh_from_db()
        self.assertTrue(self.buyer.check_password(STRONG_PASSWORD))

    def test_disabled_account_cannot_refresh_or_access(self):
        access = self.login(self.buyer).data["access"]
        self.buyer.is_active = False
        self.buyer.save()
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
        self.assertEqual(self.client.get("/api/auth/me/").status_code, 401)
        response = self.client.post("/api/auth/refresh/")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.cookies["kisanbazar_refresh"]["max-age"], 0)

    def test_password_change_revokes_tokens(self):
        access = self.login(self.buyer).data["access"]
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
        response = self.client.post("/api/auth/change-password/", {
            "current_password": STRONG_PASSWORD, "new_password": "NewSecurePass2",
            "confirm_password": "NewSecurePass2",
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get("/api/auth/me/").status_code, 401)
        self.assertEqual(self.client.post("/api/auth/refresh/").status_code, 401)

    def test_logout_with_invalid_bearer_blacklists_cookie(self):
        self.login(self.buyer)
        original = self.client.cookies["kisanbazar_refresh"].value
        self.client.credentials(HTTP_AUTHORIZATION="Bearer invalid")
        self.assertEqual(self.client.post("/api/auth/logout/").status_code, 200)
        self.client.cookies["kisanbazar_refresh"] = original
        self.assertEqual(self.client.post("/api/auth/refresh/").status_code, 401)

    def test_rotation_invalidates_old_cookie(self):
        self.login(self.buyer)
        original = self.client.cookies["kisanbazar_refresh"].value
        response = self.client.post("/api/auth/refresh/")
        self.assertEqual(response.status_code, 200)
        self.assertNotEqual(response.cookies["kisanbazar_refresh"].value, original)
        self.assertTrue(response.cookies["kisanbazar_refresh"]["httponly"])
        self.client.cookies["kisanbazar_refresh"] = original
        self.assertEqual(self.client.post("/api/auth/refresh/").status_code, 401)

    def test_staff_without_admin_role_cannot_access_custom_apis(self):
        self.buyer.is_staff = True
        self.client.force_authenticate(self.buyer)
        self.assertEqual(self.client.get("/api/admin/users/").status_code, 403)
        self.assertEqual(self.client.post("/api/alerts/test-sms/").status_code, 403)

    def test_id_images_require_admin_access(self):
        response = _reg(
            self.client, role="FARMER", id_number="private-id",
            id_front_photo=_fake_photo("personal-name.jpg"),
        )
        self.assertEqual(response.status_code, 201)
        self.assertNotIn("id_front_photo", response.data)
        self.assertNotIn("id_number", response.data)
        farmer = User.objects.get(username="9800000000")
        image = farmer.id_front_photo
        self.assertTrue(Path(image.path).is_file())
        self.assertNotIn(settings.MEDIA_ROOT, Path(image.path).parents)
        self.assertNotIn("personal-name", image.name)
        with self.assertRaises(NotImplementedError):
            _ = image.url
        self.assertEqual(self.client.get(settings.MEDIA_URL + image.name).status_code, 404)
        url = f"/api/admin/users/{farmer.pk}/documents/front/"
        self.assertEqual(self.client.get(url).status_code, 401)
        self.client.force_authenticate(self.buyer)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_authenticate(User.objects.create_superuser(username="admin"))
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response["Cache-Control"])
        self.assertTrue(response.streaming)
        # Exhaust the test client's iterator so Django handles request_finished.
        self.assertEqual(b"".join(response.streaming_content), _fake_photo().read())
        self.assertTrue(response.closed)
        users = self.client.get("/api/admin/users/", {"search": farmer.username})
        self.assertEqual(users.status_code, 200)
        self.assertEqual(users.data["results"][0]["id_front_photo"], "http://testserver" + url)
        self.assertNotIn(image.name, str(users.data))

    def test_existing_id_stays_readable_only_through_admin_api(self):
        name = default_storage.save("id_photos/legacy.jpg", _fake_photo())
        self.farmer.id_back_photo = name
        self.farmer.save(update_fields=["id_back_photo"])
        self.assertEqual(self.client.get(settings.MEDIA_URL + name).status_code, 404)
        self.client.force_authenticate(User.objects.create_superuser(username="admin"))
        url = f"/api/admin/users/{self.farmer.pk}/documents/"
        response = self.client.get(url + "back/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(b"".join(response.streaming_content), _fake_photo().read())
        self.assertEqual(self.client.get(url + "front/").status_code, 404)
        self.assertEqual(self.client.get(url + "unknown/").status_code, 404)
        default_storage.delete(name)
        self.assertEqual(self.client.get(url + "back/").status_code, 404)

    @override_settings(SPARROW_SMS_TOKEN="mock-only")
    @patch("apps.alerts.sms.requests.post")
    def test_logs_do_not_include_phone_otp_or_payment_details(self, post):
        from apps.alerts.sms import send_otp_sms
        from apps.orders.views import _esewa_signature
        post.return_value.json.return_value = {"response_code": 400, "message": "private text"}
        with patch("builtins.print") as output, self.assertLogs("apps.alerts.sms") as logs:
            self.assertFalse(send_otp_sms(self.buyer.phone, "123456"))
            _esewa_signature("20.00", "fake-transaction", "fake-merchant")
        output.assert_not_called()
        for private in (self.buyer.phone, "123456", "private text", "mock-only"):
            self.assertNotIn(private, str(logs.output))

    @override_settings(RATELIMIT_ENABLE=True)
    def test_login_and_registration_limits(self):
        for _ in range(5):
            self.assertEqual(self.login(self.buyer).status_code, 200)
        self.assertEqual(self.login(self.buyer).status_code, 403)
        for _ in range(3):
            self.assertEqual(self.client.post("/api/auth/register/", {}).status_code, 400)
        self.assertEqual(self.client.post("/api/auth/register/", {}).status_code, 403)

    def test_no_fallback_to_phone_in_display_name(self):
        self.farmer.full_name = "98 2222 2222"
        self.assertNotIn("98", self.farmer.display_name)
        self.farmer.full_name = "९८ २२२२ २२२२"
        self.assertEqual(self.farmer.display_name, self.farmer.get_role_display())
        self.farmer.full_name = "Ram"
        self.assertEqual(self.farmer.display_name, "Ram")

    def test_admin_cannot_verify_buyer(self):
        self.client.force_authenticate(User.objects.create_superuser(username="admin"))
        response = self.client.patch(
            f"/api/admin/users/{self.buyer.pk}/verify/", {"action": "verify"}, format="json",
        )
        self.assertEqual(response.status_code, 404)
        self.buyer.refresh_from_db()
        self.assertFalse(self.buyer.is_id_verified)
