from unittest.mock import patch

from django.contrib.auth.models import Group
from django.db import IntegrityError
from django.test import Client, TestCase
from django.urls import reverse

from tenders.models import TenderCategory

from .models import User, StaffDevice
from .models import RoleChangeRequest as Change
from .roles import Role

from django.contrib.auth import SESSION_KEY

from audit.models import AuditEvent
from notifications.models import EmailJob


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



    def request_evaluator_change(self, action):

        # Submit an administrative access change
        response = self.first.post(
            self.url,
            {
                "op": "request",
                "email": self.target.email,
                "role": Role.EVALUATOR,
                "action": action,
                "reason": "Isolated security test",
            }
        )

        self.assertRedirects(
            response,
            self.url
        )

        return Change.objects.get(
            target=self.target,
            status="pending"
        )


    def test_t01_sessions_after_reactivation(self):

        # Assign the evaluation officer role
        self.target.groups.add(
            Group.objects.get(
                name=Role.EVALUATOR
            )
        )

        queue = reverse("evaluation_queue")

        # Simulate two authenticated browsers
        active, idle = Client(), Client()

        for browser in (active, idle):

            browser.force_login(self.target)

            session = browser.session

            session["staff_roles"] = [
                Role.EVALUATOR
            ]

            session.save()

            # Confirm initial authorized access
            self.assertEqual(
                browser.get(queue).status_code,
                200
            )

        version = self.target.access_version

        # Suspend and subsequently reactivate the account
        for action, expected in (
            ("disable", False),
            ("enable", True)
        ):

            item = self.request_evaluator_change(
                action
            )

            vote = {
                "op": "review",
                "id": item.pk,
                "decision": "approved"
            }

            # Independent administrator approval
            self.assertRedirects(
                self.second.post(
                    self.url,
                    vote
                ),
                self.url
            )

            self.target.refresh_from_db()

            self.assertEqual(
                self.target.is_active,
                expected
            )

            # Confirm session authorization version changes
            version += 1

            self.assertEqual(
                self.target.access_version,
                version
            )

            if not expected:

                # Reject active session after suspension
                self.assertEqual(
                    active.get(queue).status_code,
                    403
                )

                self.assertNotIn(
                    SESSION_KEY,
                    active.session
                )

        # Reject the old idle session after reactivation
        self.assertEqual(
            idle.get(queue).status_code,
            403
        )

        self.assertNotIn(
            SESSION_KEY,
            idle.session
        )



    def test_t06_requester_loses_admin_role(self):

        # Submit a valid permission request
        item = self.request_evaluator_change(
            "grant"
        )

        # Simulate removal of administrator privileges
        item.requester.groups.remove(
            Group.objects.get(
                name=Role.ADMIN
            )
        )

        vote = {
            "op": "review",
            "id": item.pk,
            "decision": "approved"
        }

        # Prevent approval of the outdated request
        self.assertEqual(
            self.second.post(
                self.url,
                vote
            ).status_code,
            403
        )

        item.refresh_from_db()

        # Permission request remains unapproved
        self.assertEqual(
            item.status,
            "pending"
        )

        self.assertIsNone(
            item.reviewer_id
        )

        # Verify no privileges were granted
        self.assertFalse(
            self.target.groups.exists()
        )

        # Prevent false approval audit records
        self.assertFalse(
            AuditEvent.objects.filter(
                action="role.approved"
            ).exists()
        )

        # Prevent incorrect notification creation
        self.assertFalse(
            EmailJob.objects.exists()
        )


    def test_t07_role_audit_rollback(self):

        # Submit a permission change request
        item = self.request_evaluator_change(
            "grant"
        )

        version = self.target.access_version

        vote = {
            "op": "review",
            "id": item.pk,
            "decision": "approved"
        }

        events = AuditEvent.objects.filter(
            resource=Change._meta.label_lower,
            resource_id=item.pk
        )

        # Simulate failure during audit creation
        with patch(
            "audit.services.AuditEvent.objects.create",
            side_effect=IntegrityError(
                "Audit write failed"
            )
        ) as write:

            self.second.post(
                self.url,
                vote
            )

            # Confirm audit creation was attempted
            write.assert_called_once()

            self.assertEqual(
                write.call_args.kwargs["action"],
                "role.approved"
            )

        # Reload database records after rollback
        item.refresh_from_db()

        self.target.refresh_from_db()

        # Verify approval rollback
        self.assertEqual(
            item.status,
            "pending"
        )

        self.assertIsNone(
            item.reviewer_id
        )

        self.assertIsNone(
            item.reviewed_at
        )

        # Verify permission rollback
        self.assertFalse(
            self.target.groups.exists()
        )

        # Verify authorization version rollback
        self.assertEqual(
            self.target.access_version,
            version
        )

        # Preserve the original request audit event
        self.assertEqual(
            events.get().action,
            "role.requested"
        )

        # No notification should be created
        self.assertFalse(
            EmailJob.objects.exists()
        )

        # Retry after audit logging recovery
        self.assertRedirects(
            self.second.post(
                self.url,
                vote
            ),
            self.url
        )

        item.refresh_from_db()

        self.target.refresh_from_db()

        # Verify successful approval
        self.assertEqual(
            item.status,
            "approved"
        )

        self.assertEqual(
            item.reviewer_id,
            int(self.second.session[SESSION_KEY])
        )

        # Verify role assignment
        self.assertTrue(
            self.target.groups.filter(
                name=Role.EVALUATOR
            ).exists()
        )

        self.assertEqual(
            self.target.access_version,
            version + 1
        )

        # Verify complete audit history
        self.assertEqual(
            events.count(),
            2
        )

        self.assertEqual(
            events.get(
                action="role.requested"
            ).actor_id,
            item.requester_id
        )

        event = events.get(
            action="role.approved"
        )

        self.assertEqual(
            event.actor_id,
            item.reviewer_id
        )

        # Verify exactly one notification job
        job = EmailJob.objects.get()

        self.assertEqual(
            job.event_id,
            event.pk
        )

        self.assertEqual(
            job.recipient_id,
            self.target.pk
        )