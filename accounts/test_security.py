from datetime import timedelta
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import SESSION_KEY
from django.contrib.auth.models import Group

from django.contrib.auth.password_validation import (
    validate_password
)

from django.contrib.sessions.models import Session
from django.core.cache import cache
from django.core.exceptions import ValidationError

from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from .models import StaffDevice, User
from .roles import Role
from .staff import staff_roles


class SessionTests(TestCase):

    def setUp(self):

        # Create company representative
        self.company = User.objects.create(
            email="company@example.test"
        )

        self.company.groups.add(
            Group.objects.create(
                name=Role.COMPANY
            )
        )

        # Create internal administrator
        self.staff = User.objects.create(
            email="staff@example.test"
        )

        self.staff.groups.add(
            Group.objects.create(
                name=Role.ADMIN
            )
        )

        StaffDevice.objects.create(
            user=self.staff,
            encrypted_secret=b"fixture"
        )

        self.account = reverse("account")

        self.admin_url = reverse(
            "administration"
        )

    def sign_in_staff(self):

        self.client.force_login(self.staff)

        session = self.client.session

        session["staff_roles"] = [Role.ADMIN]

        session.save()

    def test_company_absolute_expiry(self):

        self.client.force_login(self.company)

        start = self.client.session["signed_in_at"]

        end = (
            start
            + settings.TRMS_COMPANY_SESSION_SECONDS
        )

        # Verify access immediately before expiration
        with patch(
            "accounts.views.time",
            return_value=end - 1
        ):

            self.assertEqual(
                self.client.get(self.account).status_code,
                200
            )

            # User activity must preserve the login timestamp
            self.assertEqual(
                self.client.session["signed_in_at"],
                start
            )

        # Verify expiration at the absolute limit
        with patch(
            "accounts.views.time",
            return_value=end
        ):

            self.assertEqual(
                self.client.get(self.account).status_code,
                302
            )

            self.assertNotIn(
                SESSION_KEY,
                self.client.session
            )

    def test_staff_absolute_expiry(self):

        self.sign_in_staff()

        end = (
            self.client.session["signed_in_at"]
            + settings.TRMS_STAFF_SESSION_SECONDS
        )

        with patch(
            "accounts.views.time",
            return_value=end - 1
        ):

            self.assertEqual(
                self.client.get(
                    self.admin_url
                ).status_code,
                200
            )

        with patch(
            "accounts.views.time",
            return_value=end
        ):

            self.assertEqual(
                self.client.get(
                    self.admin_url
                ).status_code,
                403
            )

            self.assertNotIn(
                SESSION_KEY,
                self.client.session
            )

    def test_idle_expiry(self):

        self.client.force_login(self.company)

        # Simulate expired database session
        Session.objects.filter(
            session_key=self.client.session.session_key
        ).update(
            expire_date=(
                timezone.now()
                - timedelta(seconds=1)
            )
        )

        self.assertEqual(
            self.client.get(self.account).status_code,
            302
        )

        self.assertNotIn(
            SESSION_KEY,
            self.client.session
        )

    def test_missing_session_fields(self):

        # Reject incomplete session metadata
        for key in (
            "signed_in_at",
            "access_version"
        ):

            with self.subTest(key=key):

                self.client.force_login(self.company)

                session = self.client.session

                del session[key]

                session.save()

                self.assertEqual(
                    self.client.get(
                        self.account
                    ).status_code,
                    302
                )

                self.assertNotIn(
                    SESSION_KEY,
                    self.client.session
                )

    def test_disabled_account(self):

        self.sign_in_staff()

        # Simulate administrator deactivation
        self.staff.is_active = False

        self.staff.save(
            update_fields=["is_active"]
        )

        self.assertEqual(
            self.client.get(
                self.admin_url
            ).status_code,
            403
        )

        self.assertNotIn(
            SESSION_KEY,
            self.client.session
        )

    def test_device_revoked(self):

        self.sign_in_staff()

        # Remove MFA device from isolated test account
        StaffDevice.objects.filter(
            user=self.staff
        ).delete()

        self.assertEqual(
            self.client.get(
                self.admin_url
            ).status_code,
            403
        )

        self.assertNotIn(
            SESSION_KEY,
            self.client.session
        )

    def test_logout_csrf(self):

        # Enable real CSRF enforcement
        client = Client(
            enforce_csrf_checks=True
        )

        client.force_login(self.company)

        client.get(self.account)

        url = reverse("logout")

        # Prevent logout through GET
        self.assertEqual(
            client.get(url).status_code,
            405
        )

        # Reject logout without a CSRF token
        self.assertEqual(
            client.post(url).status_code,
            403
        )

        token = client.cookies[
            settings.CSRF_COOKIE_NAME
        ].value

        # Permit authenticated CSRF-protected logout
        self.assertEqual(
            client.post(
                url,
                HTTP_X_CSRFTOKEN=token
            ).status_code,
            302
        )

        self.assertNotIn(
            SESSION_KEY,
            client.session
        )

    def test_company_rate_limit(self):

        key = "signin:127.0.0.1"

        cache.set(
            key,
            10,
            timeout=60
        )

        self.addCleanup(
            cache.delete,
            key
        )

        self.assertEqual(
            self.client.post(
                reverse("login")
            ).status_code,
            429
        )

    def test_minimum_length(self):

        # Reject an eleven-character test password
        with self.assertRaises(
            ValidationError
        ) as error:

            validate_password(
                "Z3!v9r5pBqX"
            )

        self.assertIn(
            "password_too_short",
            [
                e.code
                for e in error.exception.error_list
            ]
        )

    def test_mixed_staff_roles(self):

        self.sign_in_staff()

        # Simulate conflicting staff roles
        self.staff.groups.add(
            Group.objects.create(
                name=Role.EVALUATOR
            )
        )

        self.assertEqual(
            staff_roles(self.staff),
            []
        )

        self.assertEqual(
            self.client.get(
                self.admin_url
            ).status_code,
            403
        )

        self.assertNotIn(
            SESSION_KEY,
            self.client.session
        )

    def test_company_counter_expiry(self):

        # Simulate cache expiration during rate limiting
        with (
            patch(
                "accounts.staff.cache.add",
                return_value=False
            ),
            patch(
                "accounts.staff.cache.incr",
                side_effect=ValueError
            )
        ):

            self.assertEqual(
                self.client.post(
                    reverse("login")
                ).status_code,
                429
            )