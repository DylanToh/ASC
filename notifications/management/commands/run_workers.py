from concurrent.futures import (
    FIRST_EXCEPTION,
    ThreadPoolExecutor,
    wait
)

from threading import Event

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import OperationalError, connections


class Command(BaseCommand):

    help = "Run the local TRMS document and email workers."

    def add_arguments(self, parser):

        parser.add_argument(
            "--once",
            action="store_true"
        )

    def run_queue(self, name, limit, stop, once):

        while not stop.is_set():

            try:

                call_command(
                    name,
                    limit=limit
                )

            except (CommandError, OperationalError) as exc:

                if once:
                    raise

                self.stderr.write(
                    f"{name}: {type(exc).__name__}"
                )

            finally:

                # Release worker database connections
                connections.close_all()

            # Wait before processing the next batch
            if once or stop.wait(10):
                return

    def handle(self, *args, **options):

        # Restrict development email delivery
        if (
            settings.EMAIL_HOST,
            settings.EMAIL_PORT
        ) != ("127.0.0.1", 1025):

            raise CommandError(
                "Local workers require Mailpit on 127.0.0.1:1025."
            )

        stop = Event()

        once = options["once"]

        self.stdout.write(
            "Starting document and email workers."
        )

        # Run both workers independently
        with ThreadPoolExecutor(max_workers=2) as pool:

            tasks = [

                pool.submit(
                    self.run_queue,
                    name,
                    limit,
                    stop,
                    once
                )

                for name, limit in [
                    ("inspect_documents", 2),
                    ("send_notifications", 10),
                ]
            ]

            try:

                while True:

                    done, pending = wait(
                        tasks,
                        timeout=0.5,
                        return_when=FIRST_EXCEPTION
                    )

                    for task in done:
                        task.result()

                    if not pending:
                        break

            except KeyboardInterrupt:

                self.stdout.write(
                    "Finishing active jobs."
                )

            finally:

                stop.set()


