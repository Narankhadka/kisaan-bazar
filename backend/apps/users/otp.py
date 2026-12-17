"""Short-lived phone challenges. Verify under a lock on the user's database row."""
import secrets

from django.core.cache import cache
from django.utils.crypto import constant_time_compare, salted_hmac
from rest_framework.exceptions import APIException, Throttled, ValidationError

from apps.alerts.sms import send_otp_sms

MAX_ATTEMPTS = 5


class SMSUnavailable(APIException):
    status_code = 503
    default_detail = "SMS delivery unavailable. Please try again later."


def _digest(user, code):
    return salted_hmac(
        "phone-otp", f"{user.pk}:{user.phone}:{user.password}:{code}", algorithm="sha256"
    ).hexdigest()


def _increment(key, ttl):
    # Atomic across Redis clients. A key may expire between add and incr.
    if cache.add(key, 1, timeout=ttl):
        return 1
    try:
        return cache.incr(key)
    except ValueError:
        raise Throttled(wait=1)


def send_code(user):
    key = f"phone-otp:{user.pk}"
    if not cache.add(key + ":cooldown", 1, timeout=60):
        raise Throttled(wait=60)
    counter = key + ":hour"
    if _increment(counter, 3600) > 3:
        raise Throttled()
    code = str(100000 + secrets.randbelow(900000))
    if not send_otp_sms(user.phone, code):
        raise SMSUnavailable()
    cache.set(key, _digest(user, code), timeout=600)
    cache.delete(key + ":attempts")


def verify_code(user, code):
    key = f"phone-otp:{user.pk}"
    digest = cache.get(key)
    if user.is_phone_verified or not digest:
        raise ValidationError({"error": "OTP म्याद सकियो वा उपलब्ध छैन।"})
    attempts = key + ":attempts"
    count = _increment(attempts, 600)
    if count > MAX_ATTEMPTS:
        raise Throttled()
    code = code.strip() if isinstance(code, str) else ""
    valid_format = len(code) == 6 and code.isascii() and code.isdigit()
    if not valid_format or not constant_time_compare(digest, _digest(user, code)):
        if count == MAX_ATTEMPTS:
            cache.delete(key)
            raise Throttled()
        raise ValidationError({"error": "OTP गलत छ"})
    cache.delete_many([key, attempts])
    user.is_phone_verified = True
    # Clear any legacy challenge without ever trusting its plaintext value.
    user.phone_otp = ""
    user.phone_otp_created_at = None
    user.save(update_fields=["is_phone_verified", "phone_otp", "phone_otp_created_at"])
