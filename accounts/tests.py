from secrets import token_urlsafe

from django.contrib.auth.models import Group
from django.core.cache import cache
from django.test import TestCase

from .models import User
from .roles import Role


class PortalTests(TestCase):

    def test_company_session(self):

        cache.delete("signin:127.0.0.1")

        password = token_urlsafe(24)

        user = User.objects.create_user(
            "demo@example.test",
            password
        )

        group = Group.objects.create(
            name=Role.COMPANY
        )

        user.groups.add(group)

        data = {
            "username": user.email,
            "password": password
        }

        # Verify successful authentication
        self.assertRedirects(
            self.client.post("/", data),
            "/account/"
        )

        # Verify authenticated account access
        self.assertContains(
            self.client.get("/account/"),
            user.email
        )

        # Simulate role revocation
        user.groups.remove(group)

        self.assertEqual(
            self.client.get("/account/").status_code,
            302
        )

        # Verify login rejection after revocation
        self.assertContains(
            self.client.post("/", data),
            "Sign-in failed"
        )

        self.assertNotIn(
            "_auth_user_id",
            self.client.session
        )