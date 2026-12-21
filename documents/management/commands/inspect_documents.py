from collections import Counter

from django.core.management.base import BaseCommand, CommandError

from documents.inspection import inspect_version
from documents.models import DocumentVersion


class Command(BaseCommand):

    help = "Inspect one batch of quarantined document versions."

    def add_arguments(self, parser):

        parser.add_argument(
            "--limit",
            type=int,
            default=10
        )

        parser.add_argument(
            "--retry-errors",
            action="store_true",
            help="Inspect only versions with a previous scan error.",
        )

    def handle(self, *args, **options):

        limit = options["limit"]

        # Restrict batch size
        if not 1 <= limit <= 100:
            raise CommandError(
                "--limit must be between 1 and 100."
            )

        status = DocumentVersion.Status
        retry = options["retry_errors"]

        state = status.ERROR if retry else status.PENDING

        # Retrieve documents awaiting inspection
        ids = list(
            DocumentVersion.objects.filter(status=state)
            .order_by(
                "inspected_at" if retry else "uploaded_at",
                "pk"
            )
            .values_list("pk", flat=True)[:limit]
        )

        counts = Counter()

        # Inspect each document
        for version_id in ids:

            result = inspect_version(
                version_id,
                retry=retry
            )

            counts[result] += 1

            self.stdout.write(
                f"Version {version_id} -> {result}"
            )

        # Display inspection summary
        self.stdout.write(
            f"Selected {len(ids)} | "
            f"Clean {counts[status.CLEAN]} | "
            f"Rejected {counts[status.REJECTED]} | "
            f"Errors {counts[status.ERROR]}"
        )

        if counts[status.ERROR]:
            raise CommandError(
                "Some documents could not be inspected."
            )