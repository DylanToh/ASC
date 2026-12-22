from typing import ClassVar

from django.conf import settings
from django.db import models
from django.db.models.functions import Trim, Upper


class Company(models.Model):

    class Status(models.TextChoices):
        PENDING = "pending", "Pending review"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"

    name = models.CharField(max_length=200)
    ssm_number = models.CharField(max_length=32)
    email = models.EmailField()
    phone = models.CharField(max_length=30)
    address = models.TextField(max_length=500)

    registered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="registered_companies",
        editable=False,
    )

    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.PENDING,
        editable=False,
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints: ClassVar[list] = [
            models.UniqueConstraint(
                Upper(Trim("ssm_number")),
                name="unique_company_ssm_number",
            ),

            models.CheckConstraint(
                condition=models.Q(
                    status__in=["pending", "approved", "rejected"]
                ),
                name="valid_company_status",
            ),
        ]

    def __str__(self):
        return self.name


class CompanyRepresentative(models.Model):

    company = models.ForeignKey(
        Company,
        on_delete=models.PROTECT,
        related_name="representatives",
    )

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="company_memberships",
    )

    granted_at = models.DateTimeField(auto_now_add=True)

    revoked_at = models.DateTimeField(
        null=True,
        blank=True
    )

    class Meta:
        constraints: ClassVar[list] = [
            models.UniqueConstraint(
                fields=["company", "user"],
                condition=models.Q(revoked_at__isnull=True),
                name="unique_active_representative",
            ),

            models.CheckConstraint(
                condition=(
                    models.Q(revoked_at__isnull=True)
                    | models.Q(
                        revoked_at__gte=models.F("granted_at")
                    )
                ),
                name="valid_representative_dates",
            ),
        ]



class RegistrationReview(models.Model):

    class Decision(models.TextChoices):
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"

    company = models.ForeignKey(
        Company,
        on_delete=models.PROTECT,
        related_name="reviews"
    )

    reviewer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="registration_reviews",
    )

    decision = models.CharField(
        max_length=8,
        choices=Decision.choices
    )

    remarks = models.CharField(
        max_length=500,
        blank=True
    )

    reviewed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints: ClassVar[list] = [
            models.CheckConstraint(
                condition=(
                    models.Q(decision="approved")
                    | (
                        models.Q(decision="rejected")
                        & ~models.Q(remarks="")
                    )
                ),
                name="valid_registration_decision",
            ),
        ]



class AccessRequest(models.Model):

    company = models.ForeignKey(
        Company,
        on_delete=models.PROTECT
    )

    applicant = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT
    )

    state = models.CharField(
        max_length=12,
        default="requested",
        editable=False
    )

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    class Meta:

        constraints: ClassVar[list] = [

            # Prevent duplicate active requests
            models.UniqueConstraint(
                fields=["company", "applicant"],
                condition=models.Q(
                    state__in=["requested", "endorsed"]
                ),
                name="one_open_access_request",
            ),

            # Restrict permitted workflow states
            models.CheckConstraint(
                condition=models.Q(
                    state__in=[
                        "requested",
                        "endorsed",
                        "approved",
                        "declined"
                    ]
                ),
                name="valid_company_access_state",
            ),

        ]