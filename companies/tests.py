from pathlib import Path
from secrets import token_urlsafe
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TransactionTestCase

from accounts.models import User
from accounts.roles import Role
from audit.models import AuditEvent
from documents.models import DocumentVersion
from notifications.models import EmailJob

from .models import Company
from .views import _register

from django.test import TestCase
from django.urls import reverse

from accounts.models import StaffDevice

from .models import RegistrationReview


class RegistrationTests(TransactionTestCase):

    def test_second_upload_failure(self):

        Group.objects.create(name=Role.COMPANY)

        data = {
            "email": "demo@example.test",
            "password": token_urlsafe(24),
            "name": "Demo",
            "ssm_number": "DEMO-1",
            "address": "Test address",
            "phone": "0123456789",

            "certificate": SimpleUploadedFile(
                "ssm.pdf",
                b"%PDF-1.5\n%%EOF"
            ),

            "profile": SimpleUploadedFile(
                "profile.pdf",
                b"%PDF-1.5\n%%EOF"
            ),
        }

        with TemporaryDirectory() as folder:

            first = Path(folder) / "first"

            # Simulate failure during the second upload
            with patch(
                "documents.services.quarantine_path",
                side_effect=[
                    first,
                    OSError("Simulated failure")
                ]
            ):

                with self.assertRaises(OSError):

                    _register(data)

            # Verify that the first file was removed
            self.assertFalse(first.exists())

        # Verify that registration data was rolled back
        for model in (
            User,
            Company,
            DocumentVersion,
            AuditEvent,
            EmailJob
        ):

            self.assertFalse(
                model.objects.exists()
            )

class ReviewTests(TestCase):

    def setUp(self):

        # Create a fictional registration owner
        self.owner = User.objects.create(
            email="owner@example.test"
        )

        # Create a fictional procurement officer
        self.officer = User.objects.create(
            email="officer@example.test"
        )

        group = Group.objects.create(
            name=Role.PROCUREMENT
        )

        self.officer.groups.add(group)

        StaffDevice.objects.create(
            user=self.officer,
            encrypted_secret=b"fixture"
        )

        self.company = Company.objects.create(
            name="Test Company",
            registered_by=self.owner,
            ssm_number="TEST-01",
            email=self.owner.email,
            phone="0123456789",
            address="Test address",
        )

        self.url = reverse(
            "review",
            args=[self.company.pk]
        )

        # Simulate an authenticated staff session
        self.client.force_login(self.officer)

        session = self.client.session

        session["staff_roles"] = [
            Role.PROCUREMENT
        ]

        session.save()

    def test_company_denied(self):

        # Attempt review access as a company
        self.client.logout()

        self.owner.groups.add(
            Group.objects.create(
                name=Role.COMPANY
            )
        )

        self.client.force_login(self.owner)

        self.assertEqual(
            self.client.get(self.url).status_code,
            403
        )

    def test_review_rules(self):

        state = self.client.get(
            self.url
        ).context["snapshot"]

        data = {
            "decision": "approved",
            "snapshot": state
        }

        # Block approval without cleared documents
        self.client.post(self.url, data)

        self.assertFalse(
            RegistrationReview.objects.exists()
        )

        # Block rejection without justification
        data["decision"] = "rejected"

        self.client.post(self.url, data)

        self.assertFalse(
            RegistrationReview.objects.exists()
        )

        # Accept a justified rejection
        data["remarks"] = "Missing documents"

        self.assertRedirects(
            self.client.post(self.url, data),
            reverse("procurement")
        )

        # Prevent repeated decisions
        self.assertEqual(
            self.client.post(
                self.url,
                data
            ).status_code,
            404
        )

        self.assertEqual(
            RegistrationReview.objects.count(),
            1
        )

        # Verify notification creation
        self.assertTrue(
            EmailJob.objects.filter(
                recipient=self.owner
            ).exists()
        )