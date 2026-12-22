from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from audit.services import record

from .models import RoleChangeRequest as Change
from .models import User
from .roles import Role, require_role


def check_change(target, role, action):

    if (
        role not in Role.values
        or action not in Change.Action.values
    ):

        raise ValidationError(
            "Invalid role or action."
        )

    # Protect unrestricted Django administration accounts
    if target.is_superuser or target.is_staff:

        raise PermissionDenied

    current = set(
        target.groups.values_list(
            "name",
            flat=True
        )
    )

    # Account suspension and reactivation
    if action in (
        Change.Action.DISABLE,
        Change.Action.ENABLE
    ):

        if current != {role}:

            raise ValidationError(
                "Select the account's current role."
            )

        if target.is_active == (
            action == Change.Action.ENABLE
        ):

            raise ValidationError(
                "Account status has already changed."
            )

        return

    # Company membership follows its own workflow
    if role == Role.COMPANY or Role.COMPANY in current:

        raise ValidationError(
            "Company membership uses the company portal."
        )

    # Require existing MFA enrollment for staff roles
    if action == Change.Action.GRANT:

        if (
            current
            or not target.is_active
            or not hasattr(target, "staffdevice")
        ):

            raise ValidationError(
                "Select an active, MFA-enrolled user with no role."
            )

    elif role not in current:

        raise ValidationError(
            "The user does not hold this role."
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

        # Apply independently approved changes
        if change.action == Change.Action.GRANT:

            target.groups.add(
                Group.objects.get(
                    name=change.role
                )
            )

        elif change.action == Change.Action.REVOKE:

            target.groups.remove(
                Group.objects.get(
                    name=change.role
                )
            )

        else:

            target.is_active = (
                change.action == Change.Action.ENABLE
            )

        # Invalidate previous authenticated sessions
        target.access_version += 1

        target.save(
            update_fields=[
                "access_version",
                "is_active"
            ]
        )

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