from django.urls import reverse

from accounts.roles import Role
from audit.models import AuditEvent

from evaluations.tests import BidFixture

from evaluations.services import (
    assign_evaluator,
    save_evaluation
)

from notifications.models import EmailJob

from .models import ApprovalDecision, ApprovalStage


class ApprovalTests(BidFixture):

    def setUp(self):

        super().setUp()

        ref = self.bid.reference

        # Prepare finalized evaluation
        assign_evaluator(
            self.buyer,
            ref,
            self.officer.pk
        )

        save_evaluation(
            self.officer,
            ref,
            revision=0,
            technical=85,
            financial=78,
            remarks="Scope covered. Costs explained.",
            finalize=True,
        )

        # Prepare three independent committee members
        self.members = [
            self.staff(
                f"member{i}@example.test",
                Role.COMMITTEE
            )
            for i in (1, 2, 3)
        ]

        self.choices = {
            f"level{i}": member.pk
            for i, member in enumerate(self.members, 1)
        }

        self.board = reverse("approval_queue")

        self.panel = reverse(
            "assign_panel",
            args=[ref]
        )

        self.review = reverse(
            "approval_review",
            args=[ref]
        )

    def vote(self, level, outcome="approve", remarks=""):

        return self.client.post(
            self.review,
            {
                "level": level,
                "outcome": outcome,
                "remarks": remarks,
                "confirm": "on",
            }
        )

    def test_panel(self):

        self.assertContains(
            self.client.get(self.board),
            "IT-01"
        )

        self.assertContains(
            self.client.get(self.panel),
            self.members[0].email
        )

        # Reject duplicate members
        self.client.post(
            self.panel,
            dict(
                self.choices,
                level2=self.members[0].pk
            )
        )

        self.assertFalse(
            ApprovalStage.objects.exists()
        )

        # Reject conflict of interest
        self.bid.company.representatives.create(
            user=self.members[2]
        )

        self.assertEqual(
            self.client.post(
                self.panel,
                self.choices
            ).status_code,
            403
        )

        # Verify transaction rollback
        self.assertFalse(
            ApprovalStage.objects.exists()
        )

    def test_sequence(self):

        self.client.post(
            self.panel,
            self.choices
        )

        self.assertEqual(
            ApprovalStage.objects.count(),
            3
        )

        # Prevent duplicate panel assignment
        self.assertEqual(
            self.client.post(
                self.panel,
                self.choices
            ).status_code,
            404
        )

        # Level 2 cannot act before Level 1
        self.login_as(self.members[1])

        self.assertNotContains(
            self.client.get(self.board),
            "IT-01"
        )

        self.assertEqual(
            self.vote(2).status_code,
            404
        )

        # Reject manipulated approval level
        self.login_as(self.members[0])

        self.vote(3)

        self.assertFalse(
            ApprovalDecision.objects.exists()
        )

        self.vote(1)

        # Reject repeat approval
        self.assertEqual(
            self.vote(1).status_code,
            404
        )

        self.assertEqual(
            ApprovalDecision.objects.count(),
            1
        )

    def test_rejection(self):

        self.client.post(
            self.panel,
            self.choices
        )

        self.login_as(self.members[0])

        self.vote(1)

        self.login_as(self.members[1])

        # Require rejection justification
        self.assertContains(
            self.vote(2, "reject"),
            "Provide a rejection reason"
        )

        self.vote(
            2,
            "reject",
            "Missing cost breakdown."
        )

        self.bid.refresh_from_db()

        self.assertEqual(
            self.bid.status,
            "rejected"
        )

        # Level 3 must remain inaccessible
        self.login_as(self.members[2])

        self.assertEqual(
            self.vote(3).status_code,
            404
        )

        self.assertEqual(
            ApprovalDecision.objects.count(),
            2
        )

        self.assertEqual(
            EmailJob.objects.latest("pk").recipient_id,
            self.bid.created_by_id
        )

    def test_award(self):

        self.client.post(
            self.panel,
            self.choices
        )

        for level, member in enumerate(self.members, 1):

            # Verify next notification recipient
            self.assertEqual(
                EmailJob.objects.latest("pk").recipient_id,
                member.pk
            )

            self.login_as(member)

            self.assertContains(
                self.client.get(self.board),
                "IT-01"
            )

            self.assertContains(
                self.client.get(self.review),
                f"Approval level {level} of 3"
            )

            self.vote(level)

            self.bid.refresh_from_db()

            self.assertEqual(
                self.bid.status,
                "awarded" if level == 3 else "approval"
            )

        self.assertEqual(
            ApprovalDecision.objects.count(),
            3
        )

        self.assertEqual(
            AuditEvent.objects.filter(
                action__startswith="approval."
            ).count(),
            3
        )

        self.assertEqual(
            EmailJob.objects.latest("pk").recipient_id,
            self.bid.created_by_id
        )

    def test_integrity(self):

        self.client.post(
            self.panel,
            self.choices
        )

        self.login_as(self.members[0])

        # Simulate document modification
        self.file.write_bytes(
            b"changed content"
        )

        self.vote(1)

        self.assertFalse(
            ApprovalDecision.objects.exists()
        )

    def test_existing_winner(self):

        self.client.post(
            self.panel,
            self.choices
        )

        for level, member in enumerate(self.members, 1):

            self.login_as(member)

            if level < 3:

                self.vote(level)

        # Simulate an existing winning submission
        winner = self.tender.submissions.create(
            company=self.bid.company,
            created_by=self.bid.created_by,
            amount="80000.00",
            proposal="Other bid",
            status="awarded",
            submitted_at=self.bid.submitted_at,
        )

        count = EmailJob.objects.count()

        self.vote(3)

        # Preserve the existing winner
        self.assertEqual(
            self.tender.submissions.get(
                status="awarded"
            ),
            winner
        )

        self.assertEqual(
            ApprovalDecision.objects.count(),
            2
        )

        # Ensure failed award creates no notification
        self.assertEqual(
            EmailJob.objects.count(),
            count
        )

        self.assertFalse(
            AuditEvent.objects.filter(
                action="approval.3.approve"
            ).exists()
        )

    def test_role_boundaries(self):

        self.assertContains(
            self.client.get(reverse("staff")),
            "Assign approval panels"
        )

        # Procurement cannot decide
        self.assertEqual(
            self.client.get(self.review).status_code,
            403
        )

        # Evaluator cannot access approval dashboard
        self.login_as(self.officer)

        self.assertEqual(
            self.client.get(self.board).status_code,
            403
        )

        self.login_as(self.members[0])

        self.assertContains(
            self.client.get(reverse("staff")),
            "My approvals"
        )

        # Committee members cannot assign panels
        self.assertEqual(
            self.client.post(
                self.panel,
                self.choices
            ).status_code,
            403
        )