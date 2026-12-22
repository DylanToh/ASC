from typing import ClassVar

from django.conf import settings
from django.db import models


class AuditEvent(models.Model):

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        on_delete=models.PROTECT
    )

    action = models.CharField(
        max_length=64
    )

    resource = models.CharField(
        max_length=100
    )

    resource_id = models.PositiveBigIntegerField()

    created_at = models.DateTimeField(
        auto_now_add=True,
        db_index=True
    )

    class Meta:

        indexes: ClassVar[list] = [
            models.Index(
                fields=["resource", "resource_id"]
            )
        ]

    # Prevent modification through normal model operations
    def save(self, *args, **kwargs):

        if not self._state.adding:
            raise PermissionError(
                "Audit events cannot be edited."
            )

        kwargs["force_insert"] = True

        super().save(*args, **kwargs)

    # Prevent individual record deletion
    def delete(self, *args, **kwargs):

        raise PermissionError(
            "Audit events cannot be deleted."
        )