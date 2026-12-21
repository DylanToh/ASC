import hashlib

from django.core.exceptions import SuspiciousFileOperation

from .models import Document, DocumentVersion
from .storage import private_path
from .validators import MAX_BYTES


def verified_bytes(document):

    # Retrieve the latest document version
    version = document.versions.order_by("-version").first()

    if (
        version is None
        or version.status != DocumentVersion.Status.CLEAN
        or version.inspected_at is None
        or not 0 < version.size_bytes <= MAX_BYTES
    ):
        return None

    # Retrieve private document content
    try:
        with private_path(version.storage_key).open("rb") as stream:
            data = stream.read(version.size_bytes + 1)

    except (OSError, SuspiciousFileOperation):
        return None

    # Verify actual file size
    if len(data) != version.size_bytes:
        return None

    # Verify document integrity
    if hashlib.sha256(data).hexdigest() != version.sha256:
        return None

    return version, data


def documents_ready(owner, required):

    found = set()

    for document in owner.documents.all():

        if verified_bytes(document) is None:
            return False

        found.add(document.kind)

    return required <= found


def registration_ready(company):

    return documents_ready(
        company,
        {
            Document.Kind.SSM,
            Document.Kind.PROFILE
        }
    )


def submission_ready(draft):

    return documents_ready(
        draft,
        {
            Document.Kind.PROPOSAL,
            Document.Kind.SUPPORTING
        }
    )