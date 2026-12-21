from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from .models import RoleChangeRequest as Change, User
from .roles import Role, require_role

from audit.services import record


def check_change(target, role, action):
    if role not in Role.values or action not in Change.Action.values:
        raise ValidationError("Invalid role or action.")

    granting = action == Change.Action.GRANT

    if granting and not target.is_active:
        raise ValidationError(
            "Cannot grant a role to an inactive user."
        )

    if target.groups.filter(name=role).exists() == granting:
        raise ValidationError(
            "This change is no longer needed."
        )


@transaction.atomic
def request_change(actor, target_id, role, action, reason):

    require_role(actor, Role.ADMIN)

    target = User.objects.select_for_update().get(
        pk=target_id
    )

    if actor.pk == target.pk:
        raise PermissionDenied

    check_change(target, role, action)

    change = Change(
        target=target,
        requester=actor,
        role=role,
        action=action,
        reason=reason.strip(),
    )

    change.full_clean()
    change.save()

    record(actor, "role.requested", change)

    return change


@transaction.atomic
def review_change(actor, change_id, decision):

    require_role(actor, Role.ADMIN)

    change = Change.objects.select_for_update().get(
        pk=change_id
    )

    if actor.pk in (change.requester_id, change.target_id):
        raise PermissionDenied

    if change.status != Change.Status.PENDING:
        raise ValidationError(
            "This request has already been reviewed."
        )

    if decision not in (
        Change.Status.APPROVED,
        Change.Status.REJECTED
    ):
        raise ValidationError("Invalid decision.")

    if decision == Change.Status.APPROVED:

        ids = [
            actor.pk,
            change.requester_id,
            change.target_id
        ]

        users = {
            user.pk: user
            for user in User.objects.select_for_update()
            .filter(pk__in=ids)
            .order_by("pk")
        }

        require_role(users[actor.pk], Role.ADMIN)
        require_role(users[change.requester_id], Role.ADMIN)

        target = users[change.target_id]

        check_change(target, change.role, change.action)

        group = Group.objects.get(name=change.role)

        if change.action == Change.Action.GRANT:
            target.groups.add(group)
        else:
            target.groups.remove(group)

    change.status = decision
    change.reviewer = actor
    change.reviewed_at = timezone.now()

    change.save(
        update_fields=[
            "status",
            "reviewer",
            "reviewed_at"
        ]
    )

    record(
        actor,
        f"role.{decision}",
        change,
        change.target_id
    )
    
    return change