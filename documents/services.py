from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import Max

from accounts.roles import Role, require_role
from companies.models import Company
from companies.services import require_submission_access
from tenders.models import Tender, TenderSubmission

from .models import Document, DocumentVersion
from .storage import quarantine_path
from .validators import MAX_BYTES, validate_upload

from audit.services import record



def _get_document(actor, company_id, kind, reference, supporting_id):
    kinds = Document.Kind

    if supporting_id is not None and kind != kinds.SUPPORTING:
        raise ValidationError("Unexpected supporting document ID.")

    # Company registration documents
    if kind in (kinds.SSM, kinds.PROFILE):

        if reference is not None:
            raise ValidationError("Unexpected draft reference.")

        company = Company.objects.select_for_update().filter(
            pk=company_id,
            registered_by=actor,
            status=Company.Status.PENDING,
        ).first()

        if company is None:
            raise PermissionDenied

        return company.documents.get_or_create(kind=kind)[0]

    # Tender submission documents
    if kind not in (kinds.PROPOSAL, kinds.SUPPORTING) or not reference:
        raise ValidationError(
            "Invalid document type or missing draft."
        )

    company = require_submission_access(
        actor,
        company_id,
        lock=True
    )

    draft = TenderSubmission.objects.select_for_update().filter(
        company=company,
        reference=reference,
        created_by=actor,
        status=TenderSubmission.Status.DRAFT,
        submitted_at__isnull=True,
    ).first()

    if draft is None:
        raise PermissionDenied

    # Verify tender availability
    tender = Tender.objects.select_for_update().get(
        pk=draft.tender_id
    )

    if not tender.is_open():
        raise ValidationError("This tender is closed.")

    # Proposal document
    if kind == kinds.PROPOSAL:
        return draft.documents.get_or_create(kind=kind)[0]

    # New supporting document
    if supporting_id is None:
        return draft.documents.create(kind=kind)

    # Existing supporting document
    document = draft.documents.filter(
        pk=supporting_id,
        kind=kind
    ).first()

    if document is None:
        raise PermissionDenied

    return document



def upload_document(
    actor,
    company_id,
    kind,
    upload,
    *,
    reference=None,
    supporting_id=None
):
    # Verify user role
    require_role(actor, Role.COMPANY)

    # Read and validate the same file content
    upload.seek(0)
    data = upload.read(MAX_BYTES + 1)

    metadata = validate_upload(
        ContentFile(data, name=upload.name)
    )

    created_path = None

    try:
        with transaction.atomic(durable=True):

            # Verify document ownership
            document = _get_document(
                actor,
                company_id,
                kind,
                reference,
                supporting_id
            )

            # Calculate the next version number
            latest = document.versions.aggregate(
                n=Max("version")
            )["n"]

            # Create pending document version
            version = DocumentVersion.objects.create(
                document=document,
                version=(latest or 0) + 1,
                uploaded_by=actor,
                **metadata,
            )

            # Store file in quarantine
            path = quarantine_path(version.storage_key)

            with path.open("xb") as stream:
                created_path = path
                stream.write(data)

            record(
                actor,
                "document.uploaded",
                version
            )

        return version

    except Exception:
        # Remove newly created file if the operation fails
        if created_path is not None:
            created_path.unlink(missing_ok=True)

        raise