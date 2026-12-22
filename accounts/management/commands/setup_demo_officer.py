from getpass import getpass

import pyotp

from django.conf import settings
from django.contrib.auth.models import Group
from django.core.management.base import BaseCommand, CommandError
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from accounts.models import StaffDevice, User
from accounts.roles import Role
from accounts.staff import cipher

from audit.services import record


class Command(BaseCommand):

    help = "Enroll a local TRMS demo account with MFA."

    def add_arguments(self, parser):

        parser.add_argument(
            "--account",
            default="procurement",
            choices=[
                "procurement",
                "admin1",
                "admin2",
                "evaluator",
                "committee1",
                "committee2",
                "committee3"
            ]
        )

    def handle(self, *args, **options):

        account = options["account"]

        email = f"{account}@example.test"

        if (
            not settings.DEBUG
            or User.objects.filter(email=email).exists()
        ):

            raise CommandError(
                "Requires DEBUG and an unused demo email."
            )

        key = cipher()

        password = getpass(
            "New officer password (12-128 characters): "
        )

        if (
            not 12 <= len(password) <= 128
            or password != getpass("Confirm password: ")
        ):

            raise CommandError(
                "Check password length and confirmation."
            )

        # Generate a unique authenticator secret
        secret = pyotp.random_base32()

        self.stdout.write(
            f"Private setup key for {email}: {secret}"
        )

        token = pyotp.TOTP(secret)

        code = getpass(
            "Current authenticator code: "
        ).strip()

        now = timezone.now()

        # Verify device enrollment
        if not token.verify(
            code,
            for_time=now
        ):

            raise CommandError(
                "Invalid code. Remove the entry and start again."
            )

        with transaction.atomic():

            try:

                user = User.objects.create_user(
                    email,
                    password
                )

            except ValidationError as exc:

                raise CommandError(
                    " ".join(exc.messages)
                ) from exc

            # Initial development account provisioning
            role = {
                "procurement": Role.PROCUREMENT,
                "admin1": Role.ADMIN,
                "admin2": Role.ADMIN,
            }.get(account)

            if role:

                user.groups.add(
                    Group.objects.get(
                        name=role
                    )
                )

            # Encrypt and store the MFA secret
            StaffDevice.objects.create(
                user=user,
                encrypted_secret=key.encrypt(
                    secret.encode()
                ),
                last_step=token.timecode(now),
            )

            record(
                None,
                "demo.officer.enrolled",
                user
            )

        self.stdout.write(
            "Enrolled. Wait for the next code to sign in."
        )