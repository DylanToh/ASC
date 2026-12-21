from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from accounts.roles import Role, require_role
from companies.services import require_submission_access
from .models import Tender, TenderCategory, TenderSubmission


from audit.services import record


@transaction.atomic
def create_tender(
    actor,
    reference,
    title,
    description,
    category_id,
    opens_at,
    closes_at
):
    require_role(actor, Role.PROCUREMENT)

    category = TenderCategory.objects.select_for_update().get(
        pk=category_id,
        is_active=True
    )

    tender = Tender(
        reference=reference.strip().upper(),
        title=title.strip(),
        description=description.strip(),
        category=category,
        opens_at=opens_at,
        closes_at=closes_at,
        created_by=actor,
    )

    tender.full_clean()
    tender.save()

    record(actor, "tender.created", tender)

    return tender



@transaction.atomic
def change_tender_status(actor, tender_id, status):

    require_role(actor, Role.PROCUREMENT)

    tender = Tender.objects.select_for_update().get(
        pk=tender_id,
        created_by=actor
    )

    if status == Tender.Status.PUBLISHED:

        if tender.status != Tender.Status.DRAFT:
            raise ValidationError(
                "Only drafts can be published."
            )

        if (
            not tender.category.is_active
            or tender.closes_at <= timezone.now()
        ):
            raise ValidationError(
                "Check the category and closing time."
            )

    elif status == Tender.Status.CANCELLED:

        if tender.status == Tender.Status.CANCELLED:
            raise ValidationError(
                "Already cancelled."
            )

        if tender.submissions.filter(
            submitted_at__isnull=False
        ).exists():
            raise ValidationError(
                "Cannot cancel a tender with submitted bids here."
            )

    else:
        raise ValidationError("Invalid status change.")

    tender.status = status
    tender.save(update_fields=["status"])

    record(actor, f"tender.{status}", tender)

    return tender


@transaction.atomic
def save_draft(
    actor,
    company_id,
    tender_id,
    proposal,
    amount,
    *,
    reference=None
):
    company = require_submission_access(
        actor,
        company_id,
        lock=True
    )

    tender = Tender.objects.select_for_update().get(
        pk=tender_id
    )

    if not tender.is_open():
        raise ValidationError(
            "This tender is not open."
        )

    if reference is None:

        draft = TenderSubmission(
            company=company,
            tender=tender,
            created_by=actor
        )

    else:

        draft = TenderSubmission.objects.select_for_update().get(
            reference=reference,
            company=company,
            tender=tender,
            created_by=actor,
            status=TenderSubmission.Status.DRAFT,
        )

    draft.proposal = proposal.strip()
    draft.amount = amount

    draft.full_clean()

    draft.save(
        update_fields=[
            "proposal",
            "amount"
        ] if draft.pk else None
    )

    record(actor, "draft.saved", draft)

    return draft




def documents_cleared(draft):

    from documents.access import (
        registration_ready,
        submission_ready
    )

    return (
        registration_ready(draft.company)
        and submission_ready(draft)
    )


@transaction.atomic
def submit_draft(actor, company_id, reference):

    company = require_submission_access(
        actor,
        company_id,
        lock=True
    )

    draft = TenderSubmission.objects.select_for_update().get(
        reference=reference,
        company=company,
        created_by=actor
    )

    if draft.submitted_at is None:

        if draft.status != TenderSubmission.Status.DRAFT:
            raise ValidationError(
                "Invalid submission status."
            )

        if not draft.proposal.strip() or draft.amount is None:
            raise ValidationError(
                "Enter a proposal and amount."
            )

        if not documents_cleared(draft):
            raise ValidationError(
                "Documents have not been cleared."
            )

        tender = Tender.objects.select_for_update().get(
            pk=draft.tender_id
        )

        submitted_at = timezone.now()

        if not tender.is_open(submitted_at):
            raise ValidationError(
                "This tender is not open."
            )

        draft.status = TenderSubmission.Status.SUBMITTED
        draft.submitted_at = submitted_at

        draft.full_clean()

        draft.save(
            update_fields=["status", "submitted_at"]
        )

        record(
            actor,
            "bid.submitted",
            draft,
            actor.pk
        )

    return {
        "reference": str(draft.reference),
        "submitted_at": draft.submitted_at
    }