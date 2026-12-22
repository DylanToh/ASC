import pyotp

from cryptography.fernet import Fernet, InvalidToken

from django.conf import settings
from django.contrib.auth import authenticate, login
from django.core.cache import cache
from django.db import transaction
from django.shortcuts import redirect, render
from django.utils import timezone

from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from audit.services import record

from .models import StaffDevice
from .roles import Role


def staff_roles(user):

    # Reject inactive or unrestricted superuser accounts
    if (
        not user.is_authenticated
        or not user.is_active
        or user.is_superuser
    ):

        return []

    roles = sorted(
        user.groups.values_list(
            "name",
            flat=True
        )
    )

    # Only internal business roles are permitted
    allowed = set(
        Role.values
    ) - {Role.COMPANY}

    # Enforce a single authorized staff role
    return (
        roles
        if len(roles) == 1 and roles[0] in allowed
        else []
    )


def cipher():

    # Load the dedicated MFA encryption key
    return Fernet(
        settings.MFA_KEY_FILE.read_bytes().strip()
    )


def consume_code(user, code):

    # Accept exactly six ASCII digits
    if (
        len(code) != 6
        or not code.isascii()
        or not code.isdigit()
    ):
        return False

    try:

        device = StaffDevice.objects.get(
            user=user
        )

        secret = cipher().decrypt(
            bytes(device.encrypted_secret)
        ).decode()

    except (
        StaffDevice.DoesNotExist,
        InvalidToken,
        OSError,
        ValueError
    ):
        return False

    token = pyotp.TOTP(secret)

    now = timezone.now()

    step = token.timecode(now)

    # Verify the current authenticator code
    if not token.verify(
        code,
        for_time=now
    ):
        return False

    # Prevent reuse, including concurrent requests
    return StaffDevice.objects.filter(
        user=user,
        last_step__lt=step
    ).update(
        last_step=step
    ) == 1


def limited(key, maximum):

    if cache.add(
        key,
        1,
        timeout=60
    ):
        return False

    try:

        return cache.incr(key) > maximum

    except ValueError:

        return True


@never_cache
@sensitive_post_parameters("password", "code")
@require_http_methods(["GET", "POST"])
def staff(request):

    page = "accounts/staff.html"

    # Handle existing authenticated sessions
    if request.user.is_authenticated:

        roles = request.session.get("staff_roles")

        if not roles:
            return redirect("account")

        return render(
            request,
            page,
            {"roles": roles}
        )

    if request.method == "GET":

        return render(request, page)

    # Restrict login attempts by IP address
    ip = request.META.get(
        "REMOTE_ADDR",
        "unknown"
    )

    if limited("staff-ip:" + ip, 10):

        return render(
            request,
            page,
            {"limited": True},
            status=429
        )

    # Verify email and password
    user = authenticate(
        request,
        username=request.POST.get(
            "email",
            ""
        ).strip(),
        password=request.POST.get(
            "password",
            ""
        ),
    )

    if user:

        roles = staff_roles(user)

        if roles and not limited(
            f"staff-code:{user.pk}",
            5
        ):

            with transaction.atomic():

                if consume_code(
                    user,
                    request.POST.get("code", "")
                ):

                    # Establish session after both factors pass
                    login(request, user)

                    request.session["staff_roles"] = roles

                    record(
                        user,
                        "staff.login.success",
                        user
                    )

                    return redirect("staff")

                record(
                    user,
                    "staff.mfa.failed",
                    user
                )

    # Use a generic authentication failure message
    return render(
        request,
        page,
        {"failed": True}
    )