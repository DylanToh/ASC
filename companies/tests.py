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