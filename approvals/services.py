from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from accounts.models import User
from accounts.roles import Role, require_role
from evaluations.models import Evaluation
from evaluations.services import _linked, _versions
from tenders.models import TenderSubmission as Bid

from .models import ApprovalStage, ApprovalDecision

from audit.services import record


Outcome = ApprovalDecision.Outcome


def _case(reference):

    case = Evaluation.objects.select_for_update().select_related(
        "submission__company",
        "submission__tender"
    ).filter(
        submission__reference=reference,
        submission__status=Bid.Status.APPROVAL,
        finalized_at__isnull=False,
    ).first()

    if case is None:
        raise ValidationError(
            "This submission is not awaiting approval."
        )

    return case


def _verify(case):

    bid = case.submission

    if _versions(bid) != case.document_versions:
        raise ValidationError(
            "The evaluated documents have changed."
        )


def _independent(member, case):

    require_role(
        member,
        Role.COMMITTEE
    )

    bid = case.submission

    if (
        member.pk in (
            case.officer_id,
            case.assigned_by_id,
            bid.tender.created_by_id
        )
        or _linked(member, bid)
        or bid.company.reviews.filter(
            reviewer=member
        ).exists()
    ):
        raise PermissionDenied



@transaction.atomic
def assign_panel(actor, reference, member_ids):

    require_role(
        actor,
        Role.PROCUREMENT
    )

    case = _case(reference)
    bid = case.submission

    # Verify assignment authority
    if (
        actor.pk != bid.tender.created_by_id
        or _linked(actor, bid)
    ):
        raise PermissionDenied

    # Prevent repeated panel assignments
    if case.stages.exists():
        raise ValidationError(
            "A panel is already assigned."
        )

    # Require three different approval officers
    if (
        not isinstance(member_ids, (list, tuple))
        or len(member_ids) != 3
        or any(type(pk) is not int for pk in member_ids)
        or len(set(member_ids)) != 3
    ):
        raise ValidationError(
            "Select three different officers in level order."
        )

    # Lock user records in a consistent order
    users = {
        u.pk: u
        for u in User.objects.select_for_update()
        .filter(pk__in=[actor.pk, *member_ids])
        .order_by("pk")
    }

    # Recheck procurement authority
    require_role(
        users[actor.pk],
        Role.PROCUREMENT
    )

    # Verify evaluated documents
    _verify(case)

    # Create the three approval stages
    for level, pk in enumerate(member_ids, start=1):

        if pk not in users:
            raise ValidationError(
                "Unknown approver."
            )

        _independent(
            users[pk],
            case
        )

        ApprovalStage.objects.create(
            evaluation=case,
            level=level,
            approver=users[pk],
            assigned_by=actor
        )

    record(
        actor,
        "panel.assigned",
        case,
        member_ids[0]
    )


    return case


@transaction.atomic
def current_stage(actor, reference):

    require_role(
        actor,
        Role.COMMITTEE
    )

    case = _case(reference)

    # Retrieve approval stages under the locked evaluation
    stages = list(
        case.stages.order_by("level")
    )

    # Verify complete approval configuration
    if [s.level for s in stages] != [1, 2, 3]:
        raise ValidationError(
            "Incomplete approval panel."
        )

    # Retrieve existing approval history
    history = list(
        ApprovalDecision.objects.filter(
            stage__evaluation=case
        ).order_by(
            "stage__level"
        ).values_list(
            "stage__level",
            "outcome"
        )
    )

    # Verify previous approvals are sequential
    if len(history) >= 3 or history != [
        (i, Outcome.APPROVE)
        for i in range(1, len(history) + 1)
    ]:
        raise ValidationError(
            "This approval cannot proceed."
        )

    # Determine the next authorized approval stage
    stage = stages[len(history)]

    if actor.pk != stage.approver_id:
        raise PermissionDenied

    # Recheck current account authorization
    member = User.objects.select_for_update().get(
        pk=actor.pk
    )

    _independent(
        member,
        case
    )

    # Verify document integrity
    _verify(case)

    return stage



@transaction.atomic
def decide(
    actor,
    reference,
    level,
    outcome,
    remarks=""
):

    # Retrieve the currently authorized stage
    stage = current_stage(
        actor,
        reference
    )

    # Prevent outdated or manipulated approval requests
    if (
        type(level) is not int
        or level != stage.level
    ):
        raise ValidationError(
            "Reload the current approval level."
        )

    # Validate decision input
    if (
        outcome not in Outcome.values
        or not isinstance(remarks, str)
    ):
        raise ValidationError(
            "Invalid decision."
        )

    remarks = remarks.strip()

    # Require rejection justification
    if outcome == Outcome.REJECT and not remarks:
        raise ValidationError(
            "Provide a rejection reason."
        )

    # Record the decision
    decision = ApprovalDecision(
        stage=stage,
        outcome=outcome,
        remarks=remarks
    )

    decision.full_clean()
    decision.save()

    bid = stage.evaluation.submission

    # Determine the next notification recipient
    if (
        outcome == Outcome.APPROVE
        and stage.level < 3
    ):

        recipient = stage.evaluation.stages.get(
            level=stage.level + 1
        ).approver_id

    else:
        recipient = bid.created_by_id

    # Record approval or rejection
    record(
        actor,
        f"approval.{stage.level}.{outcome}",
        decision,
        recipient
    )


    # Reject the submission immediately
    if outcome == Outcome.REJECT:

        bid.status = Bid.Status.REJECTED

    # Award after successful final approval
    elif stage.level == 3:

        if bid.tender.submissions.filter(
            status=Bid.Status.AWARDED
        ).exists():
            raise ValidationError(
                "This tender already has a winning bid."
            )

        bid.status = Bid.Status.AWARDED

    else:
        # Continue to the next approval level
        return decision

    # Save the final submission status
    bid.save(
        update_fields=["status"]
    )

    return decision