from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import Group
from django.test import TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from accounts.roles import Role

from audit.models import AuditEvent
from companies.models import Company
from notifications.models import EmailJob

from .models import Tender, TenderCategory, TenderSubmission


class TenderTests(TransactionTestCase):

    def setUp(self):

        self.user = User.objects.create(
            email="buyer@example.test"
        )

        self.user.groups.add(
            Group.objects.create(
                name=Role.COMPANY
            )
        )

        self.company = Company.objects.create(
            name="Test",
            ssm_number="T-1",
            registered_by=self.user,
            email=self.user.email,
            address="KL",
            phone="0123456789",
            status="approved"
        )

        self.member = self.company.representatives.create(
            user=self.user
        )

        self.officer = User.objects.create(
            email="officer@example.test"
        )

        self.category = TenderCategory.objects.create(
            name="IT"
        )

        now = timezone.now()

        self.tender = Tender.objects.create(
            reference="IT-01",
            title="Network",
            description="Test",
            status="published",
            category=self.category,
            created_by=self.officer,
            opens_at=now - timedelta(hours=1),
            closes_at=now + timedelta(hours=1)
        )

        self.client.force_login(self.user)

        self.start = reverse(
            "begin_bid",
            args=[
                self.company.pk,
                self.tender.pk
            ]
        )

    def test_access_and_deadline(self):

        # Prevent company access to procurement management
        self.assertEqual(
            self.client.get(
                reverse("manage_tenders")
            ).status_code,
            403
        )

        # Simulate an expired tender
        self.tender.closes_at = timezone.now()

        self.tender.save()

        self.client.post(self.start)

        self.assertFalse(
            TenderSubmission.objects.exists()
        )

        # Revoke representative access
        self.member.revoked_at = timezone.now()

        self.member.save()

        self.assertEqual(
            self.client.post(
                self.start
            ).status_code,
            403
        )

    def test_duplicate_submission(self):

        url = self.client.post(self.start).url

        # Reuse an unfinished draft
        self.assertEqual(
            self.client.post(self.start).url,
            url
        )

        self.assertEqual(
            TenderSubmission.objects.count(),
            1
        )

        self.client.post(
            url,
            {
                "action": "save",
                "proposal": "Test proposal",
                "amount": "500.00",
                "revision": self.client.get(
                    url
                ).context["revision"],
            }
        )

        data = {
            "action": "submit",
            "revision": self.client.get(
                url
            ).context["revision"]
        }

        # Block submission without cleared documents
        self.client.post(url, data)

        self.assertIsNone(
            TenderSubmission.objects.get().submitted_at
        )

        # Isolate duplicate submission behavior
        with patch(
            "tenders.services.documents_cleared",
            return_value=True
        ):

            self.client.post(url, data)
            self.client.post(url, data)

        self.assertContains(
            self.client.get(url),
            "Submission receipt"
        )

        self.assertEqual(
            AuditEvent.objects.filter(
                action="bid.submitted"
            ).count(),
            1
        )

        self.assertEqual(
            EmailJob.objects.count(),
            1
        )