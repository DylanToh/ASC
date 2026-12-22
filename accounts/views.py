from django.contrib.auth import SESSION_KEY, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.views import LoginView
from django.core.cache import cache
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
from .staff import staff_roles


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

        if SESSION_KEY in request.session:

            user = request.user

            roles = request.session.get(
                "staff_roles"
            )

            # Validate company representative session
            if roles is None:

                valid = company_only(user)

            # Validate internal staff session
            else:

                valid = (
                    bool(roles)
                    and roles == staff_roles(user)
                    and StaffDevice.objects.filter(
                        user=user
                    ).exists()
                )

            # Reject invalid or outdated sessions
            if (
                not valid
                or request.session.get(
                    "access_version",
                    0
                ) != user.access_version
            ):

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

        # Local login attempt restriction
        key = "signin:" + request.META.get(
            "REMOTE_ADDR",
            "unknown"
        )

        if (
            not cache.add(key, 1, timeout=60)
            and cache.incr(key) > 10
        ):
            return render(
                request,
                self.template_name,
                {"limited": True},
                status=429
            )

        return super().post(request, *args, **kwargs)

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