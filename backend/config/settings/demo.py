import os

# Disable external services before loading base settings
os.environ.update({
    "EMAIL_HOST": "",
    "EMAIL_PORT": "587",
    "EMAIL_HOST_USER": "",
    "EMAIL_HOST_PASSWORD": "",
    "SPARROW_SMS_TOKEN": "",
    "ESEWA_SECRET_KEY": "",
    "ESEWA_MERCHANT_ID": "",
    "KALIMATI_URL": "",
})

from .base import *

DEBUG = False
DEMO_MODE = True

# Render hostname
RENDER_HOST = os.getenv("RENDER_EXTERNAL_HOSTNAME")

ALLOWED_HOSTS = (
    [RENDER_HOST] if RENDER_HOST
    else ["localhost", "127.0.0.1"]
)

# Security
SECURE_SSL_REDIRECT = True
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_HSTS_SECONDS = 3600

if RENDER_HOST:
    SECURE_PROXY_SSL_HEADER = (
        "HTTP_X_FORWARDED_PROTO", "https"
    )
    CSRF_TRUSTED_ORIGINS = [f"https://{RENDER_HOST}"]

# Frontend and backend will share one domain
CORS_ALLOWED_ORIGINS = []

# Disable external email delivery
EMAIL_BACKEND = "django.core.mail.backends.dummy.EmailBackend"

# Static files
MIDDLEWARE = list(MIDDLEWARE)
MIDDLEWARE.insert(1, "whitenoise.middleware.WhiteNoiseMiddleware")

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

# Demo restrictions
ROOT_URLCONF = "config.demo_urls"

# React production build
FRONTEND_DIST = BASE_DIR.parent / "frontend" / "dist"
WHITENOISE_ROOT = str(FRONTEND_DIST)

TEMPLATES[0]["DIRS"] = [
    FRONTEND_DIST,
    *TEMPLATES[0]["DIRS"],
]
