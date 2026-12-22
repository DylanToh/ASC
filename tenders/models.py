import uuid
from typing import ClassVar

from django.conf import settings
from django.db import models
from django.db.models.functions import Trim, Upper
from django.utils import timezone


class TenderCategory(models.Model):

    name = models.CharField(max_length=100)
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints: ClassVar[list] = [
            models.UniqueConstraint(
                Upper(Trim("name")),
                name="unique_tender_category"
            ),
        ]

    def __str__(self):
        return self.name



class Tender(models.Model):

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        PUBLISHED = "published", "Published"
        CANCELLED = "cancelled", "Cancelled"

    reference = models.CharField(max_length=40)

    title = models.CharField(max_length=200)

    description = models.TextField()

    category = models.ForeignKey(
        TenderCategory,
        on_delete=models.PROTECT,
        related_name="tenders"
    )

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_tenders",
        editable=False,
    )

    opens_at = models.DateTimeField()

    closes_at = models.DateTimeField()

    status = models.CharField(
        max_length=12,
        choices=Status.choices,
        default=Status.DRAFT,
        editable=False,
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints: ClassVar[list] = [
            models.UniqueConstraint(
                Upper(Trim("reference")),
                name="unique_tender_reference"
            ),

            models.CheckConstraint(
                condition=models.Q(
                    closes_at__gt=models.F("opens_at")
                ),
                name="valid_tender_window",
            ),
        ]

    def is_open(self, at=None):
        at = at or timezone.now()

        return (
            self.status == self.Status.PUBLISHED
            and self.opens_at <= at < self.closes_at
        )

    def __str__(self):
        return f"{self.reference} - {self.title}"



class TenderSubmission(models.Model):

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        SUBMITTED = "submitted", "Submitted"
        EVALUATING = "evaluating", "Under evaluation"
        APPROVAL = "approval", "Awaiting approval"
        AWARDED = "awarded", "Awarded"
        REJECTED = "rejected", "Rejected"

    reference = models.UUIDField(
        default=uuid.uuid4,
        unique=True,
        editable=False
    )

    tender = models.ForeignKey(
        Tender,
        on_delete=models.PROTECT,
        related_name="submissions"
    )

    company = models.ForeignKey(
        "companies.Company",
        on_delete=models.PROTECT,
        related_name="submissions"
    )

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_submissions",
        editable=False,
    )

    proposal = models.TextField(blank=True)

    amount = models.DecimalField(
        max_digits=15,
        decimal_places=2,
        null=True,
        blank=True
    )

    status = models.CharField(
        max_length=12,
        choices=Status.choices,
        default=Status.DRAFT,
        editable=False,
    )

    created_at = models.DateTimeField(auto_now_add=True)

    submitted_at = models.DateTimeField(
        null=True,
        blank=True,
        editable=False
    )

    class Meta:
        constraints: ClassVar[list] = [
            models.CheckConstraint(
                condition=(
                    models.Q(amount__isnull=True)
                    | models.Q(amount__gt=0)
                ),
                name="positive_tender_amount",
            ),

            models.CheckConstraint(
                condition=(
                    models.Q(
                        status="draft",
                        submitted_at__isnull=True
                    )
                    | (
                        models.Q(
                            status__in=[
                                "submitted",
                                "evaluating",
                                "approval",
                                "awarded",
                                "rejected",
                            ],
                            submitted_at__isnull=False,
                            amount__isnull=False,
                        )
                        & ~models.Q(proposal="")
                    )
                ),
                name="valid_submission_state",
            ),
            
            # Prevent multiple winning submissions
            models.UniqueConstraint(
                fields=["tender"],
                condition=models.Q(status="awarded"),
                name="one_award_per_tender",
            ),
        ]