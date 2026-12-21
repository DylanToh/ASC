from uuid import UUID

from django.conf import settings
from django.core.exceptions import SuspiciousFileOperation


def _file_path(directory, storage_key):

    if not isinstance(storage_key, UUID):
        raise SuspiciousFileOperation(
            "Invalid document key."
        )

    root = settings.TRMS_STORAGE_ROOT.resolve(strict=True)
    folder = directory.resolve(strict=True)

    if folder != root / directory.name or not folder.is_dir():
        raise SuspiciousFileOperation(
            "Invalid storage directory."
        )

    path = folder / storage_key.hex

    if path.is_symlink() or path.resolve() != path:
        raise SuspiciousFileOperation(
            "Invalid file path."
        )

    return path


def quarantine_path(storage_key):

    return _file_path(
        settings.QUARANTINE_DIR,
        storage_key
    )


def private_path(storage_key):

    return _file_path(
        settings.PRIVATE_DIR,
        storage_key
    )