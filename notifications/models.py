from typing import ClassVar

from django.conf import settings
from django.db import models
from django.utils import timezone


class EmailJob(models.Model):

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        SENT = "sent", "Sent"
        FAILED = "failed", "Failed"
        SKIPPED = "skipped", "Skipped"

    event = models.OneToOneField(
        "audit.AuditEvent",
        on_delete=models.PROTECT
    )

    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT
    )

    status = models.CharField(
        max_length=8,
        choices=Status.choices,
        default=Status.PENDING
    )

    attempts = models.PositiveSmallIntegerField(
        default=0
    )

    next_attempt = models.DateTimeField(
        default=timezone.now
    )

    sent_at = models.DateTimeField(
        null=True
    )

    last_error = models.CharField(
        max_length=80,
        blank=True
    )

    # Account authorization version at recovery request time
    reset_version = models.PositiveBigIntegerField(
        null=True,
        editable=False
    )

    # Recovery request expiration
    reset_expires_at = models.DateTimeField(
        null=True,
        editable=False
    )


    class Meta:

        indexes: ClassVar[list] = [
            models.Index(
                fields=["status", "next_attempt"]
            )
        ]

        constraints: ClassVar[list] = [

            models.CheckConstraint(
                condition=(
                    models.Q(
                        status="sent",
                        sent_at__isnull=False
                    )
                    | models.Q(
                        status__in=[
                            "pending",
                            "failed",
                            "skipped"
                        ],
                        sent_at__isnull=True
                    )
                ),
                name="email_delivery_state",
            ),
        ]