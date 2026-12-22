from unittest.mock import patch

from django.contrib.auth.models import Group
from django.db import IntegrityError
from django.test import Client, TestCase
from django.urls import reverse

from tenders.models import TenderCategory

from .models import User, StaffDevice
from .models import RoleChangeRequest as Change
from .roles import Role


class AdministrationTests(TestCase):

    def setUp(self):

        self.url = reverse("administration")

        for role in Role.values:

            Group.objects.create(name=role)

        self.first = self.staff(
            "first",
            Role.ADMIN
        )

        self.second = self.staff(
            "second",
            Role.ADMIN
        )

        self.target = User.objects.create(
            email="trainee@example.test"
        )

        StaffDevice.objects.create(
            user=self.target,
            encrypted_secret=b"fixture"
        )

    def staff(self, name, role):

        user = User.objects.create(
            email=f"{name}@example.test"
        )

        user.groups.add(
            Group.objects.get(name=role)
        )

        StaffDevice.objects.create(
            user=user,
            encrypted_secret=b"fixture"
        )

        client = Client()

        client.force_login(user)

        session = client.session

        session["staff_roles"] = [role]

        session.save()

        return client

    def test_dual_approval(self):

        data = {
            "op": "request",
            "email": self.target.email,
            "action": "grant",
            "role": Role.EVALUATOR,
            "reason": "Evaluation duty"
        }

        self.first.post(self.url, data)

        change = Change.objects.get()

        vote = {
            "op": "review",
            "id": change.pk,
            "decision": "approved"
        }

        # Prevent self-approval
        self.assertEqual(
            self.first.post(
                self.url,
                vote
            ).status_code,
            403
        )

        self.assertFalse(
            self.target.groups.exists()
        )

        # Allow independent approval
        self.assertRedirects(
            self.second.post(
                self.url,
                vote
            ),
            self.url
        )

        self.assertTrue(
            self.target.groups.filter(
                name=Role.EVALUATOR
            ).exists()
        )

        # Prevent duplicate execution
        self.second.post(self.url, vote)

        self.target.refresh_from_db()

        self.assertEqual(
            self.target.access_version,
            1
        )

    def test_category_rollback(self):

        data = {
            "op": "create",
            "name": "IT Services"
        }

        officer = self.staff(
            "officer",
            Role.PROCUREMENT
        )

        # Prevent unauthorized administration
        self.assertEqual(
            officer.post(
                self.url,
                data
            ).status_code,
            403
        )

        # Simulate required audit logging failure
        with patch(
            "accounts.administration.record",
            side_effect=IntegrityError
        ):

            self.first.post(self.url, data)

        # Verify transaction rollback
        self.assertFalse(
            TenderCategory.objects.exists()
        )

        # Verify normal category creation
        self.assertRedirects(
            self.first.post(
                self.url,
                data
            ),
            self.url
        )

        self.assertEqual(
            TenderCategory.objects.count(),
            1
        )