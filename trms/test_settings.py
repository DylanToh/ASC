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