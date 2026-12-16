"""
Production settings for किसान बजार.
"""
from urllib.parse import urlsplit

from django.core.exceptions import ImproperlyConfigured

from .base import *  # noqa: F401, F403

DEBUG = False

ALLOWED_HOSTS = env.list("ALLOWED_HOSTS")  # noqa: F405

# Security hardening
SECURE_HSTS_SECONDS = 31536000
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True
SECURE_SSL_REDIRECT = True
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True

# CORS — only allow the production frontend
CORS_ALLOWED_ORIGINS = env.list("CORS_ALLOWED_ORIGINS", default=[])  # noqa: F405
CORS_ALLOW_CREDENTIALS = True

# Use real SMTP in production
EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"

# Keep development payment credentials and callback defaults out of production.
ESEWA_MERCHANT_ID = env("ESEWA_MERCHANT_ID")
ESEWA_SECRET_KEY = env("ESEWA_SECRET_KEY")
ESEWA_URL = env("ESEWA_URL")
ESEWA_SUCCESS_URL = env("ESEWA_SUCCESS_URL")
ESEWA_FAILURE_URL = env("ESEWA_FAILURE_URL")

if not ESEWA_SECRET_KEY.strip() or ESEWA_MERCHANT_ID.strip() in ("", "EPAYTEST"):
    raise ImproperlyConfigured("Live payment credentials are required.")
for url in (ESEWA_URL, ESEWA_SUCCESS_URL, ESEWA_FAILURE_URL):
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.hostname in (
        "localhost", "127.0.0.1", "rc-epay.esewa.com.np",
    ):
        raise ImproperlyConfigured("Live HTTPS payment endpoints are required.")
if SPARROW_SMS_TOKEN.strip() in ("", "your-sparrow-token"):
    raise ImproperlyConfigured("Live SMS credentials are required.")
