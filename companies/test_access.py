from django.contrib.auth.models import Group
from django.core.cache import cache
from django.test import Client, TestCase
from django.urls import reverse

from accounts.models import StaffDevice, User
from accounts.roles import Role

from .models import AccessRequest, Company


class AccessTests(TestCase):

    def setUp(self):

        cache.clear()

        group = Group.objects.create(
            name=Role.COMPANY
        )

        self.owner = User.objects.create(
            email="owner@example.test"
        )

        self.person = User.objects.create(
            email="rep@example.test"
        )

        self.owner.groups.add(group)
        self.person.groups.add(group)

        self.company = Company.objects.create(
            name="Nexus",
            ssm_number="DEMO-002",
            status="approved",
            registered_by=self.owner,
            email=self.owner.email,
            phone="0123456789",
            address="Cyberjaya",
        )

        self.company.representatives.create(
            user=self.owner
        )

        self.url = reverse(
            "workspace",
            args=[self.company.pk]
        )

        self.rep = Client()

        self.rep.force_login(self.person)

        self.client.force_login(self.owner)

    def test_grant_and_revoke(self):

        # Request representative access
        self.rep.post(
            reverse("apply"),
            {"ssm": "DEMO-002"}
        )

        item = AccessRequest.objects.get()

        payload = {
            "action": "endorse",
            "id": item.pk
        }

        # Prevent self-endorsement
        self.assertEqual(
            self.rep.post(
                self.url,
                payload
            ).status_code,
            403
        )

        # Original registrant endorses request
        self.client.post(self.url, payload)

        # Endorsement alone must not grant access
        self.assertEqual(
            self.rep.get(self.url).status_code,
            403
        )

        # Prevent company users from approving requests
        self.assertEqual(
            self.client.get(
                reverse("access_reviews")
            ).status_code,
            403
        )

        officer = User.objects.create(
            email="officer@example.test"
        )

        officer.groups.add(
            Group.objects.create(
                name=Role.PROCUREMENT
            )
        )

        StaffDevice.objects.create(
            user=officer,
            encrypted_secret=b"fixture"
        )

        staff = Client()

        staff.force_login(officer)

        session = staff.session

        session["staff_roles"] = [
            Role.PROCUREMENT
        ]

        session.save()

        # Independent officer approval
        staff.post(
            reverse("access_reviews"),
            {
                "id": item.pk,
                "action": "approve"
            }
        )

        self.assertContains(
            self.rep.get(self.url),
            "Nexus"
        )

        # Revoke membership during an active session
        member = self.company.representatives.get(
            user=self.person
        )

        self.client.post(
            self.url,
            {
                "id": member.pk,
                "action": "revoke"
            }
        )

        # Verify immediate access denial
        self.assertEqual(
            self.rep.get(self.url).status_code,
            403
        )

    def test_profile_scope(self):

        data = {
            "action": "save",
            "phone": "0199999999",
            "email": "office@example.test",
            "address": "Kuala Lumpur",
            "status": "rejected",
            "ssm_number": "OTHER",

            "revision": self.client.get(
                self.url
            ).context["revision"],
        }

        # Prevent unauthorized profile changes
        self.assertEqual(
            self.rep.post(
                self.url,
                data
            ).status_code,
            403
        )

        # Allow authorized contact updates
        self.client.post(self.url, data)

        self.company.refresh_from_db()

        self.assertEqual(
            self.company.phone,
            "0199999999"
        )

        # Protected attributes remain unchanged
        self.assertEqual(
            self.company.status,
            "approved"
        )

        self.assertEqual(
            self.company.ssm_number,
            "DEMO-002"
        )