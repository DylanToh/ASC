from django.contrib.auth.models import Group
from django.contrib import messages
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from accounts.models import User
from accounts.roles import Role

from audit.services import record

from documents.models import Document
from documents.services import upload_batch

from .forms import RegistrationForm
from .models import Company


def _register(data):

    with upload_batch() as store:

        # Create the representative account
        user = User.objects.create_user(
            data["email"],
            data["password"]
        )

        # Assign the company role on the server
        user.groups.add(
            Group.objects.get(name=Role.COMPANY)
        )

        record(
            user,
            "account.created",
            user
        )

        # Create pending company registration
        company = Company.objects.create(
            registered_by=user,
            email=user.email,
            name=data["name"],
            ssm_number=data["ssm_number"],
            address=data["address"],
            phone=data["phone"],
        )

        # Upload SSM certificate
        store(
            user,
            company.pk,
            Document.Kind.SSM,
            data["certificate"]
        )

        # Upload company profile
        store(
            user,
            company.pk,
            Document.Kind.PROFILE,
            data["profile"]
        )

        # Record registration and queue notification
        record(
            user,
            "company.registered",
            company,
            user.pk
        )


@never_cache
@sensitive_post_parameters("password", "confirm")
@require_http_methods(["GET", "POST"])
def register(request):

    if request.user.is_authenticated:

        return redirect("account")

    form = RegistrationForm()

    if request.method == "POST":

        # Limit registration attempts
        key = "register:" + request.META.get(
            "REMOTE_ADDR",
            "unknown"
        )

        if (
            not cache.add(key, 1, timeout=60)
            and cache.incr(key) > 5
        ):

            return render(
                request,
                "companies/register.html",
                {"limited": True},
                status=429
            )

        form = RegistrationForm(
            request.POST,
            request.FILES
        )

        if form.is_valid():

            try:

                _register(form.cleaned_data)

            except (ValidationError, IntegrityError):

                form.add_error(
                    None,
                    "Registration failed. Check the email and SSM number."
                )

            except OSError:

                form.add_error(
                    None,
                    "Document storage is unavailable. Try again later."
                )

            else:

                messages.success(
                    request,
                    "Registration received. Sign in to track your review."
                )

                return redirect("login")

    return render(
        request,
        "companies/register.html",
        {"form": form}
    )