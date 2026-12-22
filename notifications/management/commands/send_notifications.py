from datetime import timedelta
from smtplib import SMTPException

from django.core.exceptions import ValidationError
from django.core.mail import EmailMessage
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email
from django.db import transaction
from django.utils import timezone

from notifications.models import EmailJob

from accounts.recovery import reset_body, usable



@transaction.atomic(durable=True)
def deliver_one():

    status = EmailJob.Status

    # Lock one available notification
    job = (
        EmailJob.objects.select_for_update(
            skip_locked=True
        )
        .filter(
            status=status.PENDING,
            next_attempt__lte=timezone.now()
        )
        .order_by(
            "next_attempt",
            "pk"
        )
        .first()
    )

    if job is None:
        return None

    user = job.recipient

    # Prevent expired or outdated recovery emails
    if (
        job.reset_version is not None
        and not usable(job, user)
    ):

        job.status = status.SKIPPED

        job.last_error = (
            "Recovery request no longer valid"
        )

    # Prevent delivery to inactive accounts
    elif not user.is_active:

        job.status = status.SKIPPED

        job.last_error = "Inactive account"

    else:

        job.attempts += 1

        try:

            validate_email(user.email)

            # Generate password recovery email
            if job.reset_version is not None:

                subject = "Reset your TRMS password"

                body = reset_body(
                    job,
                    user
                )

            else:

                # Preserve restricted business notifications
                subject = "TRMS account update"

                body = (
                    "An update is available. "
                    "Sign in to TRMS to review it."
                )

            message = EmailMessage(
                subject=subject,
                body=body,
                to=[user.email],
                headers={
                    "Message-ID": f"<trms-{job.pk}@trms.test>"
                },
            )

            if message.send(fail_silently=False) != 1:
                raise SMTPException(
                    "Message was not accepted."
                )

        except (
            ValidationError,
            ValueError,
            OSError,
            SMTPException
        ) as exc:

            # Store only the exception category
            job.last_error = type(exc).__name__

            if job.attempts >= 5:

                job.status = status.FAILED

            else:

                job.next_attempt = (
                    timezone.now()
                    + timedelta(
                        minutes=2 ** (job.attempts - 1)
                    )
                )

        else:

            job.status = status.SENT
            job.sent_at = timezone.now()
            job.last_error = ""

    job.save(
        update_fields=[
            "status",
            "attempts",
            "next_attempt",
            "sent_at",
            "last_error"
        ]
    )

    return job



class Command(BaseCommand):

    help = "Send one batch of due TRMS email notifications."

    def add_arguments(self, parser):

        parser.add_argument(
            "--limit",
            type=int,
            default=20
        )

    def handle(self, *args, **options):

        limit = options["limit"]

        if not 1 <= limit <= 100:
            raise CommandError(
                "Choose a limit from 1 to 100."
            )

        failures = 0

        for _ in range(limit):

            job = deliver_one()

            if job is None:
                break

            self.stdout.write(
                f"Job {job.pk} | "
                f"{job.status} | "
                f"attempts {job.attempts}"
            )

            if job.status in (
                EmailJob.Status.PENDING,
                EmailJob.Status.FAILED
            ):
                failures += 1

        if failures:
            raise CommandError(
                f"{failures} email attempts failed. "
                "Check the queue."
            )