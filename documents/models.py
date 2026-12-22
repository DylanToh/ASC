import uuid
from typing import ClassVar

from django.conf import settings
from django.db import models


class Document(models.Model):

    class Kind(models.TextChoices):
        SSM = "ssm", "SSM Certificate"
        PROFILE = "profile", "Company Profile"
        PROPOSAL = "proposal", "Tender Proposal"
        SUPPORTING = "supporting", "Supporting Document"

    kind = models.CharField(
        max_length=12,
        choices=Kind.choices
    )

    company = models.ForeignKey(
        "companies.Company",
        on_delete=models.PROTECT,
        related_name="documents",
        null=True,
        blank=True,
    )

    submission = models.ForeignKey(
        "tenders.TenderSubmission",
        on_delete=models.PROTECT,
        related_name="documents",
        null=True,
        blank=True,
    )

    class Meta:
        constraints: ClassVar[list] = [
            models.CheckConstraint(
                condition=(
                    models.Q(
                        kind__in=["ssm", "profile"],
                        company__isnull=False,
                        submission__isnull=True,
                    )
                    | models.Q(
                        kind__in=["proposal", "supporting"],
                        company__isnull=True,
                        submission__isnull=False,
                    )
                ),
                name="valid_document_owner",
            ),

            models.UniqueConstraint(
                fields=["company", "kind"],
                condition=models.Q(company__isnull=False),
                name="one_company_document_per_kind",
            ),

            models.UniqueConstraint(
                fields=["submission"],
                condition=models.Q(kind="proposal"),
                name="one_proposal_per_submission",
            ),
        ]



class DocumentVersion(models.Model):

    class Status(models.TextChoices):
        PENDING = "pending", "Pending inspection"
        CLEAN = "clean", "Cleared"
        REJECTED = "rejected", "Rejected"
        ERROR = "error", "Inspection failed"

    document = models.ForeignKey(
        Document,
        on_delete=models.PROTECT,
        related_name="versions"
    )

    version = models.PositiveIntegerField(
        editable=False
    )

    storage_key = models.UUIDField(
        default=uuid.uuid4,
        unique=True,
        editable=False
    )

    original_name = models.CharField(
        max_length=255
    )

    size_bytes = models.PositiveBigIntegerField(
        editable=False
    )

    sha256 = models.CharField(
        max_length=64,
        editable=False
    )

    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="uploaded_versions",
        editable=False,
    )

    uploaded_at = models.DateTimeField(
        auto_now_add=True
    )

    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.PENDING,
        editable=False,
    )

    inspected_at = models.DateTimeField(
        null=True,
        editable=False
    )

    class Meta:
        constraints: ClassVar[list] = [
            models.UniqueConstraint(
                fields=["document", "version"],
                name="unique_document_version",
            ),

            models.CheckConstraint(
                condition=models.Q(
                    version__gt=0,
                    size_bytes__gt=0,
                    sha256__regex=r"^[0-9a-f]{64}$",
                ),
                name="valid_document_metadata",
            ),

            models.CheckConstraint(
                condition=(
                    models.Q(
                        status="pending",
                        inspected_at__isnull=True
                    )
                    | models.Q(
                        status__in=[
                            "clean",
                            "rejected",
                            "error"
                        ],
                        inspected_at__isnull=False,
                    )
                ),
                name="valid_inspection_state",
            ),
        ]