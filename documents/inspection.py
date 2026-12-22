import hashlib

from django.core.exceptions import SuspiciousFileOperation
from django.db import transaction
from django.utils import timezone

from audit.services import record

from .models import DocumentVersion
from .scanner import scan_bytes
from .storage import private_path, quarantine_path
from .validators import MAX_BYTES

Status = DocumentVersion.Status



def _read(path):
    with path.open("rb") as stream:
        return stream.read(MAX_BYTES + 1)


def _scan_and_store(version):

    # Retrieve quarantined document
    source = quarantine_path(version.storage_key)
    data = _read(source)

    # Verify file size and SHA-256 integrity
    if (
        not 0 < len(data) <= MAX_BYTES
        or len(data) != version.size_bytes
        or hashlib.sha256(data).hexdigest() != version.sha256
    ):
        return Status.ERROR

    # Perform malware scanning
    verdict = scan_bytes(data)

    if verdict == Status.REJECTED:
        return Status.REJECTED

    # Verify that the file remains unchanged
    if verdict != Status.CLEAN or _read(source) != data:
        return Status.ERROR

    # Store the scanned content in private storage
    target = private_path(version.storage_key)

    try:
        with target.open("xb") as stream:
            stream.write(data)

    except FileExistsError:
        # A previous database commit may have failed after writing.
        pass

    # Verify private storage content
    if _read(target) != data:
        return Status.ERROR

    # Remove quarantine copy after successful database commit
    def cleanup():
        if _read(source) == data:
            source.unlink()

    transaction.on_commit(cleanup, robust=True)

    return Status.CLEAN



@transaction.atomic(durable=True)
def inspect_version(version_id, *, retry=False):

    # Lock the document version during inspection
    version = DocumentVersion.objects.select_for_update().get(
        pk=version_id
    )

    # Prevent repeated inspection of completed documents
    if (
        version.status != Status.PENDING
        and not (
            retry and version.status == Status.ERROR
        )
    ):
        return version.status

    try:
        version.status = _scan_and_store(version)

    except (OSError, SuspiciousFileOperation):
        version.status = Status.ERROR

    # Record inspection timestamp
    version.inspected_at = timezone.now()

    version.save(
        update_fields=["status", "inspected_at"]
    )

    record(
        None,
        f"scan.{version.status}",
        version
    )

    return version.status



