import json
import os
import shutil
import socket
import subprocess
import sys
import time

from tempfile import TemporaryDirectory
from urllib.request import ProxyHandler, build_opener

from django.test import (
    TransactionTestCase,
    override_settings
)

from django.utils import timezone

from audit.models import AuditEvent

from tenders import tests as tender_tests
from tenders.models import TenderSubmission

from .management.commands.send_notifications import (
    deliver_one
)

from .models import EmailJob


# =========================================
# Isolated SMTP test configuration
# =========================================

@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.smtp.EmailBackend",
    EMAIL_HOST="127.0.0.1",
    EMAIL_HOST_USER="",
    EMAIL_HOST_PASSWORD="",
    EMAIL_USE_TLS=False,
    EMAIL_USE_SSL=False,
    EMAIL_TIMEOUT=5,
    DEFAULT_FROM_EMAIL="no-reply@trms.test",
)
class T08(TransactionTestCase):

    # Reuse existing fictional tender fixtures
    setUp = tender_tests.TenderTests.setUp

    def test_duplicate_and_retry(self):

        # Locate the installed Mailpit executable
        exe = shutil.which("mailpit.exe")

        self.assertTrue(
            exe,
            "Run Get-Command mailpit.exe in PowerShell"
        )

        # Execute the existing duplicate submission test
        tender_tests.TenderTests.test_duplicate_submission(
            self
        )

        bid = TenderSubmission.objects.get()

        event = AuditEvent.objects.get(
            action="bid.submitted"
        )

        job = EmailJob.objects.get(
            event=event
        )

        # Verify original business transaction
        self.assertEqual(
            event.resource_id,
            bid.pk
        )

        self.assertEqual(
            job.recipient_id,
            self.user.pk
        )

        self.assertEqual(
            self.user.email,
            "buyer@example.test"
        )

        self.assertIsNotNone(
            bid.submitted_at
        )

        print(
            "\nDuplicate request: 1 submitted bid "
            "| 1 submission event | 1 job"
        )

        # =========================================
        # Simulate unavailable SMTP service
        # =========================================

        with socket.socket() as smtp, socket.socket() as ui:

            # Reserve unused local ports
            smtp.bind(("127.0.0.1", 0))

            ui.bind(("127.0.0.1", 0))

            port = smtp.getsockname()[1]

            web = ui.getsockname()[1]

            with self.settings(EMAIL_PORT=port):

                start = timezone.now()

                # Attempt delivery while SMTP is offline
                first = deliver_one()

                self.assertEqual(
                    (
                        first.pk,
                        first.status,
                        first.attempts
                    ),
                    (
                        job.pk,
                        "pending",
                        1
                    )
                )

                self.assertIn(
                    first.last_error,
                    (
                        "ConnectionRefusedError",
                        "TimeoutError"
                    )
                )

                # Verify scheduled retry interval
                self.assertGreaterEqual(
                    (
                        first.next_attempt - start
                    ).total_seconds(),
                    60
                )

                # Prevent immediate duplicate delivery
                self.assertIsNone(
                    deliver_one()
                )

                print(
                    f"Attempt 1: {first.last_error} "
                    "| pending | early retry blocked",
                    flush=True
                )

        # =========================================
        # Restore isolated SMTP service
        # =========================================

        with TemporaryDirectory() as tmp:

            # Restrict environment variables
            env = {
                k: v
                for k, v in os.environ.items()
                if k.upper() in {
                    "SYSTEMROOT",
                    "TEMP",
                    "TMP",
                    "WINDIR",
                    "LOCALAPPDATA",
                    "USERPROFILE",
                    "APPDATA"
                }
            }

            # Start a temporary Mailpit instance
            proc = subprocess.Popen(
                [
                    exe,
                    "--smtp", f"127.0.0.1:{port}",
                    "--listen", f"127.0.0.1:{web}",
                    "--database", "t08.db",
                    "--disable-version-check",
                    "--smtp-disable-rdns",
                    "--label", "TRMS T08"
                ],
                env=env,
                cwd=tmp,
                creationflags=subprocess.CREATE_NO_WINDOW
            )

            try:

                url = f"http://127.0.0.1:{web}"

                local = build_opener(
                    ProxyHandler({})
                )

                # Retrieve messages from temporary Mailpit
                def inbox():

                    self.assertIsNone(
                        proc.poll(),
                        "Temporary Mailpit stopped"
                    )

                    with local.open(
                        url + "/api/v1/messages",
                        timeout=3
                    ) as response:

                        return json.load(response)

                # Confirm Mailpit is ready
                for _ in range(30):

                    try:

                        self.assertEqual(
                            inbox()["total"],
                            0
                        )

                        break

                    except OSError:

                        time.sleep(0.2)

                else:

                    self.fail(
                        "Mailpit did not start"
                    )

                print(
                    "Mailpit online. "
                    "Waiting for the scheduled retry...",
                    flush=True
                )

                # Wait for the actual retry interval
                delay = (
                    first.next_attempt - timezone.now()
                ).total_seconds()

                time.sleep(
                    max(0, delay) + 0.2
                )

                # =========================================
                # Retry using the original notification job
                # =========================================

                with self.settings(EMAIL_PORT=port):

                    self.assertIsNone(
                        proc.poll()
                    )

                    sent = deliver_one()

                    self.assertEqual(
                        (
                            sent.pk,
                            sent.status,
                            sent.attempts
                        ),
                        (
                            job.pk,
                            "sent",
                            2
                        )
                    )

                    self.assertIsNotNone(
                        sent.sent_at
                    )

                    self.assertEqual(
                        sent.last_error,
                        ""
                    )

                    # Prevent repeated notification delivery
                    self.assertIsNone(
                        deliver_one()
                    )

                # =========================================
                # Verify actual Mailpit delivery
                # =========================================

                data = inbox()

                self.assertEqual(
                    data["total"],
                    1
                )

                message = data["messages"][0]

                self.assertEqual(
                    message["To"][0]["Address"],
                    self.user.email
                )

                self.assertEqual(
                    message["Subject"],
                    "TRMS account update"
                )

                # Verify submission was not repeated
                self.assertEqual(
                    TenderSubmission.objects.get().submitted_at,
                    bid.submitted_at
                )

                # Verify original audit event is retained
                self.assertEqual(
                    AuditEvent.objects.get(
                        action="bid.submitted"
                    ).pk,
                    event.pk
                )

                # Verify original email job is retained
                self.assertEqual(
                    EmailJob.objects.get().pk,
                    job.pk
                )

                print(
                    "Attempt 2: sent "
                    "| 1 Mailpit message "
                    "| original bid and job retained"
                )

                # Pause for screenshot evidence
                if sys.stdin.isatty():

                    input(
                        f"Capture {url} "
                        "then press Enter to finish: "
                    )

            finally:

                # Stop only the temporary Mailpit instance
                if proc.poll() is None:

                    proc.terminate()

                proc.wait(timeout=10)