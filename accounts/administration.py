from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from audit.services import record
from tenders.models import TenderCategory

from .models import RoleChangeRequest as Change
from .models import User
from .roles import Role, require_role
from .services import request_change, review_change


class ChangeForm(forms.Form):

    email = forms.EmailField(
        label="Target account",
        max_length=254
    )

    action = forms.ChoiceField(
        choices=Change.Action.choices
    )

    role = forms.ChoiceField(
        choices=Role.choices
    )

    reason = forms.CharField(
        max_length=300
    )


def object_id(data):

    value = data.get("id", "")

    if not (
        value.isascii()
        and value.isdigit()
        and 1 <= len(value) <= 18
    ):

        raise ValidationError(
            "Invalid record."
        )

    return int(value)


@transaction.atomic
def manage(actor, data, form):

    require_role(
        actor,
        Role.ADMIN
    )

    op = data.get("op")

    # Submit permission change request
    if op == "request":

        if not form.is_valid():
            return

        values = form.cleaned_data.copy()

        target = User.objects.filter(
            email=values.pop("email").lower()
        ).first()

        if not target:

            raise ValidationError(
                "No matching account."
            )

        request_change(
            actor,
            target.pk,
            **values
        )

        return "Request submitted for independent review."

    # Review administrative change request
    if op == "review":

        item = get_object_or_404(
            Change,
            pk=object_id(data)
        )

        review_change(
            actor,
            item.pk,
            data.get("decision")
        )

        return "Review recorded."

    # Create tender category
    if op == "create":

        category = TenderCategory(
            name=data.get("name", "").strip()
        )

        category.full_clean()

        category.save()

        record(
            actor,
            "category.created",
            category
        )

        return "Category created."

    # Enable or disable tender category
    if op in ("enable", "disable"):

        category = get_object_or_404(
            TenderCategory.objects.select_for_update(),
            pk=object_id(data)
        )

        active = op == "enable"

        if category.is_active == active:

            raise ValidationError(
                "Category already has that status."
            )

        category.is_active = active

        category.save(
            update_fields=["is_active"]
        )

        record(
            actor,
            "category." + op + "d",
            category
        )

        return "Category updated."

    raise PermissionDenied


@never_cache
@require_http_methods(["GET", "POST"])
def administration(request):

    actor = request.user

    # Require a verified administrator session
    if request.session.get(
        "staff_roles"
    ) != [Role.ADMIN]:

        raise PermissionDenied

    require_role(actor, Role.ADMIN)

    form = ChangeForm(
        request.POST
        if request.POST.get("op") == "request"
        else None
    )

    if request.method == "POST":

        try:

            result = manage(
                actor,
                request.POST,
                form
            )

        except ValidationError as exc:

            messages.error(
                request,
                " ".join(exc.messages)
            )

        except IntegrityError:

            messages.error(
                request,
                "Could not save. Check for duplicate records."
            )

        else:

            if result:

                messages.success(
                    request,
                    result
                )

                return redirect("administration")

    # Retrieve administrative dashboard information
    users = User.objects.prefetch_related(
        "groups"
    ).order_by("email")

    pending = Change.objects.filter(
        status="pending"
    ).select_related(
        "target",
        "requester"
    ).order_by("pk")

    return render(
        request,
        "accounts/administration.html",
        {
            "form": form,

            "page": Paginator(
                users,
                10
            ).get_page(
                request.GET.get("page")
            ),

            "pending": pending,

            "categories": TenderCategory.objects.order_by(
                "name"
            ),
        }
    )