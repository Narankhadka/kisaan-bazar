"""
Sparrow SMS service for किसान बजार.
Nepal's Sparrow SMS gateway: https://api.sparrowsms.com/v2/sms/
"""
import logging

import requests
from django.conf import settings

logger = logging.getLogger(__name__)

SPARROW_API_URL = "https://api.sparrowsms.com/v2/sms/"
SPARROW_SENDER  = "KisanBazar"


class SparrowSMS:
    """
    Thin wrapper around the Sparrow SMS v2 API.

    Usage:
        sms = SparrowSMS()
        ok  = sms.send_sms("9800000001", "Hello!")

    The send_sms() method never raises — it logs errors and returns False
    so callers can fire-and-forget without try/except.
    """

    def __init__(self):
        self.token = getattr(settings, "SPARROW_SMS_TOKEN", "")

    def is_configured(self) -> bool:
        """Return True only when a real token is present in settings."""
        return bool(self.token) and self.token != "your-sparrow-token"

    def send_sms(self, phone: str, message: str) -> bool:
        """
        Send a single SMS.

        Args:
            phone:   Recipient's mobile number (e.g. "9800000001").
            message: SMS body (keep under 160 chars for one credit).

        Returns:
            True  — Sparrow accepted the request (response_code 200).
            False — Not configured, network error, or API rejection.
        """
        if not self.is_configured():
            logger.debug("Sparrow SMS not configured")
            return False

        if not phone:
            logger.warning("send_sms called with empty phone number")
            return False

        payload = {
            "token": self.token,
            "from":  SPARROW_SENDER,
            "to":    phone,
            "text":  message,
        }

        try:
            resp = requests.post(SPARROW_API_URL, json=payload, timeout=10)
            resp.raise_for_status()

            data = resp.json()
            # Sparrow returns response_code 200 on success
            if data.get("response_code") == 200:
                logger.info("SMS accepted by provider")
                return True
            logger.warning("SMS rejected by provider")
        except requests.Timeout:
            logger.warning("SMS provider timed out")
        except requests.RequestException:
            logger.warning("SMS provider request failed")
        except (TypeError, ValueError, AttributeError):
            logger.warning("Invalid SMS provider response")
        return False


def send_otp_sms(phone: str, otp: str) -> bool:
    """Never log or echo the challenge, even when SMS is unavailable."""
    message = f"किसान बजार: तपाईंको OTP कोड {otp} हो। यो १० मिनेटमा म्याद सकिन्छ।"
    return SparrowSMS().send_sms(phone, message)


def build_price_alert_sms(crop_nepali: str, avg_price, threshold: str) -> str:
    """
    Build the standard Nepali price-alert SMS message.
    Kept short to fit in one SMS credit (≤ 160 chars).

    Format:
        किसान बजार: आलु को मूल्य रु.20.00 पुग्यो।
        आपको alert threshold रु.25.00 थियो।
    """
    return (
        f"किसान बजार: {crop_nepali} को मूल्य रु.{avg_price} पुग्यो। "
        f"आपको alert threshold रु.{threshold} थियो।"
    )
