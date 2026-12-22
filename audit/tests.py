from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import Group
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import StaffDevice, User
from accounts.roles import Role

from notifications.management.commands.send_notifications import (
    deliver_one
)

from notifications.models import EmailJob
from tenders.models import TenderCategory

from .models import AuditEvent
from .services import record


class AuditTests(TestCase):

    def setUp(self):

        self.url = reverse("audit_dashboard")

        # Prepare administrator account
        self.admin = User.objects.create(
            email="admin@example.test"
        )

        self.admin.groups.add(
            Group.objects.create(
                name=Role.ADMIN
            )
        )

        StaffDevice.objects.create(
            user=self.admin,
            encrypted_secret=b"fixture"
        )

        self.client.force_login(self.admin)

        session = self.client.session

        session["staff_roles"] = [Role.ADMIN]

        session.save()

        # Prepare notification recipient
        self.rep = User.objects.create(
            email="private@example.test"
        )

        self.event = record(
            self.admin,
            "approval.3.approve",
            self.rep,
            self.rep.pk
        )

    def test_dashboard(self):

        self.assertContains(
            self.client.get(
                reverse("administration")
            ),
            self.url
        )

        record(
            None,
            "unrelated.event",
            self.rep
        )

        response = self.client.get(
            self.url,
            {
                "delivery": "pending",
                "actor": self.admin.pk,
                "action": "approval.",
                "day": timezone.localdate().isoformat(),
            }
        )

        # Verify filtering
        self.assertContains(
            response,
            "approval.3.approve"
        )

        self.assertNotContains(
            response,
            self.rep.email
        )

        self.assertNotContains(
            response,
            "unrelated.event"
        )

        self.assertEqual(
            response.context["counts"]["pending"],
            1
        )

        self.assertIn(
            "no-store",
            response["Cache-Control"]
        )

        # Reject invalid filters
        self.assertEqual(
            self.client.get(
                self.url,
                {"delivery": "bad"}
            ).status_code,
            400
        )

    def test_access(self):

        # Reject modification requests
        self.assertEqual(
            self.client.post(self.url).status_code,
            405
        )

        # Revoke administrator role
        self.admin.groups.clear()

        self.assertEqual(
            self.client.get(self.url).status_code,
            403
        )

        # Reject anonymous access
        self.client.logout()

        self.assertEqual(
            self.client.get(self.url).status_code,
            403
        )

    @override_settings(
        AUDIT_DB_ALIAS="missing_reader"
    )
    def test_no_fallback(self):

        # Never downgrade to an unrestricted connection
        self.assertEqual(
            self.client.get(self.url).status_code,
            503
        )

    def test_pagination(self):

        for i in range(21):

            record(
                None,
                f"sample.{i}",
                self.rep
            )

        first = self.client.get(
            self.url,
            {"action": "sample."}
        )

        self.assertContains(
            first,
            "sample.20"
        )

        self.assertContains(
            first,
            "action=sample.&amp;page=2"
        )

        last = self.client.get(
            self.url,
            {
                "action": "sample.",
                "page": 2
            }
        )

        self.assertContains(
            last,
            "sample.0"
        )

        self.assertNotContains(
            last,
            "approval.3.approve"
        )

    def test_rollback(self):

        # Simulate audit logging failure
        with patch(
            "audit.services.AuditEvent.objects.create",
            side_effect=RuntimeError(
                "audit unavailable"
            )
        ):

            with self.assertRaisesMessage(
                RuntimeError,
                "audit unavailable"
            ):

                self.client.post(
                    reverse("administration"),
                    {
                        "op": "create",
                        "name": "Rollback test"
                    }
                )

        # Business operation must also roll back
        self.assertFalse(
            TenderCategory.objects.filter(
                name="Rollback test"
            ).exists()
        )

    def test_retry(self):

        # Simulate SMTP failure
        with patch(
            "django.core.mail.EmailMessage.send",
            side_effect=OSError
        ):

            job = deliver_one()

        self.assertEqual(
            job.status,
            "pending"
        )

        self.assertEqual(
            job.attempts,
            1
        )

        # Prevent immediate duplicate retry
        self.assertIsNone(
            deliver_one()
        )

        # Simulate the scheduled retry time
        job.next_attempt = (
            timezone.now()
            - timedelta(seconds=1)
        )

        job.save(
            update_fields=["next_attempt"]
        )

        # Verify successful recovery
        self.assertEqual(
            deliver_one().status,
            "sent"
        )

        self.assertEqual(
            len(mail.outbox),
            1
        )

        self.assertEqual(
            EmailJob.objects.count(),
            1
        )

        self.assertEqual(
            AuditEvent.objects.count(),
            1
        )

        self.assertContains(
            self.client.get(
                self.url,
                {"delivery": "sent"}
            ),
            "approval.3.approve"
        )


    def test_t08_retry_limit(self):

        job = EmailJob.objects.get()

        # Simulate a persistent SMTP outage
        with patch(
            "django.core.mail.EmailMessage.send",
            side_effect=OSError("SMTP offline")
        ) as send:

            for attempt in range(1, 6):

                now = timezone.now()

                # Simulate arrival of the next retry time
                job.next_attempt = now

                job.save(
                    update_fields=["next_attempt"]
                )

                with patch(
                    "notifications.management.commands."
                    "send_notifications.timezone.now",
                    return_value=now
                ):

                    result = deliver_one()

                    # Preserve the original notification job
                    self.assertEqual(
                        result.pk,
                        job.pk
                    )

                    self.assertEqual(
                        result.attempts,
                        attempt
                    )

                    self.assertEqual(
                        result.last_error,
                        "OSError"
                    )

                    if attempt < 5:

                        # Verify exponential retry intervals
                        self.assertEqual(
                            result.status,
                            "pending"
                        )

                        delay = timedelta(
                            minutes=2 ** (attempt - 1)
                        )

                        self.assertEqual(
                            result.next_attempt,
                            now + delay
                        )

                    else:

                        # Stop after maximum attempts
                        self.assertEqual(
                            result.status,
                            "failed"
                        )

                        self.assertIsNone(
                            result.sent_at
                        )

                    # Prevent immediate repeated attempts
                    self.assertIsNone(
                        deliver_one()
                    )

            self.assertEqual(
                send.call_count,
                5
            )

        # Verify database consistency
        self.assertEqual(
            EmailJob.objects.count(),
            1
        )

        self.assertEqual(
            AuditEvent.objects.count(),
            1
        )

        self.assertEqual(
            len(mail.outbox),
            0
        )