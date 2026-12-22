from datetime import timedelta

from django import forms
from django.conf import settings
from django.contrib.auth import logout
from django.contrib.auth.forms import SetPasswordForm
from django.contrib.auth.tokens import default_token_generator

from django.core.exceptions import ValidationError
from django.db import transaction
from django.shortcuts import redirect, render
from django.urls import reverse

from django.utils import timezone
from django.utils.crypto import salted_hmac

from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from audit.services import record
from notifications.models import EmailJob

from .models import StaffDevice, User
from .roles import Role
from .staff import limited, staff_roles


def eligible(user):

    # Reject unavailable or unrestricted accounts
    if (
        not user
        or not user.is_active
        or user.is_staff
        or user.is_superuser
    ):

        return False

    if not user.password or not user.has_usable_password():

        return False

    roles = list(
        user.groups.values_list(
            "name",
            flat=True
        )
    )

    # Company representatives or MFA-enrolled staff
    return roles == [Role.COMPANY] or (
        bool(staff_roles(user))
        and StaffDevice.objects.filter(
            user=user
        ).exists()
    )


class RequestForm(forms.Form):

    email = forms.EmailField(
        max_length=254
    )


class NewPasswordForm(SetPasswordForm):

    token = forms.CharField(
        max_length=100,
        widget=forms.HiddenInput
    )

    def clean_new_password1(self):

        value = self.cleaned_data["new_password1"]

        if len(value) > 128:

            raise ValidationError(
                "Use at most 128 characters."
            )

        return value


@transaction.atomic
def enqueue(email):

    user = User.objects.filter(
        email=email
    ).first()

    if not eligible(user):

        return

    # Record the recovery request
    event = record(
        None,
        "password.reset.requested",
        user
    )

    # Queue recovery without storing the reset token
    EmailJob.objects.create(
        event=event,
        recipient=user,
        reset_version=user.access_version,
        reset_expires_at=(
            timezone.now()
            + timedelta(
                seconds=settings.PASSWORD_RESET_TIMEOUT
            )
        ),
    )


def usable(job, user):

    # Reject expired or outdated recovery requests
    return (
        job.reset_expires_at is not None
        and timezone.now() < job.reset_expires_at
        and eligible(user)
        and job.reset_version == user.access_version
    )


def reset_body(job, user):

    # Generate a Django password reset token
    token = default_token_generator.make_token(user)

    path = reverse(
        "reset_confirm",
        args=[job.pk]
    )

    # Use the trusted origin and a URL fragment
    link = f"{settings.TRMS_RESET_ORIGIN}{path}#{token}"

    return (
        "Use this link to reset your TRMS password:\n\n"
        f"{link}\n\n"
        "It expires 15 minutes after your request. "
        "Ignore this email if you did not request it."
    )


def page(request, step, form=None):

    response = render(
        request,
        "accounts/recovery.html",
        {
            "step": step,
            "form": form
        }
    )

    return response


@never_cache
@sensitive_post_parameters()
@require_http_methods(["GET", "POST"])
def request_reset(request):

    form = RequestForm(
        request.POST if request.method == "POST" else None
    )

    if request.method == "POST":

        ip = request.META.get(
            "REMOTE_ADDR",
            "unknown"
        )

        # Restrict recovery requests by IP
        if (
            not limited("reset-ip:" + ip, 5)
            and form.is_valid()
        ):

            email = form.cleaned_data["email"].lower()

            # Avoid storing plaintext email in cache keys
            key = salted_hmac(
                "trms.recovery",
                email
            ).hexdigest()

            # Restrict repeated requests for the same account
            if not limited("reset-email:" + key, 1):

                enqueue(email)

        # Always return the same confirmation
        return page(request, "sent")

    return page(
        request,
        "request",
        form
    )


@never_cache
@sensitive_post_parameters()
@require_http_methods(["GET", "POST"])
def confirm(request, job_id):

    if request.method == "GET":

        return page(
            request,
            "confirm",
            NewPasswordForm(None)
        )

    ip = request.META.get(
        "REMOTE_ADDR",
        "unknown"
    )

    token = request.POST.get("token", "")

    # Validate request limits and input length
    if (
        limited("confirm-ip:" + ip, 15)
        or not 0 < job_id < 2**63
        or not 1 <= len(token) <= 100
    ):

        return page(request, "invalid")

    # Retrieve an existing delivered recovery request
    job = EmailJob.objects.filter(
        pk=job_id,
        status="sent",
        reset_expires_at__isnull=False
    ).first()

    if not job:

        return page(request, "invalid")

    with transaction.atomic():

        # Lock the account during recovery
        user = User.objects.select_for_update().filter(
            pk=job.recipient_id
        ).first()

        # Validate account state and reset token
        if (
            not usable(job, user)
            or not default_token_generator.check_token(
                user,
                token
            )
        ):

            return page(request, "invalid")

        form = NewPasswordForm(
            user,
            request.POST
        )

        # Apply existing Django password validators
        if not form.is_valid():

            return page(
                request,
                "confirm",
                form
            )

        user = form.save(commit=False)

        # Revoke previous authenticated sessions
        user.access_version += 1

        user.save(
            update_fields=[
                "password",
                "access_version"
            ]
        )

        # Record completion and schedule notification
        record(
            user,
            "password.reset.completed",
            user,
            user.pk
        )

    # Require fresh authentication
    logout(request)

    return redirect("reset_done")


@never_cache
def done(request):

    return page(request, "done")