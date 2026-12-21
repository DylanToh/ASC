import hashlib
import hmac
import re

from io import BytesIO
from pathlib import PureWindowsPath
from zipfile import BadZipFile, ZipFile

from django.core.exceptions import ValidationError


# Maximum upload size: 10 MiB
MAX_BYTES = 10 * 1024 * 1024


# Expected internal Office document components
OFFICE_PARTS = {
    ".docx": "word/document.xml",
    ".xlsx": "xl/workbook.xml",
    ".pptx": "ppt/presentation.xml",
}

def check_office(data, extension):

    if not data.startswith(b"PK\x03\x04"):
        raise ValidationError(
            "Invalid Office file signature."
        )

    try:
        with ZipFile(BytesIO(data)) as archive:

            entries = archive.infolist()
            names = set(archive.namelist())

            required = {
                "[Content_Types].xml",
                "_rels/.rels",
                OFFICE_PARTS[extension]
            }

            if not required <= names or len(names) != len(entries):
                raise ValidationError(
                    "Invalid or mismatched Office document."
                )

            # Restrict archive processing
            if (
                len(entries) > 1000
                or sum(e.file_size for e in entries) > 50 * 1024**2
            ):
                raise ValidationError(
                    "Office package exceeds inspection limits."
                )

            for entry in entries:

                if (
                    entry.flag_bits & 1
                    or entry.filename.lower().endswith("vbaproject.bin")
                ):
                    raise ValidationError(
                        "Encrypted files and VBA macros are unsupported."
                    )

    except (BadZipFile, ValueError, OSError) as exc:
        raise ValidationError(
            "Unreadable Office file."
        ) from exc


def validate_upload(upload):

    name = upload.name or ""

    # Validate filename and extension
    if not re.fullmatch(
        r"[\w][\w ()-]{0,114}\.(pdf|docx|xlsx|pptx)",
        name,
        re.I
    ):
        raise ValidationError(
            "Use a simple PDF, DOCX, XLSX or PPTX filename."
        )

    path = PureWindowsPath(name)

    if path.is_reserved():
        raise ValidationError(
            "Reserved Windows filename."
        )

    # Read a bounded amount of data
    upload.seek(0)

    try:
        data = upload.read(MAX_BYTES + 1)
    finally:
        upload.seek(0)

    # Validate actual file size
    if not data or len(data) > MAX_BYTES:
        raise ValidationError(
            "File must be nonempty and at most 10 MiB."
        )

    extension = path.suffix.lower()

    # Validate PDF signature
    if extension == ".pdf":

        if (
            not data.startswith(b"%PDF-")
            or not data.rstrip().endswith(b"%%EOF")
        ):
            raise ValidationError(
                "Invalid PDF signature."
            )

    else:
        check_office(data, extension)

    # Generate file metadata
    return {
        "original_name": name,
        "size_bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }




def verify_integrity(path, expected_sha256):

    try:
        with path.open("rb") as stream:
            actual = hashlib.file_digest(
                stream,
                "sha256"
            ).hexdigest()

    except OSError:
        return False

    return hmac.compare_digest(
        actual,
        expected_sha256
    )