from typing import ClassVar

from django.conf import settings
from django.db import models
from django.db.models import F, Q


class ApprovalStage(models.Model):

    evaluation = models.ForeignKey(
        "evaluations.Evaluation",
        on_delete=models.PROTECT,
        related_name="stages",
    )

    level = models.PositiveSmallIntegerField()

    approver = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="approval_tasks",
    )

    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="approval_assignments",
    )

    assigned_at = models.DateTimeField(
        auto_now_add=True
    )

    class Meta:

        constraints: ClassVar[list] = [

            # Only three approval levels are allowed
            models.CheckConstraint(
                condition=Q(level__in=[1, 2, 3]),
                name="valid_approval_level",
            ),

            # Prevent self-assignment
            models.CheckConstraint(
                condition=~Q(
                    approver=F("assigned_by")
                ),
                name="no_self_assigned_approval",
            ),

            # Prevent duplicate approval stages
            models.UniqueConstraint(
                fields=["evaluation", "level"],
                name="one_stage_per_level",
            ),

            # Require independent approvers
            models.UniqueConstraint(
                fields=["evaluation", "approver"],
                name="independent_approvers",
            ),
        ]


class ApprovalDecision(models.Model):

    class Outcome(models.TextChoices):
        APPROVE = "approve", "Approve"
        REJECT = "reject", "Reject"

    stage = models.OneToOneField(
        ApprovalStage,
        on_delete=models.PROTECT,
        related_name="decision",
    )

    outcome = models.CharField(
        max_length=7,
        choices=Outcome.choices
    )

    remarks = models.TextField(
        max_length=1000,
        blank=True
    )

    decided_at = models.DateTimeField(
        auto_now_add=True
    )

    class Meta:

        constraints: ClassVar[list] = [

            models.CheckConstraint(
                condition=(
                    Q(outcome="approve")
                    | (
                        Q(outcome="reject")
                        & ~Q(remarks="")
                    )
                ),
                name="valid_approval_decision",
            ),
        ]