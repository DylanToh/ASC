from io import BytesIO

from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from accounts.roles import Role, require_role
from companies.models import Company

from .access import verified_bytes
from .models import Document


from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from evaluations.services import assigned_evaluation


from audit.services import record


def _can_download(actor, document):

    # Company registration documents
    if document.company_id:

        company = document.company

        if company.status == Company.Status.PENDING:
            return company.registered_by_id == actor.pk

    # Tender submission documents
    else:

        draft = document.submission

        if draft.created_by_id != actor.pk:
            return False

        company = draft.company

    # Verify active company membership
    return (
        company.status == Company.Status.APPROVED
        and company.representatives.filter(
            user=actor,
            revoked_at__isnull=True
        ).exists()
    )


@never_cache
@require_GET
def download_document(request, document_id):

    require_role(request.user, Role.COMPANY)

    document = get_object_or_404(
        Document.objects.select_related(
            "company",
            "submission__company"
        ),
        pk=document_id,
    )

    # Prevent unauthorized document access
    if not _can_download(request.user, document):
        raise Http404

    return _attachment(request.user, document)


@transaction.atomic
def _attachment(actor, document, expected=None):

    result = verified_bytes(document)

    if result is None:
        raise Http404

    version, data = result

    if (
        expected is not None
        and expected != [version.pk, version.sha256]
    ):
        raise Http404

    # Return the verified file as an attachment
    response = FileResponse(
        BytesIO(data),
        as_attachment=True,
        filename=version.original_name,
        content_type="application/octet-stream",
    )

    response["X-Content-Type-Options"] = "nosniff"

    record(
        actor,
        "download.authorized",
        version
    )

    return response



@never_cache
@require_GET
@transaction.atomic
def evaluator_download(request, reference, document_id):
        # Require an authenticated evaluation officer session
    if request.session.get("staff_roles") != [Role.EVALUATOR]:

        raise Http404

    try:
        evaluation = assigned_evaluation(
            request.user,
            reference
        )

    except (PermissionDenied, ValidationError):
        raise Http404

    # Restrict downloads to assigned submission documents
    document = get_object_or_404(
        evaluation.submission.documents,
        pk=document_id
    )

    # Verify the document against its assigned version
    return _attachment(
        request.user,
        document,
        evaluation.document_versions[str(document.pk)]
    )


