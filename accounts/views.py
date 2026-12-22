from django.contrib.auth import SESSION_KEY, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.views import LoginView

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache

from audit.services import record
from companies.models import Company

from .roles import Role

from .models import StaffDevice
from .staff import limited, staff_roles

from time import time
from django.conf import settings


def company_only(user):

    return (
        user.is_authenticated
        and user.is_active
        and not user.is_staff
        and not user.is_superuser
        and set(
            user.groups.values_list("name", flat=True)
        ) == {Role.COMPANY}
    )


def portal_session(get_response):

    def middleware(request):

        session = request.session

        if SESSION_KEY in session:

            user = request.user

            roles = session.get("staff_roles")

            started = session.get("signed_in_at")

            version = session.get("access_version")

            # Select the appropriate absolute lifetime
            limit = (
                settings.TRMS_COMPANY_SESSION_SECONDS
                if roles is None
                else settings.TRMS_STAFF_SESSION_SECONDS
            )

            # Validate account status, session age
            # and current authorization version
            valid = (
                user.is_authenticated
                and user.is_active
                and type(started) is int
                and 0 <= int(time()) - started < limit
                and type(version) is int
                and version == user.access_version
            )

            # Validate company representative session
            if valid and roles is None:

                valid = company_only(user)

            # Validate staff session
            elif valid:

                valid = (
                    isinstance(roles, list)
                    and len(roles) == 1
                    and roles == staff_roles(user)
                    and StaffDevice.objects.filter(
                        user=user
                    ).exists()
                )

            # Terminate expired or revoked sessions
            if not valid:

                logout(request)

        return get_response(request)

    return middleware


class CompanyLoginForm(AuthenticationForm):

    def confirm_login_allowed(self, user):

        super().confirm_login_allowed(user)

        if not company_only(user):
            raise ValidationError(
                "Sign-in unavailable."
            )


class CompanyLogin(LoginView):

    template_name = "accounts/login.html"

    authentication_form = CompanyLoginForm

    redirect_authenticated_user = True

    def get_success_url(self):

        return reverse("account")

    def post(self, request, *args, **kwargs):

        # Restrict repeated company login attempts
        key = "signin:" + request.META.get(
            "REMOTE_ADDR",
            "unknown"
        )

        # Maximum ten login requests per minute
        if limited(key, 10):

            return render(
                request,
                self.template_name,
                {"limited": True},
                status=429
            )

        return super().post(
            request,
            *args,
            **kwargs
        )

    @transaction.atomic
    def form_valid(self, form):

        user = form.get_user()

        record(
            user,
            "login.success",
            user
        )

        return super().form_valid(form)


@never_cache
@login_required
def account(request):
    
    if request.session.get("staff_roles"):
        return redirect("staff")

    companies = Company.objects.filter(

        Q(
            registered_by=request.user,
            status__in=["pending", "rejected"]
        )

        | Q(
            representatives__user=request.user,
            representatives__revoked_at__isnull=True
        )

    ).distinct()

    return render(
        request,
        "accounts/account.html",
        {"companies": companies}
    )