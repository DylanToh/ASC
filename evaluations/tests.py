import hashlib
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import StaffDevice, User
from accounts.roles import Role
from audit.models import AuditEvent
from companies.models import Company
from documents.models import DocumentVersion
from notifications.models import EmailJob
from tenders.models import Tender, TenderCategory
from tenders.models import TenderSubmission as Bid

from .models import Evaluation


class BidFixture(TestCase):

    def staff(self, email, role):

        user = User.objects.create(email=email)

        user.groups.add(
            Group.objects.get_or_create(name=role)[0]
        )

        StaffDevice.objects.create(
            user=user,
            encrypted_secret=b"fixture"
        )

        return user

    def login_as(self, user):

        self.client.force_login(user)

        session = self.client.session

        session["staff_roles"] = [
            user.groups.get().name
        ]

        session.save()

    def setUp(self):

        # Isolated document storage
        root = Path(
            self.enterContext(TemporaryDirectory())
        )

        private = root / "private"

        private.mkdir()

        self.enterContext(
            self.settings(
                TRMS_STORAGE_ROOT=root,
                PRIVATE_DIR=private
            )
        )

        # Test accounts
        self.buyer = self.staff(
            "buyer@example.test",
            Role.PROCUREMENT
        )

        self.officer = self.staff(
            "officer@example.test",
            Role.EVALUATOR
        )

        rep = User.objects.create(
            email="rep@example.test"
        )

        company = Company.objects.create(
            name="Nexus",
            registered_by=rep,
            ssm_number="N1",
            status="approved"
        )

        now = timezone.now()

        self.tender = Tender.objects.create(
            reference="IT-01",
            title="Network",
            description="Upgrade",
            category=TenderCategory.objects.create(
                name="IT"
            ),
            created_by=self.buyer,
            status="published",
            opens_at=now - timedelta(hours=2),
            closes_at=now - timedelta(minutes=1),
        )

        self.bid = Bid.objects.create(
            tender=self.tender,
            company=company,
            created_by=rep,
            proposal="Network proposal",
            amount="85000.00",
            status="submitted",
            submitted_at=now - timedelta(hours=1),
        )

        # Prepare verified document fixtures
        raw = b"fixture content"

        for kind in (
            "ssm",
            "profile",
            "proposal",
            "supporting"
        ):

            owner = (
                company
                if kind in ("ssm", "profile")
                else self.bid
            )

            doc = owner.documents.create(kind=kind)

            v = DocumentVersion.objects.create(
                document=doc,
                version=1,
                uploaded_by=rep,
                original_name=kind + ".pdf",
                size_bytes=len(raw),
                sha256=hashlib.sha256(raw).hexdigest(),
                status="clean",
                inspected_at=now,
            )

            self.file = private / v.storage_key.hex

            self.file.write_bytes(raw)

        ref = self.bid.reference

        self.queue = reverse("evaluation_queue")

        self.assign = reverse(
            "assign_evaluator",
            args=[ref]
        )

        self.page = reverse(
            "assess",
            args=[ref]
        )

        self.download = reverse(
            "evaluator_download",
            args=[ref, doc.pk]
        )

        self.choice = {
            "officer": self.officer.pk
        }


        self.data = {
            "action": "save",
            "revision": 0,
            "technical": 85,
            "financial": 78,
        }        
        self.login_as(self.buyer)


class EvaluationTests(BidFixture):

    def test_deadline_and_conflict(self):

        # Reject assignments before closing time
        self.tender.closes_at = (
            timezone.now() + timedelta(hours=1)
        )

        self.tender.save()

        self.assertNotContains(
            self.client.get(self.queue),
            "IT-01"
        )

        self.client.post(self.assign, self.choice)

        self.assertFalse(Evaluation.objects.exists())

        # Reject conflicting evaluator
        self.tender.closes_at = timezone.now()

        self.tender.save()

        self.bid.company.representatives.create(
            user=self.officer
        )

        self.assertEqual(
            self.client.post(
                self.assign,
                self.choice
            ).status_code,
            403
        )

        self.assertFalse(Evaluation.objects.exists())

    def test_access_and_integrity(self):

        self.client.post(self.assign, self.choice)

        # Another evaluator must be denied
        self.login_as(
            self.staff(
                "other@example.test",
                Role.EVALUATOR
            )
        )

        self.assertNotContains(
            self.client.get(self.queue),
            "IT-01"
        )

        self.assertEqual(
            self.client.get(self.page).status_code,
            403
        )

        self.assertEqual(
            self.client.get(self.download).status_code,
            404
        )

        # Correct evaluator can download
        self.login_as(self.officer)

        self.assertEqual(
            self.client.get(self.download).status_code,
            200
        )

        # Simulate changed document content
        self.file.write_bytes(b"changed content")

        self.assertEqual(
            self.client.get(self.download).status_code,
            404
        )

        self.client.post(self.page, self.data)

        self.assertEqual(
            Evaluation.objects.get().revision,
            0
        )

    def test_finalize_once(self):

        self.assertContains(
            self.client.get(self.queue),
            self.officer.email
        )

        # Attempt duplicate assignment
        self.client.post(self.assign, self.choice)
        self.client.post(self.assign, self.choice)

        self.login_as(self.officer)

        self.assertContains(
            self.client.get(self.page),
            "Network proposal"
        )

        # Reject invalid scores and incomplete finalization
        self.client.post(
            self.page,
            dict(self.data, technical=101)
        )

        self.client.post(
            self.page,
            dict(self.data, action="finalize")
        )

        self.assertEqual(
            Evaluation.objects.get().revision,
            0
        )

        # Save draft
        self.client.post(self.page, self.data)

        # Reject stale revision
        self.client.post(
            self.page,
            dict(self.data, technical=1)
        )

        self.assertEqual(
            Evaluation.objects.get().technical,
            85
        )

        final = dict(
            self.data,
            action="finalize",
            revision=1,
            confirm="on",
            remarks="Technical scope met. Financial breakdown limited."
        )

        self.client.post(self.page, final)

        self.bid.refresh_from_db()

        self.assertEqual(
            self.bid.status,
            Bid.Status.APPROVAL
        )

        # Prevent repeat finalization
        self.assertEqual(
            self.client.post(
                self.page,
                final
            ).status_code,
            403
        )

        self.assertEqual(
            self.client.get(self.download).status_code,
            404
        )

        self.assertEqual(
            AuditEvent.objects.filter(
                action="evaluation.finalized"
            ).count(),
            1
        )

        self.assertEqual(
            EmailJob.objects.count(),
            2
        )

    def test_links_and_recipients(self):

        self.assertContains(
            self.client.get(reverse("staff")),
            "Assign evaluators"
        )

        self.client.post(self.assign, self.choice)

        self.assertEqual(
            EmailJob.objects.get().recipient_id,
            self.officer.pk
        )

        self.login_as(self.officer)

        self.assertContains(
            self.client.get(reverse("staff")),
            "My evaluations"
        )

        self.assertContains(
            self.client.get(self.queue),
            "Review submission"
        )

        self.assertContains(
            self.client.get(self.page),
            "supporting.pdf"
        )

        # Company registration files remain separate
        self.assertNotContains(
            self.client.get(self.page),
            "ssm.pdf"
        )

        final = dict(
            self.data,
            action="finalize",
            confirm="on",
            remarks="Scope covered. Cost justified."
        )

        self.client.post(self.page, final)

        self.assertEqual(
            EmailJob.objects.order_by(
                "pk"
            ).last().recipient_id,
            self.buyer.pk
        )

        self.assertContains(
            self.client.get(self.queue),
            "Awaiting approval"
        )