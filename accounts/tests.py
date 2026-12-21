from secrets import token_urlsafe

from django.contrib.auth.models import Group
from django.core.cache import cache
from django.test import TestCase

from .models import User
from .roles import Role

from unittest.mock import patch

from cryptography.fernet import Fernet
import pyotp

from django.utils import timezone

from .models import StaffDevice


class PortalTests(TestCase):

    def test_company_session(self):

        cache.delete("signin:127.0.0.1")

        password = token_urlsafe(24)

        user = User.objects.create_user(
            "demo@example.test",
            password
        )

        group = Group.objects.create(
            name=Role.COMPANY
        )

        user.groups.add(group)

        data = {
            "username": user.email,
            "password": password
        }

        # Verify successful authentication
        self.assertRedirects(
            self.client.post("/", data),
            "/account/"
        )

        # Verify authenticated account access
        self.assertContains(
            self.client.get("/account/"),
            user.email
        )

        # Simulate role revocation
        user.groups.remove(group)

        self.assertEqual(
            self.client.get("/account/").status_code,
            302
        )

        # Verify login rejection after revocation
        self.assertContains(
            self.client.post("/", data),
            "Sign-in failed"
        )

        self.assertNotIn(
            "_auth_user_id",
            self.client.session
        )



class StaffTests(TestCase):

    def test_staff_login(self):

        cache.clear()

        password = token_urlsafe(24)

        user = User.objects.create_user(
            "officer@example.test",
            password
        )

        group = Group.objects.create(
            name=Role.PROCUREMENT
        )

        user.groups.add(group)

        # Isolated test encryption key
        key = Fernet(Fernet.generate_key())

        secret = pyotp.random_base32()

        StaffDevice.objects.create(
            user=user,
            encrypted_secret=key.encrypt(
                secret.encode()
            )
        )

        data = {
            "email": user.email,
            "password": password
        }

        now = timezone.now()

        with (
            patch(
                "accounts.staff.cipher",
                return_value=key
            ),
            patch(
                "accounts.staff.timezone.now",
                return_value=now
            ),
        ):

            # Password alone must be rejected
            self.client.post("/staff/", data)

            self.assertNotIn(
                "_auth_user_id",
                self.client.session
            )

            # Verify successful MFA
            data["code"] = pyotp.TOTP(secret).at(now)

            self.assertRedirects(
                self.client.post("/staff/", data),
                "/staff/"
            )

            self.assertContains(
                self.client.get("/staff/"),
                Role.PROCUREMENT
            )

            self.client.post("/logout/")

            # Reject reuse of the accepted code
            self.client.post("/staff/", data)

            self.assertNotIn(
                "_auth_user_id",
                self.client.session
            )