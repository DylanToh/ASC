import hashlib
import os
import subprocess

from datetime import datetime
from getpass import getpass
from pathlib import Path
from tempfile import TemporaryDirectory

import psycopg


# =========================================
# Backup configuration
# =========================================

PG = Path(
    r"C:\Program Files\PostgreSQL\19\bin"
)

ZIP = Path(
    r"C:\Program Files\7-Zip\7z.exe"
)

ROOT = Path(
    os.environ["LOCALAPPDATA"]
) / "TRMS"

PRIVATE = ROOT / "storage" / "private"

OUT = ROOT / "backups"


# =========================================
# SHA-256 verification
# =========================================

def digest(path):

    with path.open("rb") as stream:

        return hashlib.file_digest(
            stream,
            "sha256"
        ).hexdigest()


# =========================================
# PostgreSQL database backup
# =========================================

def snapshot(folder):

    dump = folder / "trms.dump"

    # Establish a restricted backup transaction
    with psycopg.connect(
        host="127.0.0.1",
        port=5432,
        dbname="trms_db",
        user="trms_migrator",
        password=getpass("Migration password: "),
        connect_timeout=10
    ) as db:

        db.execute(
            "SET TRANSACTION ISOLATION LEVEL "
            "REPEATABLE READ, READ ONLY"
        )

        # Export a synchronized PostgreSQL snapshot
        token = db.execute(
            "SELECT pg_export_snapshot()"
        ).fetchone()[0]

        # Retrieve original document metadata
        versions = db.execute("""
            SELECT
                id,
                storage_key,
                status,
                inspected_at,
                size_bytes,
                sha256
            FROM trms.documents_documentversion
            ORDER BY id
        """).fetchall()

        # Prevent incomplete document backups
        if any(
            row[2] not in ("clean", "rejected")
            for row in versions
        ):

            raise ValueError(
                "Resolve pending or failed inspections first."
            )

        print(
            "Enter the same migration password for pg_dump."
        )

        # Export the application database schema
        subprocess.run(
            [
                PG / "pg_dump.exe",
                "-h", "127.0.0.1",
                "-p", "5432",
                "-U", "trms_migrator",
                "-W",
                "-d", "trms_db",
                "-Fc",
                "--schema=trms",
                "--strict-names",
                "--exclude-table-data=trms.django_session",
                "--snapshot=" + token,
                "-f", dump
            ],
            check=True
        )

    # Verify database archive readability
    subprocess.run(
        [
            PG / "pg_restore.exe",
            "--list",
            dump
        ],
        stdout=subprocess.DEVNULL,
        check=True
    )

    return versions


# =========================================
# Secure document backup
# =========================================

def copy_documents(folder, versions):

    target = folder / "private"

    target.mkdir()

    # Verify private storage location
    if PRIVATE.resolve(strict=True) != PRIVATE:

        raise ValueError(
            "Unexpected storage directory."
        )

    count = 0

    for pk, key, status, inspected, size, expected in versions:

        # Exclude rejected document contents
        if status == "rejected":
            continue

        src = PRIVATE / key.hex

        # Verify document inspection and storage
        if (
            status != "clean"
            or not inspected
            or not 0 < size <= 10 * 1024**2
            or src.is_symlink()
            or not src.is_file()
            or src.resolve() != src
            or src.stat().st_size != size
        ):

            raise ValueError(
                f"Missing or invalid version {pk}"
            )

        # Read a bounded amount of document data
        with src.open("rb") as stream:

            data = stream.read(size + 1)

        # Compare against original database metadata
        if (
            len(data) != size
            or hashlib.sha256(data).hexdigest() != expected
        ):

            raise ValueError(
                f"Integrity failure for version {pk}"
            )

        # Copy verified document
        dest = target / key.hex

        dest.write_bytes(data)

        # Verify the backup copy
        if digest(dest) != expected:

            raise ValueError(
                f"Copy verification failed for version {pk}"
            )

        count += 1

    return count


# =========================================
# Encrypted backup archive
# =========================================

def main():

    # Request a separate backup passphrase
    password = getpass(
        "New archive passphrase: "
    )

    if (
        len(password) < 16
        or not password.isascii()
        or not password.isprintable()
        or password != password.strip()
        or password != getpass("Confirm passphrase: ")
    ):

        raise ValueError(
            "Use matching passphrases with "
            "16+ printable ASCII characters."
        )

    # Create protected backup location
    OUT.mkdir(
        parents=True,
        exist_ok=True
    )

    if OUT.resolve() != OUT:

        raise ValueError(
            "Unexpected backup directory."
        )

    # Generate a unique archive filename
    name = datetime.now().strftime(
        "TRMS-%Y%m%d-%H%M%S-%f.7z"
    )

    final = OUT / name

    # Temporary database and document staging
    with TemporaryDirectory(dir=OUT) as tmp:

        folder = Path(tmp)

        versions = snapshot(folder)

        count = copy_documents(
            folder,
            versions
        )

        print(
            "Cleared versions verified:",
            count
        )

        print(
            "Rejected files excluded:",
            len(versions) - count
        )

        # Encrypt archive contents and filenames
        # Then verify the encrypted archive
        for args in (

            [
                "a",
                "-t7z",
                "-mhe=on",
                "-p",
                name,
                "trms.dump",
                "private"
            ],

            [
                "t",
                name
            ]
        ):

            subprocess.run(
                [
                    ZIP,
                    "-sccUTF-8",
                    *args
                ],
                cwd=folder,
                input=(password + "\n").encode("ascii"),
                stdout=subprocess.DEVNULL,
                check=True
            )

        # Publish only a successfully tested archive
        (folder / name).rename(final)

    # Temporary staging files are removed automatically
    print(
        "Encrypted archive test passed:",
        name
    )

    print(
        "Archive SHA-256:",
        digest(final)
    )


if __name__ == "__main__":
    main()