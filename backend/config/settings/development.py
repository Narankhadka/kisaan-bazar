"""
Development settings for किसान बजार.
"""
import secrets

from .base import *  # noqa: F401, F403

DEBUG = True

ALLOWED_HOSTS = ["localhost", "127.0.0.1", "0.0.0.0"]

# Disable rate limiting in development/tests — active only in production
RATELIMIT_ENABLE = False

# Allow only the Vite dev server in development
CORS_ALLOWED_ORIGINS = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
]
CORS_ALLOW_CREDENTIALS = True

# Keep development email in memory, away from logs
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"

# Django Debug Toolbar (optional — install separately)
# INSTALLED_APPS += ["debug_toolbar"]

# eSewa Payment
ESEWA_MERCHANT_ID  = env("ESEWA_MERCHANT_ID",  default="EPAYTEST")
ESEWA_SECRET_KEY   = env("ESEWA_SECRET_KEY", default=secrets.token_hex(32))
ESEWA_URL          = env("ESEWA_URL",          default="https://rc-epay.esewa.com.np")
ESEWA_SUCCESS_URL  = env("ESEWA_SUCCESS_URL",  default="http://localhost:5173/payment/success")
ESEWA_FAILURE_URL  = env("ESEWA_FAILURE_URL",  default="http://localhost:5173/payment/failure")
