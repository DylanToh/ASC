import re
import subprocess
import sys
from getpass import getpass
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import psycopg
from backup import OUT, PG, ZIP, digest
from psycopg import sql

# =========================================
# Recovery validation
# =========================================

def require(ok, message):

    if not ok:
        raise ValueError(message)


# =========================================
# Restored database verification
# =========================================

def verify(db, folder):

    # Restrict verification to read-only operations
    db.execute(
        "SET TRANSACTION READ ONLY"
    )

    # Retrieve cleared document versions
    rows = db.execute("""
        SELECT
            id,
            storage_key,
            size_bytes,
            sha256,
            document_id,
            inspected_at
        FROM trms.documents_documentversion
        WHERE status = 'clean'
        ORDER BY id
    """).fetchall()

    private = folder / "private"

    require(
        private.is_dir()
        and private.resolve() == private,
        "Invalid private folder"
    )

    # Detect missing or unexpected files
    require(
        {p.name for p in private.iterdir()}
        == {r[1].hex for r in rows},
        "Missing or extra document files"
    )

    checked = {}

    # Verify every restored document version
    for pk, key, size, expected, doc, inspected in rows:

        path = private / key.hex

        require(
            inspected
            and path.is_file()
            and path.resolve() == path
            and 0 < size <= 10 * 1024**2
            and path.stat().st_size == size
            and digest(path) == expected,
            f"Invalid document version {pk}"
        )

        checked[pk] = (
            str(doc),
            expected
        )

        print(
            f"Version {pk}: size and SHA-256 OK"
        )

    # Expected document count for this recovery exercise
    require(
        len(checked) == 7,
        "Expected seven cleared versions for this exercise"
    )

    # Verify active sessions were excluded
    require(
        db.execute(
            "SELECT count(*) FROM trms.django_session"
        ).fetchone()[0] == 0,
        "Unexpected restored sessions"
    )

    # Verify the original awarded tender
    award = db.execute("""
        SELECT
            e.id,
            e.document_versions,
            s.amount

        FROM trms.tenders_tendersubmission s

        JOIN trms.tenders_tender t
            ON t.id = s.tender_id

        JOIN trms.companies_company c
            ON c.id = s.company_id

        JOIN trms.evaluations_evaluation e
            ON e.submission_id = s.id

        WHERE t.reference = 'TRMS-2026-IT-001'

          AND c.name = 'Nexus Digital Solutions Sdn Bhd'

          AND s.amount = 85000

          AND s.status = 'awarded'

          AND e.finalized_at IS NOT NULL

    """).fetchone()

    require(
        award,
        "Expected finalized Nexus award missing"
    )

    evaluation, versions, amount = award

    # Verify the original evaluation document references
    require(
        versions and all(
            checked.get(pk) == (doc, sha)
            for doc, (pk, sha) in versions.items()
        ),
        "Evaluation version mismatch"
    )

    # Verify approval decisions and associated audit events
    approvals = db.execute("""
        SELECT
            s.level,
            a.action

        FROM trms.approvals_approvalstage s

        JOIN trms.approvals_approvaldecision d
            ON d.stage_id = s.id

        JOIN trms.audit_auditevent a
            ON a.resource_id = d.id

            AND a.resource =
                'approvals.approvaldecision'

            AND a.actor_id = s.approver_id

        WHERE s.evaluation_id = %s

          AND d.outcome = 'approve'

        ORDER BY s.level

    """, (evaluation,)).fetchall()

    require(
        approvals == [
            (i, f"approval.{i}.approve")
            for i in (1, 2, 3)
        ],
        "Approval audit trail mismatch"
    )

    # Display verified business records
    print(
        f"TRMS-2026-IT-001 | Nexus | "
        f"Awarded | RM {amount:,.2f}"
    )

    print(
        "Evaluation document references verified:",
        len(versions)
    )

    print(
        "Approval audit events matched: 3 "
        "| Restored sessions: 0"
    )

    print(
        "Total audit events:",
        db.execute(
            "SELECT count(*) FROM trms.audit_auditevent"
        ).fetchone()[0]
    )


# =========================================
# Isolated PostgreSQL recovery
# =========================================

def rehearse(folder):

    # Generate a unique recovery database name
    name = "trms_drill_" + uuid4().hex

    ident = sql.Identifier(name)

    host = {
        "host": "127.0.0.1",
        "port": 5432,
        "connect_timeout": 10,
    }

    # Connect to PostgreSQL maintenance database
    with psycopg.connect(
        **host,
        dbname="postgres",
        user="postgres",
        password=getpass(
            "Postgres admin password: "
        ),
        autocommit=True
    ) as admin:

        # Create an isolated database
        admin.execute(
            sql.SQL(
                "CREATE DATABASE {} "
                "OWNER trms_migrator "
                "TEMPLATE template0 "
                "ALLOW_CONNECTIONS false"
            ).format(ident)
        )

        print(
            "Created temporary database:",
            name
        )

        # Record the database identity
        oid_query = (
            "SELECT oid FROM pg_database "
            "WHERE datname = %s"
        )

        oid = admin.execute(
            oid_query,
            (name,)
        ).fetchone()

        try:

            # Remove public database access
            admin.execute(
                sql.SQL(
                    "REVOKE ALL ON DATABASE {} "
                    "FROM PUBLIC"
                ).format(ident)
            )

            # Enable restricted recovery connections
            admin.execute(
                sql.SQL(
                    "ALTER DATABASE {} "
                    "ALLOW_CONNECTIONS true"
                ).format(ident)
            )

            print(
                "Enter the migration password for pg_restore."
            )

            # Restore into the temporary database only
            subprocess.run(
                [
                    PG / "pg_restore.exe",
                    "-h", "127.0.0.1",
                    "-p", "5432",
                    "-U", "trms_migrator",
                    "-W",
                    "-d", name,
                    "--no-owner",
                    "--no-privileges",
                    "--single-transaction",
                    folder / "trms.dump"
                ],
                check=True
            )

            # Verify restored data
            with psycopg.connect(
                **host,
                dbname=name,
                user="trms_migrator",
                password=getpass(
                    "Migration password again: "
                )
            ) as db:

                verify(
                    db,
                    folder
                )

        finally:

            # Confirm temporary database identity
            require(
                oid and admin.execute(
                    oid_query,
                    (name,)
                ).fetchone() == oid,
                "Database identity changed. Cleanup stopped."
            )

            # Remove only this temporary recovery database
            admin.execute(
                sql.SQL(
                    "DROP DATABASE {}"
                ).format(ident)
            )

            print(
                "Temporary database removed."
            )


# =========================================
# Encrypted archive recovery
# =========================================

def main(filename, expected):

    # Restrict accepted backup filenames
    require(
        re.fullmatch(
            r"TRMS-\d{8}-\d{6}-\d{6}\.7z",
            filename
        ),
        "Invalid name"
    )

    archive = OUT / filename

    # Verify the archive before extraction
    require(
        archive.resolve(strict=True) == archive
        and digest(archive) == expected.lower(),
        "Archive path or SHA-256 mismatch"
    )

    print(
        "Archive SHA-256 verified."
    )

    # Use isolated temporary storage
    with TemporaryDirectory(dir=OUT) as tmp:

        folder = Path(tmp)

        # Decrypt the trusted backup archive
        subprocess.run(
            [
                ZIP,
                "x",
                "-sccUTF-8",
                archive
            ],
            cwd=folder,
            input=(
                getpass("Archive passphrase: ") + "\n"
            ).encode("ascii"),
            stdout=subprocess.DEVNULL,
            check=True
        )

        dump = folder / "trms.dump"

        require(
            dump.is_file()
            and dump.resolve() == dump,
            "Invalid database dump"
        )

        rehearse(folder)

    print(
        "Recovery exercise passed. "
        "Temporary files removed."
    )


if __name__ == "__main__":
    main(*sys.argv[1:])