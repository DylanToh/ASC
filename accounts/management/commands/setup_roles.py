from django.contrib.auth.models import Group
from django.core.management.base import BaseCommand
from django.db import transaction

from accounts.roles import Role


class Command(BaseCommand):
    help = "Create missing TRMS role groups without changing memberships."

    @transaction.atomic
    def handle(self, *args, **options):
        for name in Role.values:
            _, created = Group.objects.get_or_create(name=name)

            status = "Created" if created else "Already exists"

            self.stdout.write(f"{status}: {name}")