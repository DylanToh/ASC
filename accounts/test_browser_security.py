from secrets import token_urlsafe
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.auth.models import Group
from django.core import mail
from django.core.cache import cache

from django.test import (
    Client,
    TestCase,
    override_settings
)

from django.urls import reverse

from notifications.management.commands.send_notifications import (
    deliver_one
)

from .models import User
from .roles import Role


class BrowserSecurityTests(TestCase):

    def test_headers(self):

        # Verify security headers across public pages
        for url in (
            "/",
            "/staff/",
            "/register/",
            "/recover/"
        ):

            with self.subTest(url=url):

                response = self.client.get(url)

                self.assertEqual(
                    response.status_code,
                    200
                )

                self.assertEqual(
                    response["X-Frame-Options"],
                    "DENY"
                )

                self.assertEqual(
                    response["X-Content-Type-Options"],
                    "nosniff"
                )

                self.assertEqual(
                    response["Referrer-Policy"],
                    "same-origin"
                )

                self.assertEqual(
                    response["Cross-Origin-Opener-Policy"],
                    "same-origin"
                )

                self.assertEqual(
                    response["Cross-Origin-Resource-Policy"],
                    "same-origin"
                )

                self.assertIn(
                    "camera=()",
                    response["Permissions-Policy"]
                )

                self.assertIn(
                    "no-store",
                    response["Cache-Control"]
                )

    def test_csp(self):

        response = self.client.get(
            reverse(
                "reset_confirm",
                args=[1]
            )
        )

        policy = response["Content-Security-Policy"]

        rules = policy.split("; ")

        # Verify mandatory policy directives
        for rule in (
            "default-src 'none'",
            "script-src 'self'",
            "form-action 'self'",
            "frame-ancestors 'none'",
            "base-uri 'none'",
            "object-src 'none'"
        ):

            self.assertIn(
                rule,
                rules
            )

        # Reject unsafe script execution policies
        self.assertNotIn(
            "unsafe-inline",
            policy
        )

        self.assertNotIn(
            "unsafe-eval",
            policy
        )

        # Verify local recovery script compatibility
        self.assertContains(
            response,
            "/static/accounts/recovery.js"
        )

        # Verify Bootstrap source compatibility
        css = (
            "https://cdn.jsdelivr.net/npm/"
            "bootstrap@5.3.9/dist/css/bootstrap.min.css"
        )

        self.assertContains(
            response,
            css
        )

        self.assertIn(
            css,
            policy
        )

    def test_forbidden_page(self):

        # Verify protection on denied requests
        response = self.client.get(
            reverse("audit_dashboard")
        )

        self.assertEqual(
            response.status_code,
            403
        )

        self.assertIn(
            "frame-ancestors 'none'",
            response["Content-Security-Policy"]
        )

        self.assertIn(
            "no-store",
            response["Cache-Control"]
        )

    def test_local_http(self):

        # Local development remains accessible
        response = self.client.get("/")

        self.assertEqual(
            response.status_code,
            200
        )

        self.assertNotIn(
            "Strict-Transport-Security",
            response
        )

    @override_settings(
        SECURE_SSL_REDIRECT=True,
        SECURE_HSTS_SECONDS=3600
    )
    def test_https_redirect(self):

        # Simulate production HTTP request
        response = self.client.get("/staff/")

        self.assertEqual(
            response.status_code,
            301
        )

        self.assertEqual(
            response["Location"],
            "https://testserver/staff/"
        )

        self.assertNotIn(
            "Strict-Transport-Security",
            response
        )

        # Simulate secure HTTPS request
        secure = self.client.get(
            "/staff/",
            secure=True
        )

        self.assertEqual(
            secure.status_code,
            200
        )

        self.assertEqual(
            secure["Strict-Transport-Security"],
            "max-age=3600"
        )

    @override_settings(
        SESSION_COOKIE_SECURE=True,
        CSRF_COOKIE_SECURE=True
    )
    def test_secure_cookies(self):

        user = User.objects.create(
            email="member@example.test"
        )

        user.groups.add(
            Group.objects.create(
                name=Role.COMPANY
            )
        )

        self.client.force_login(user)

        response = self.client.get(
            reverse("account"),
            secure=True
        )

        session = response.cookies[
            settings.SESSION_COOKIE_NAME
        ]

        self.assertTrue(
            session["secure"]
        )

        self.assertTrue(
            session["httponly"]
        )

        self.assertEqual(
            session["samesite"],
            "Lax"
        )

        self.assertTrue(
            response.cookies[
                settings.CSRF_COOKIE_NAME
            ]["secure"]
        )

    def test_recovery_origin(self):

        # Regression test for recovery CSRF protection
        cache.clear()

        self.addCleanup(cache.clear)

        user = User.objects.create_user(
            "reset@example.test",
            token_urlsafe(24)
        )

        user.groups.add(
            Group.objects.create(
                name=Role.COMPANY
            )
        )

        browser = Client(
            enforce_csrf_checks=True
        )

        url = reverse("reset_request")

        origin = "http://testserver"

        def post(path, data, source):

            token = browser.cookies[
                settings.CSRF_COOKIE_NAME
            ].value

            return browser.post(
                path,
                data,
                HTTP_ORIGIN=source,
                HTTP_X_CSRFTOKEN=token
            )

        self.assertEqual(
            browser.get(url)["Referrer-Policy"],
            "same-origin"
        )

        data = {
            "email": user.email
        }

        # Reject invalid request origin
        self.assertEqual(
            post(url, data, "null").status_code,
            403
        )

        # Accept legitimate same-origin requests
        self.assertEqual(
            post(url, data, origin).status_code,
            200
        )

        self.assertEqual(
            deliver_one().status,
            "sent"
        )

        link = urlsplit(
            mail.outbox[0].body.splitlines()[2]
        )

        self.assertEqual(
            browser.get(
                link.path
            )["Referrer-Policy"],
            "same-origin"
        )

        password = token_urlsafe(24)

        data = {
            "token": link.fragment,
            "new_password1": password,
            "new_password2": password
        }

        # Reject invalid confirmation origin
        self.assertEqual(
            post(
                link.path,
                data,
                "null"
            ).status_code,
            403
        )

        # Accept legitimate password confirmation
        self.assertRedirects(
            post(
                link.path,
                data,
                origin
            ),
            reverse("reset_done")
        )

        user.refresh_from_db()

        self.assertTrue(
            user.check_password(password)
        )