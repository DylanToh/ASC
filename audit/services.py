from django.db import transaction

from notifications.models import EmailJob

from .models import AuditEvent


def record(actor, action, obj, notify=None):

    # Require an existing database transaction
    if not transaction.get_connection().in_atomic_block:
        raise RuntimeError(
            "Audit logging requires an active transaction."
        )

    # Record the business operation
    event = AuditEvent.objects.create(
        actor=actor,
        action=action,
        resource=obj._meta.label_lower,
        resource_id=obj.pk,
    )

    # Create notification job when required
    if notify is not None:

        EmailJob.objects.create(
            event=event,
            recipient_id=notify
        )

    return event