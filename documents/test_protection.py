import hashlib

from io import BytesIO
from unittest.mock import patch
from zipfile import ZipFile

from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile

from django.test import (
    RequestFactory,
    SimpleTestCase,
    override_settings
)

from django.urls import reverse
from django.utils import timezone
from django.views.debug import SafeExceptionReporterFilter

from accounts.models import User
from accounts.roles import Role

from audit.models import AuditEvent

from evaluations.tests import BidFixture

from tenders.views import bid_page

from .access import verified_bytes
from .validators import validate_upload
from .inspection import inspect_version


class UploadTests(SimpleTestCase):

    def package(self, extra=None):

        # Generate an isolated Office package fixture
        buffer = BytesIO()

        with ZipFile(buffer, "w") as archive:

            for name in (
                "[Content_Types].xml",
                "_rels/.rels",
                "word/document.xml"
            ):

                archive.writestr(
                    name,
                    b"<sample/>"
                )

            if extra:

                archive.writestr(
                    extra,
                    b"test"
                )

        return buffer.getvalue()

    def test_office(self):

        # Accept a structurally valid package fixture
        data = self.package()

        upload = ContentFile(
            data,
            name="Offer.docx"
        )

        self.assertEqual(
            validate_upload(upload)["size_bytes"],
            len(data)
        )

        self.assertEqual(
            upload.tell(),
            0
        )

        # Reject unsafe internal archive entries
        for name in (
            "../extra.xml",
            "/extra.xml",
            "WORD/document.xml",
            "word/vbaProject.bin"
        ):

            with self.subTest(name=name):

                with self.assertRaises(ValidationError):

                    validate_upload(
                        ContentFile(
                            self.package(name),
                            name="Offer.docx"
                        )
                    )

    def test_invalid_uploads(self):

        # Simulate damaged archive content
        damaged = self.package().replace(
            b"<sample/>",
            b"<broken/>",
            1
        )

        # Preserve a backslash inside the test archive
        bad_path = self.package(
            "word/extra.xml"
        ).replace(
            b"word/extra",
            b"word\\extra"
        )

        for name, data in (
            ("Path.docx", bad_path),
            ("Offer.docx", damaged),
            ("Offer.xlsx", self.package()),
            ("Offer.pdf", b"plain text"),
            ("Offer.exe.pdf", b"%PDF-1.7\n%%EOF"),
        ):

            with self.subTest(name=name):

                with self.assertRaises(ValidationError):

                    validate_upload(
                        ContentFile(
                            data,
                            name=name
                        )
                    )

    @override_settings(DEBUG=False)
    def test_bid_error_report(self):

        # Simulate confidential tender information
        request = RequestFactory().post(
            "/",
            {
                "proposal": "PRIVATE",
                "amount": "85000"
            }
        )

        # Simulate an unexpected application error
        with patch(
            "tenders.views.process",
            side_effect=RuntimeError
        ):

            with self.assertRaises(RuntimeError):

                bid_page(
                    request,
                    1,
                    "test"
                )

        reporter = SafeExceptionReporterFilter()

        filtered = reporter.get_post_parameters(
            request
        )

        # Verify confidential fields are masked
        for field in ("proposal", "amount"):

            self.assertEqual(
                filtered[field],
                reporter.cleansed_substitute
            )


class DocumentTests(BidFixture):

    def setUp(self):

        super().setUp()

        self.doc = self.bid.documents.get(
            kind="supporting"
        )

        self.version = self.doc.versions.get()

        self.url = reverse(
            "download_document",
            args=[self.doc.pk]
        )

        self.rep = self.bid.created_by

        self.group = Group.objects.get_or_create(
            name=Role.COMPANY
        )[0]

        self.rep.groups.add(self.group)

        self.member = (
            self.bid.company.representatives.create(
                user=self.rep
            )
        )

    def test_download_permissions(self):

        # Create an unrelated company representative
        other = User.objects.create(
            email="other@example.test"
        )

        other.groups.add(self.group)

        self.client.force_login(other)

        # Reject unrelated representatives
        self.assertEqual(
            self.client.get(self.url).status_code,
            404
        )

        # Reject another representative who did not
        # create the original tender submission
        self.bid.company.representatives.create(
            user=other
        )

        self.assertEqual(
            self.client.get(self.url).status_code,
            404
        )

        # Allow the original submission author
        self.client.force_login(self.rep)

        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            200
        )

        self.assertIn(
            "attachment",
            response["Content-Disposition"]
        )

        self.assertIn(
            "no-store",
            response["Cache-Control"]
        )

        self.assertEqual(
            b"".join(response.streaming_content),
            self.file.read_bytes()
        )

        # Revoke representative access
        self.member.revoked_at = timezone.now()

        self.member.save()

        self.assertEqual(
            self.client.get(self.url).status_code,
            404
        )

        # Verify successful download audit logging
        self.assertEqual(
            AuditEvent.objects.filter(
                action="download.authorized"
            ).count(),
            1
        )

    def test_uncleared_versions(self):

        self.client.force_login(self.rep)

        # Prevent access to uncleared documents
        for status in (
            "pending",
            "error",
            "rejected"
        ):

            with self.subTest(status=status):

                self.version.status = status

                self.version.inspected_at = (
                    None
                    if status == "pending"
                    else timezone.now()
                )

                self.version.save()

                self.assertEqual(
                    self.client.get(self.url).status_code,
                    404
                )

    def test_scanner_refusal(self):

        # Use isolated temporary quarantine storage
        quarantine = (
            self.file.parent.parent / "quarantine"
        )

        quarantine.mkdir()

        source = quarantine / self.file.name

        self.file.rename(source)

        self.version.status = "pending"

        self.version.inspected_at = None

        self.version.save()

        with self.settings(
            QUARANTINE_DIR=quarantine
        ):

            # Simulate scanner failure
            with patch(
                "documents.inspection.scan_bytes",
                return_value="error"
            ):

                self.assertEqual(
                    inspect_version(self.version.pk),
                    "error"
                )

            # Simulate rejection during retry
            with patch(
                "documents.inspection.scan_bytes",
                return_value="rejected"
            ):

                self.assertEqual(
                    inspect_version(
                        self.version.pk,
                        retry=True
                    ),
                    "rejected"
                )

        # Ensure rejected content remains quarantined
        self.assertFalse(self.file.exists())

        self.assertTrue(source.exists())

        self.assertIsNone(
            verified_bytes(self.doc)
        )

    def test_restore_verified_version(self):

        # Assign an evaluator
        self.client.post(
            self.assign,
            self.choice
        )

        self.login_as(self.officer)

        # Preserve the original test document
        backup = self.file.read_bytes()

        expected = self.version.sha256

        self.assertEqual(
            hashlib.sha256(backup).hexdigest(),
            expected
        )

        # Simulate a missing test document
        self.file.unlink()

        self.assertEqual(
            self.client.get(self.download).status_code,
            404
        )

        # Simulate modified content of identical size
        self.file.write_bytes(
            b"X" * len(backup)
        )

        self.assertIsNone(
            verified_bytes(self.doc)
        )

        self.assertEqual(
            self.client.get(self.download).status_code,
            404
        )

        # Restore the original document
        self.file.write_bytes(backup)

        version, data = verified_bytes(
            self.doc
        )

        # Verify original version and SHA-256
        self.assertEqual(
            version.pk,
            self.version.pk
        )

        self.assertEqual(
            hashlib.sha256(data).hexdigest(),
            expected
        )

        # Restore authorized download access
        response = self.client.get(
            self.download
        )

        self.assertEqual(
            response.status_code,
            200
        )

        self.assertEqual(
            b"".join(response.streaming_content),
            backup
        )

    def test_t03_scanner_recovery(self):

        self.client.force_login(self.rep)

        # Preserve original test document
        original = self.file.read_bytes()

        # Prepare temporary quarantine storage
        quarantine = (
            self.file.parent.parent / "quarantine"
        )

        quarantine.mkdir()

        source = quarantine / self.file.name

        self.file.rename(source)

        # Reset document inspection state
        self.version.status = "pending"
        self.version.inspected_at = None

        self.version.save()

        # Simulate scanner failure followed by recovery
        with self.settings(
            QUARANTINE_DIR=quarantine
        ), patch(
            "documents.inspection.scan_bytes",
            side_effect=["error", "clean"]
        ) as scan:

            pk = self.version.pk

            # First inspection fails
            self.assertEqual(
                inspect_version(pk),
                "error"
            )

            # Prevent document download
            self.assertEqual(
                self.client.get(self.url).status_code,
                404
            )

            self.assertTrue(source.exists())

            self.assertFalse(self.file.exists())

            # Retry after scanner recovery
            with self.captureOnCommitCallbacks(
                execute=True
            ):

                self.assertEqual(
                    inspect_version(
                        pk,
                        retry=True
                    ),
                    "clean"
                )

            # Prevent unnecessary repeated inspection
            self.assertEqual(
                inspect_version(
                    pk,
                    retry=True
                ),
                "clean"
            )

            self.assertEqual(
                scan.call_count,
                2
            )

        # Verify quarantine cleanup
        self.assertFalse(source.exists())

        # Verify recovered document integrity
        self.assertEqual(
            self.file.read_bytes(),
            original
        )

        # Restore authorized document access
        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            200
        )

        self.assertEqual(
            b"".join(response.streaming_content),
            original
        )

        # Verify inspection and download audit history
        actions = AuditEvent.objects.filter(
            resource="documents.documentversion",
            resource_id=pk
        ).order_by(
            "pk"
        ).values_list(
            "action",
            flat=True
        )

        self.assertEqual(
            list(actions),
            [
                "scan.error",
                "scan.clean",
                "download.authorized"
            ]
        )