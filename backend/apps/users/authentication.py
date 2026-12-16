from datetime import timedelta

from django.core import signing
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.authentication import JWTAuthentication

from .models import User


def eligibility_error(user):
    if not user.is_active:
        return "inactive"
    if user.role == User.Role.ADMIN:
        return None if user.is_staff else "unauthorized"
    if user.role not in (User.Role.FARMER, User.Role.BUYER):
        return "unauthorized"
    if user.role == User.Role.FARMER and not user.is_id_verified:
        return "pending_verification"
    if not user.is_phone_verified and timezone.now() >= user.date_joined + timedelta(days=1):
        return "phone_not_verified"
    return None


class EligibleJWTAuthentication(JWTAuthentication):
    def get_user(self, validated_token):
        user = super().get_user(validated_token)
        if eligibility_error(user):
            raise AuthenticationFailed("Account is no longer eligible.")
        return user


def _recovery_binding(user):
    return salted_hmac("phone-recovery", f"{user.phone}:{user.password}").hexdigest()


def verification_token(user):
    return signing.dumps([user.pk, _recovery_binding(user)], salt="phone-only")


class VerificationAuthentication(BaseAuthentication):
    """Only installed on OTP views. Never accepted as a JWT."""

    def authenticate(self, request):
        parts = get_authorization_header(request).split()
        if not parts or parts[0] != b"Verification":
            return None
        try:
            if len(parts) != 2:
                raise ValueError
            pk, binding = signing.loads(parts[1].decode(), salt="phone-only", max_age=900)
            user = User.objects.get(pk=pk)
            if eligibility_error(user) != "phone_not_verified" or not constant_time_compare(
                binding, _recovery_binding(user)
            ):
                raise ValueError
        except (ValueError, signing.BadSignature, User.DoesNotExist):
            raise AuthenticationFailed("Invalid or expired verification token.")
        return user, None
