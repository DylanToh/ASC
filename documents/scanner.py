import os
import subprocess

from django.conf import settings

from .models import DocumentVersion
from .validators import MAX_BYTES


def scan_bytes(data):
    status = DocumentVersion.Status
    db = settings.CLAMAV_DB

    # Reject invalid input
    if not data or len(data) > MAX_BYTES:
        return status.ERROR

    # Check required signature databases
    for name in ("main", "daily", "bytecode"):
        if not any(
            (db / f"{name}.{ext}").is_file()
            for ext in ("cvd", "cld")
        ):
            return status.ERROR

    # Configure ClamAV scanning
    command = [
        str(settings.CLAMSCAN_EXE),
        f"--database={db}",
        "--official-db-only=yes",
        "--fail-if-cvd-older-than=7",
        "--alert-encrypted=yes",
        "--alert-exceeds-max=yes",
        "--max-filesize=50M",
        "--max-scansize=80M",
        "--no-summary",
        "-",
    ]

    # Restrict environment variables passed to ClamAV
    env = {
        key: os.environ[key]
        for key in ("SystemRoot", "TEMP", "TMP")
        if key in os.environ
    }

    try:
        result = subprocess.run(
            command,
            input=data,
            capture_output=True,
            timeout=settings.CLAMAV_TIMEOUT,
            env=env,
            shell=False,
            check=False,
        )

    except (OSError, subprocess.TimeoutExpired):
        return status.ERROR

    output = result.stdout.strip()

    # Malware or suspicious content detected
    if result.returncode == 1 and output.endswith(b" FOUND"):
        return status.REJECTED

    # Explicit confirmation of a successful clean scan
    if (
        result.returncode == 0
        and output == b"stdin: OK"
        and not result.stderr.strip()
    ):
        return status.CLEAN

    # Unexpected scanner response
    return status.ERROR

