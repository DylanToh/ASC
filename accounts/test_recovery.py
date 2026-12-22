from datetime import timedelta
from secrets import token_urlsafe
from unittest.mock import patch
from urllib.parse import urlsplit

from django.contrib.auth import SESSION_KEY
from django.contrib.auth.models import Group
from django.core import mail
from django.core.cache import cache
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from audit.models import AuditEvent

from notifications.management.commands.send_notifications import (
    deliver_one
)

from notifications.models import EmailJob

from .models import StaffDevice, User
from .roles import Role


class RecoveryTests(TestCase):

    def setUp(self):

        cache.clear()

        self.addCleanup(cache.clear)

        self.user = User.objects.create_user(
            "demo@example.test",
            token_urlsafe(24)
        )

        self.user.groups.add(
            Group.objects.create(
                name=Role.COMPANY
            )
        )

        self.url = reverse("reset_request")

        self.new = token_urlsafe(24)

    def ask(self):

        return self.client.post(
            self.url,
            {"email": self.user.email}
        )

    def link(self):

        self.ask()

        self.assertEqual(
            deliver_one().status,
            "sent"
        )

        url = urlsplit(
            mail.outbox[0].body.splitlines()[2]
        )

        self.assertEqual(
            url.netloc,
            "127.0.0.1:8000"
        )

        self.assertContains(
            self.client.get(url.path),
            'id="id_token"'
        )

        return url.path, {
            "token": url.fragment,
            "new_password1": self.new,
            "new_password2": self.new,
        }

    def test_generic_and_limited(self):

        unknown = self.client.post(
            self.url,
            {"email": "missing@example.test"}
        )

        self.assertFalse(
            EmailJob.objects.exists()
        )

        # Existing and unknown accounts receive
        # the same visible response
        self.assertEqual(
            unknown.content,
            self.ask().content
        )

        # Prevent repeated email requests
        self.ask()

        self.assertEqual(
            EmailJob.objects.count(),
            1
        )

    def test_reset_once(self):

        old = Client()

        old.force_login(self.user)

        path, data = self.link()

        self.assertRedirects(
            self.client.post(path, data),
            reverse("reset_done")
        )

        self.user.refresh_from_db()

        self.assertTrue(
            self.user.check_password(self.new)
        )

        self.assertEqual(
            self.user.access_version,
            1
        )

        # No automatic authentication
        self.assertNotIn(
            SESSION_KEY,
            self.client.session
        )

        # Previous session must be revoked
        self.assertEqual(
            old.get(
                reverse("account")
            ).status_code,
            302
        )

        # Reject token reuse
        self.assertContains(
            self.client.post(path, data),
            "Link unavailable"
        )

        self.assertEqual(
            AuditEvent.objects.filter(
                action="password.reset.completed"
            ).count(),
            1
        )

        # Verify completion notification
        self.assertEqual(
            deliver_one().status,
            "sent"
        )

        self.assertEqual(
            mail.outbox[1].subject,
            "TRMS account update"
        )

    def test_expired(self):

        path, data = self.link()

        EmailJob.objects.update(
            reset_expires_at=(
                timezone.now()
                - timedelta(seconds=1)
            )
        )

        self.assertContains(
            self.client.post(path, data),
            "Link unavailable"
        )

    def test_disabled(self):

        self.user.is_active = False

        self.user.save(
            update_fields=["is_active"]
        )

        self.ask()

        self.assertFalse(
            EmailJob.objects.exists()
        )

    def test_stale_queue(self):

        self.ask()

        User.objects.filter(
            pk=self.user.pk
        ).update(
            access_version=1
        )

        self.assertEqual(
            deliver_one().status,
            "skipped"
        )

        self.assertEqual(
            len(mail.outbox),
            0
        )

    def test_validation(self):

        path, data = self.link()

        # Reject invalid token
        self.assertContains(
            self.client.post(
                path,
                dict(data, token="invalid")
            ),
            "Link unavailable"
        )

        # Reject weak password
        weak = dict(
            data,
            new_password1="short",
            new_password2="short"
        )

        result = self.client.post(
            path,
            weak
        )

        self.assertTrue(
            result.context["form"].errors
        )

        # Allow correction using the valid token
        self.assertContains(
            result,
            data["token"]
        )

        self.assertEqual(
            self.client.post(
                path,
                data
            ).status_code,
            302
        )

    def test_staff_mfa(self):

        self.user.groups.set([
            Group.objects.create(
                name=Role.EVALUATOR
            )
        ])

        StaffDevice.objects.create(
            user=self.user,
            encrypted_secret=b"fixture"
        )

        path, data = self.link()

        self.assertEqual(
            self.client.post(path, data).status_code,
            302
        )

        # Ensure MFA enrollment still exists
        self.assertTrue(
            StaffDevice.objects.filter(
                user=self.user
            ).exists()
        )

        # Password alone must remain insufficient
        self.client.post(
            reverse("staff"),
            {
                "email": self.user.email,
                "password": self.new
            }
        )

        self.assertNotIn(
            SESSION_KEY,
            self.client.session
        )

    def test_rollback(self):

        path, data = self.link()

        # Simulate audit service failure
        with patch(
            "accounts.recovery.record",
            side_effect=RuntimeError("audit down")
        ):

            with self.assertRaises(RuntimeError):

                self.client.post(
                    path,
                    data
                )

        self.user.refresh_from_db()

        # Password change must roll back
        self.assertFalse(
            self.user.check_password(
                self.new
            )
        )

        self.assertEqual(
            self.user.access_version,
            0
        )