from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from accounts.roles import Role, require_role
from audit.services import record

from .models import Company, RegistrationReview


def registration_documents_cleared(company):

    from documents.access import registration_ready

    return registration_ready(company)


@transaction.atomic
def review_registration(actor, company_id, decision, remarks=""):

    require_role(actor, Role.PROCUREMENT)

    company = Company.objects.select_for_update().get(
        pk=company_id
    )

    # Prevent conflicts of interest
    if actor.pk == company.registered_by_id or company.representatives.filter(
        user=actor,
        revoked_at__isnull=True
    ).exists():
        raise PermissionDenied

    # Prevent repeated decisions
    if company.status != Company.Status.PENDING:
        raise ValidationError(
            "This registration has already been reviewed."
        )

    # Validate review decision
    if decision not in RegistrationReview.Decision.values:
        raise ValidationError("Invalid review decision.")

    remarks = (remarks or "").strip()

    # Require rejection justification
    if decision == Company.Status.REJECTED and not remarks:
        raise ValidationError(
            "Provide a reason for rejection."
        )

    # Verify document inspection
    if (
        decision == Company.Status.APPROVED
        and not registration_documents_cleared(company)
    ):
        raise ValidationError(
            "The registration documents have not been cleared."
        )

    # Record review history
    review = RegistrationReview(
        company=company,
        reviewer=actor,
        decision=decision,
        remarks=remarks
    )

    review.full_clean()
    review.save()


    # Establish initial company representative membership
    if (
        decision == Company.Status.APPROVED
        and not company.representatives.filter(
            user_id=company.registered_by_id
        ).exists()
    ):

        company.representatives.create(
            user_id=company.registered_by_id
        )
    


    # Update registration status
    company.status = decision

    company.save(
        update_fields=["status", "updated_at"]
    )

    record(
        actor,
        f"registration.{decision}",
        review,
        company.registered_by_id
    )

    return review


def require_submission_access(actor, company_id, *, lock=False):

    require_role(actor, Role.COMPANY)

    companies = Company.objects.filter(
        pk=company_id,
        status=Company.Status.APPROVED,
        representatives__user=actor,
        representatives__revoked_at__isnull=True,
    )

    if lock:
        companies = companies.select_for_update()

    company = companies.first()

    if company is None:
        raise PermissionDenied

    return company