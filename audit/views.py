from django import forms
from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import DatabaseError
from django.db.models import Count, Q
from django.http import HttpResponse
from django.shortcuts import render

from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from accounts.roles import Role, require_role
from notifications.models import EmailJob

from .models import AuditEvent


class Filters(forms.Form):

    action = forms.CharField(
        label="Action starts with",
        required=False,
        max_length=64
    )

    actor = forms.IntegerField(
        label="Actor ID",
        required=False,
        min_value=1,
        max_value=2**63 - 1
    )

    day = forms.DateField(
        required=False,
        label="Event date (MYT)",
        widget=forms.DateInput(
            attrs={"type": "date"}
        ),
    )

    delivery = forms.ChoiceField(
        required=False,
        choices=[
            ("", "All events"),
            ("any", "All email jobs"),
            *EmailJob.Status.choices
        ]
    )


@never_cache
@require_GET
def dashboard(request):

    # Require a verified administrator session
    if request.session.get("staff_roles") != [Role.ADMIN]:

        raise PermissionDenied

    require_role(
        request.user,
        Role.ADMIN
    )

    alias = settings.AUDIT_DB_ALIAS

    # Fail closed if the audit connection is unavailable
    if alias not in settings.DATABASES:

        return HttpResponse(
            "Audit reader unavailable.",
            status=503
        )

    form = Filters(request.GET)

    context = {
        "form": form
    }

    # Validate submitted filters
    if not form.is_valid():

        return render(
            request,
            "audit/dashboard.html",
            context,
            status=400
        )

    data = form.cleaned_data

    # Explicitly use the audit reader connection
    rows = AuditEvent.objects.using(alias)

    # Filter according to selected action
    if data["action"]:

        rows = rows.filter(
            action__istartswith=data["action"]
        )

    # Filter according to responsible user
    if data["actor"]:

        rows = rows.filter(
            actor_id=data["actor"]
        )

    # Filter according to local event date
    if data["day"]:

        rows = rows.filter(
            created_at__date=data["day"]
        )

    # Filter notification delivery status
    if data["delivery"] == "any":

        rows = rows.filter(
            emailjob__isnull=False
        )

    elif data["delivery"]:

        rows = rows.filter(
            emailjob__status=data["delivery"]
        )

    try:

        # Calculate notification statistics
        context["counts"] = rows.aggregate(

            **{
                status: Count(
                    "pk",
                    filter=Q(
                        emailjob__status=status
                    )
                )

                for status in EmailJob.Status.values
            }

        )

        # Retrieve only authorized fields
        events = rows.order_by(
            "-created_at",
            "-pk"
        ).values(

            "id",
            "action",
            "actor_id",
            "resource",
            "resource_id",
            "created_at",

            "emailjob__id",
            "emailjob__recipient_id",
            "emailjob__status",
            "emailjob__attempts",
            "emailjob__next_attempt",
            "emailjob__sent_at",

        )

        # Limit records per page
        page = Paginator(
            events,
            20
        ).get_page(
            request.GET.get("page")
        )

        page.object_list = list(
            page.object_list
        )

        context["page"] = page

    except DatabaseError:

        # Avoid exposing database error details
        return HttpResponse(
            "Audit reader unavailable.",
            status=503
        )

    return render(
        request,
        "audit/dashboard.html",
        context
    )