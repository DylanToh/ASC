from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from accounts.models import User
from accounts.roles import Role, require_role
from audit.services import record
from companies.models import Company
from documents.access import verified_bytes
from documents.models import Document
from tenders.models import Tender
from tenders.models import TenderSubmission as Bid

from .models import Evaluation


def _linked(user, bid):

    return (
        user.pk in (
            bid.created_by_id,
            bid.company.registered_by_id
        )
        or bid.company.representatives.filter(
            user=user
        ).exists()
    )


def _check_officer(officer, bid):

    require_role(
        officer,
        Role.EVALUATOR
    )

    if (
        officer.pk == bid.tender.created_by_id
        or _linked(officer, bid)
        or bid.company.reviews.filter(
            reviewer=officer
        ).exists()
    ):
        raise PermissionDenied




def _versions(bid):

    # Verify submission and tender eligibility
    if (
        bid.submitted_at is None
        or bid.company.status != Company.Status.APPROVED
        or bid.tender.status != Tender.Status.PUBLISHED
        or timezone.now() < bid.tender.closes_at
    ):
        raise ValidationError(
            "This bid is not eligible for evaluation."
        )

    versions = {}
    kinds = set()

    # Verify company and tender documents
    for owner in (bid.company, bid):

        for doc in owner.documents.all():

            result = verified_bytes(doc)

            if result is None:
                raise ValidationError(
                    "Document verification failed."
                )

            version = result[0]

            versions[str(doc.pk)] = [
                version.pk,
                version.sha256
            ]

            kinds.add(doc.kind)

    # Ensure all required document types exist
    if not set(Document.Kind.values) <= kinds:
        raise ValidationError(
            "Required documents are missing."
        )

    return versions




@transaction.atomic
def assign_evaluator(actor, reference, officer_id):

    require_role(
        actor,
        Role.PROCUREMENT
    )

    # Lock the submission and related records
    bid = Bid.objects.select_for_update().select_related(
        "company",
        "tender"
    ).get(
        reference=reference,
        tender__created_by=actor
    )

    # Prevent conflicts and self-assignment
    if _linked(actor, bid) or actor.pk == officer_id:
        raise PermissionDenied

    # Prevent duplicate evaluation assignments
    if bid.status != Bid.Status.SUBMITTED:
        raise ValidationError(
            "Expected a submitted bid."
        )

    # Retrieve and verify evaluation officer
    officer = User.objects.select_for_update().get(
        pk=officer_id
    )

    _check_officer(officer, bid)

    # Create evaluation assignment
    evaluation = Evaluation(
        submission=bid,
        officer=officer,
        assigned_by=actor,
        document_versions=_versions(bid),
    )

    evaluation.full_clean()
    evaluation.save()

    # Update submission workflow
    bid.status = Bid.Status.EVALUATING

    bid.save(
        update_fields=["status"]
    )

    record(
        actor,
        "evaluation.assigned",
        evaluation,
        officer.pk
    )

    return evaluation




@transaction.atomic
def assigned_evaluation(actor, reference):

    require_role(
        actor,
        Role.EVALUATOR
    )

    evaluation = Evaluation.objects.select_for_update().select_related(
        "officer",
        "submission__tender",
        "submission__company"
    ).filter(
        submission__reference=reference,
        submission__status=Bid.Status.EVALUATING,
        officer=actor,
        finalized_at__isnull=True,
    ).first()

    # Reject unauthorized or completed evaluations
    if evaluation is None:
        raise PermissionDenied

    bid = evaluation.submission

    # Recheck evaluator authorization
    _check_officer(
        evaluation.officer,
        bid
    )

    # Verify original document versions
    if _versions(bid) != evaluation.document_versions:
        raise ValidationError(
            "The assigned documents have changed."
        )

    return evaluation



@transaction.atomic
def save_evaluation(
    actor,
    reference,
    *,
    revision,
    technical,
    financial,
    remarks,
    finalize=False
):

    evaluation = assigned_evaluation(
        actor,
        reference
    )

    # Prevent conflicting modifications
    if (
        type(revision) is not int
        or revision != evaluation.revision
    ):
        raise ValidationError(
            "Reload the latest evaluation."
        )

    # Validate input types
    if (
        type(finalize) is not bool
        or not isinstance(remarks, str)
    ):
        raise ValidationError(
            "Invalid evaluation data."
        )

    # Validate technical and financial scores
    for score in (technical, financial):

        if (
            type(score) is not int
            or not 0 <= score <= 100
        ):
            raise ValidationError(
                "Enter whole numbers from 0 to 100."
            )

    # Record evaluation results
    evaluation.technical = technical
    evaluation.financial = financial
    evaluation.remarks = remarks.strip()
    evaluation.revision += 1

    # Validate finalization requirements
    if finalize:

        if not evaluation.remarks:
            raise ValidationError(
                "Explain both scores before finalizing."
            )

        evaluation.finalized_at = timezone.now()

    evaluation.full_clean()

    evaluation.save(
        update_fields=[
            "technical",
            "financial",
            "remarks",
            "revision",
            "finalized_at"
        ]
    )

    if finalize:

        record(
            actor,
            "evaluation.finalized",
            evaluation,
            evaluation.assigned_by_id
        )

    else:

        record(
            actor,
            "evaluation.saved",
            evaluation
        )


    # Forward completed evaluation to approval workflow
    if finalize:

        bid = evaluation.submission

        bid.status = Bid.Status.APPROVAL

        bid.save(
            update_fields=["status"]
        )

    return evaluation