from .settings import *


# Isolated database for authentication tests
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": ":memory:",
    }
}

EMAIL_BACKEND = (
    "django.core.mail.backends.locmem.EmailBackend"
)


# Use the isolated test database for audit dashboard tests
AUDIT_DB_ALIAS = "default"


# Isolated password recovery tests
TRMS_RESET_ORIGIN = "http://127.0.0.1:8000"


# Allow isolated test requests over HTTP
SECURE_SSL_REDIRECT = False

SECURE_HSTS_SECONDS = 0