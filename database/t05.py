import os
import time

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from getpass import getpass
from queue import Queue
from uuid import uuid4

import django
import psycopg

from psycopg import sql


# =========================================
# Test validation
# =========================================

def check(ok, message):

    if not ok:
        raise AssertionError(message)


# =========================================
# Isolated PostgreSQL test database
# =========================================

@contextmanager
def temporary_database():

    name = "trms_t05_" + uuid4().hex

    ident = sql.Identifier(name)

    lookup = (
        "SELECT oid FROM pg_database "
        "WHERE datname = %s"
    )

    with psycopg.connect(
        host="127.0.0.1",
        port=5432,
        dbname="postgres",
        user="postgres",
        password=getpass(
            "Postgres admin password: "
        ),
        autocommit=True,
        connect_timeout=10
    ) as admin:

        # Create a uniquely named test database
        admin.execute(
            sql.SQL(
                "CREATE DATABASE {} "
                "OWNER trms_migrator "
                "TEMPLATE template0 "
                "ALLOW_CONNECTIONS false"
            ).format(ident)
        )

        print(
            "Temporary database:",
            name
        )

        # Record database identity
        oid = admin.execute(
            lookup,
            (name,)
        ).fetchone()

        try:

            # Restrict public access
            admin.execute(
                sql.SQL(
                    "REVOKE ALL ON DATABASE {} "
                    "FROM PUBLIC"
                ).format(ident)
            )

            admin.execute(
                sql.SQL(
                    "ALTER DATABASE {} "
                    "ALLOW_CONNECTIONS true"
                ).format(ident)
            )

            yield name

        finally:

            # Verify database identity before cleanup
            check(
                oid and admin.execute(
                    lookup,
                    (name,)
                ).fetchone() == oid,
                "Database identity changed. Cleanup stopped."
            )

            # Remove the isolated test database
            admin.execute(
                sql.SQL(
                    "DROP DATABASE {}"
                ).format(ident)
            )

            print(
                "Temporary database removed."
            )


# =========================================
# Concurrent approval verification
# =========================================

def run_cases():

    from django.core.exceptions import (
        PermissionDenied,
        ValidationError
    )

    from django.db import (
        connection,
        connections,
        transaction
    )

    from django.test import Client

    from approvals.tests import ApprovalTests

    from approvals.models import ApprovalDecision

    from approvals.services import (
        assign_panel,
        decide
    )

    from audit.models import AuditEvent
    from notifications.models import EmailJob

    # Reuse existing fictional approval fixtures
    case = ApprovalTests("test_sequence")

    case.client = Client()

    def race(level, winner, rival):

        actor = case.members[level - 1]

        ref = case.bid.reference

        other = (
            "reject"
            if winner == "approve"
            else "approve"
        )

        ready = Queue()

        jobs = EmailJob.objects.count()

        # Independent competing database transaction
        def compete():

            try:

                with transaction.atomic():

                    with connection.cursor() as cur:

                        cur.execute(
                            "SELECT pg_backend_pid()"
                        )

                        ready.put(
                            cur.fetchone()[0]
                        )

                    # Attempt conflicting approval decision
                    decide(
                        rival,
                        ref,
                        level,
                        other,
                        "Conflicting decision"
                    )

            except (
                PermissionDenied,
                ValidationError
            ) as exc:

                return type(exc).__name__

            finally:

                connections.close_all()

            raise AssertionError(
                "Both decisions committed"
            )

        # Create a separate execution thread
        with ThreadPoolExecutor(
            max_workers=1
        ) as pool:

            # First transaction remains open
            with transaction.atomic():

                result = decide(
                    actor,
                    ref,
                    level,
                    winner,
                    "Review complete"
                )

                # Start the competing transaction
                future = pool.submit(compete)

                pid = ready.get(timeout=12)

                deadline = time.monotonic() + 8

                with connection.cursor() as cur:

                    while True:

                        # Inspect PostgreSQL lock ownership
                        cur.execute(
                            "SELECT pg_backend_pid(), "
                            "pg_blocking_pids(%s)",
                            [pid]
                        )

                        first, blockers = cur.fetchone()

                        # Confirm genuine lock contention
                        if first != pid and first in blockers:

                            print(
                                f"Level {level}: PID {pid} "
                                f"waited on PID {first}"
                            )

                            break

                        if future.done():

                            future.result()

                            raise AssertionError(
                                "No lock wait observed"
                            )

                        check(
                            time.monotonic() < deadline,
                            "Lock wait not observed"
                        )

                        time.sleep(0.05)

            # First transaction commits here
            # Competing transaction can now resume
            denied = future.result(timeout=25)

        # Verify exactly one committed decision
        decision = ApprovalDecision.objects.get(
            stage=result.stage
        )

        check(
            decision.pk == result.pk
            and decision.outcome == winner,
            "Wrong decision"
        )

        # Verify corresponding audit event
        events = AuditEvent.objects.filter(
            resource="approvals.approvaldecision",
            action__startswith=f"approval.{level}."
        )

        event = events.get()

        check(
            event.actor_id == actor.pk
            and event.resource_id == decision.pk
            and event.action == f"approval.{level}.{winner}",
            "Incorrect audit event"
        )

        # Verify exactly one notification was queued
        check(
            EmailJob.objects.count() == jobs + 1
            and EmailJob.objects.filter(
                event=event
            ).count() == 1,
            "Incorrect job count"
        )

        print(
            f"Level {level}: {winner} committed "
            f"| {other} blocked ({denied})"
        )

        print(
            "1 decision | 1 matching audit event "
            "| 1 queued notification"
        )

    try:

        # Prepare fictional tender and evaluation data
        case.setUp()

        # Assign three independent committee officers
        assign_panel(
            case.buyer,
            case.bid.reference,
            [m.pk for m in case.members]
        )

        # Scenario 1: competing committee officers
        race(
            1,
            "approve",
            case.members[1]
        )

        # Scenario 2: conflicting requests from one officer
        race(
            2,
            "reject",
            case.members[1]
        )

        # Scenario 3: prevent approval after rejection
        try:

            decide(
                case.members[2],
                case.bid.reference,
                3,
                "approve"
            )

        except ValidationError:

            pass

        else:

            raise AssertionError(
                "Level 3 proceeded after rejection"
            )

        # Verify final business state
        case.bid.refresh_from_db()

        check(
            case.bid.status == "rejected"
            and ApprovalDecision.objects.count() == 2,
            "Unexpected final state"
        )

        print(
            "Final status: rejected | Level 3 blocked"
        )

    finally:

        # Remove temporary document fixtures
        case.doCleanups()



# =========================================
# Django PostgreSQL test configuration
# =========================================

def main():

    os.environ["DJANGO_SETTINGS_MODULE"] = (
        "trms.test_settings"
    )

    from django.conf import settings

    with temporary_database() as name:

        # Configure the isolated PostgreSQL database
        settings.DATABASES = {
            "default": {

                "ENGINE": "django.db.backends.postgresql",

                "NAME": name,

                "HOST": "127.0.0.1",

                "PORT": "5432",

                "USER": "trms_migrator",

                "PASSWORD": getpass(
                    "Migration password: "
                ),

                "OPTIONS": {

                    "connect_timeout": 8,

                    "options": (
                        "-c search_path=trms "
                        "-c lock_timeout=15s "
                        "-c statement_timeout=20s"
                    )

                }

            }
        }

        django.setup()

        from django.core.management import call_command

        from django.db import (
            connection,
            connections
        )

        try:

            # Verify the active database
            with connection.cursor() as cur:

                cur.execute(
                    "SELECT current_database()"
                )

                check(
                    cur.fetchone()[0] == name,
                    "Wrong database"
                )

                # Create the application schema
                cur.execute(
                    "CREATE SCHEMA trms"
                )

            # Apply existing Django migrations
            call_command(
                "migrate",
                interactive=False,
                verbosity=0
            )

            # Execute concurrency scenarios
            run_cases()

        finally:

            # Close connections before database cleanup
            connections.close_all()

    print(
        "T05 PostgreSQL concurrency exercise passed."
    )


if __name__ == "__main__":
    main()