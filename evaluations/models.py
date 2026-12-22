from typing import ClassVar

from django.conf import settings
from django.db import models
from django.db.models import F, Q


class Evaluation(models.Model):

    submission = models.OneToOneField(
        "tenders.TenderSubmission",
        on_delete=models.PROTECT,
        related_name="evaluation",
    )

    officer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="evaluations",
    )

    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="assigned_evaluations",
    )

    assigned_at = models.DateTimeField(
        auto_now_add=True
    )

    document_versions = models.JSONField(
        editable=False
    )

    technical = models.PositiveSmallIntegerField(
        null=True,
        blank=True
    )

    financial = models.PositiveSmallIntegerField(
        null=True,
        blank=True
    )

    remarks = models.TextField(
        max_length=2000,
        blank=True
    )

    revision = models.PositiveIntegerField(
        default=0
    )

    finalized_at = models.DateTimeField(
        null=True,
        blank=True
    )

    class Meta:

        constraints: ClassVar[list] = [

            # Prevent self-assignment
            models.CheckConstraint(
                condition=~Q(
                    officer=F("assigned_by")
                ),
                name="evaluation_no_self_assignment",
            ),

            # Restrict evaluation scores
            models.CheckConstraint(
                condition=Q(
                    technical__lte=100,
                    financial__lte=100
                ),
                name="evaluation_score_limits",
            ),

            # Final evaluations must contain complete results
            models.CheckConstraint(
                condition=Q(
                    finalized_at__isnull=True
                ) | (
                    Q(
                        technical__isnull=False,
                        financial__isnull=False
                    )
                    & ~Q(remarks="")
                ),
                name="evaluation_final_complete",
            ),
        ]