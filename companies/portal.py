from typing import ClassVar

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from accounts.roles import Role, require_role
from accounts.staff import limited
from accounts.views import company_only
from audit.services import record

from .models import AccessRequest, Company, CompanyRepresentative
from .services import require_submission_access


def identifier(request):

    value = request.POST.get("id", "")

    if not (
        value.isascii()
        and value.isdigit()
        and 1 <= len(value) <= 18
    ):
        raise PermissionDenied

    return int(value)


class ContactForm(forms.ModelForm):

    class Meta:

        model = Company

        fields: ClassVar[list] = [
            "email",
            "phone",
            "address"
        ]

        widgets: ClassVar[dict] = {
            "address": forms.Textarea(
                attrs={"rows": 3}
            )
        }


@never_cache
@login_required
@require_POST
@transaction.atomic
def apply(request):

    user = request.user

    if not company_only(user):
        raise PermissionDenied

    # Limit repeated access requests
    if limited(
        f"access-request:{user.pk}",
        5
    ):

        messages.warning(
            request,
            "Wait a minute before requesting access again."
        )

        return redirect("account")

    ssm = request.POST.get(
        "ssm",
        ""
    ).strip()

    company = Company.objects.select_for_update().filter(
        ssm_number__iexact=ssm,
        status="approved"
    ).first() if 0 < len(ssm) <= 32 else None

    if company and company.registered_by_id != user.pk:

        # Check existing membership
        active = company.representatives.filter(
            user=user,
            revoked_at=None
        )

        # Check existing requests
        pending = AccessRequest.objects.filter(
            company=company,
            applicant=user,
            state__in=["requested", "endorsed"]
        )

        if not active.exists() and not pending.exists():

            item = AccessRequest.objects.create(
                company=company,
                applicant=user
            )

            record(
                user,
                "access.requested",
                item,
                company.registered_by_id
            )

    # Avoid disclosing whether an SSM number exists
    messages.info(
        request,
        "If eligible, your request will appear for company review."
    )

    return redirect("account")




@never_cache
@login_required
@require_http_methods(["GET", "POST"])
@transaction.atomic
def workspace(request, pk):

    user = request.user

    if not company_only(user):
        raise PermissionDenied

    # Lock company record during updates
    if request.method == "POST":

        get_object_or_404(
            Company.objects.select_for_update(),
            pk=pk
        )

    # Check approval and current membership
    company = require_submission_access(
        user,
        pk
    )

    owner = company.registered_by_id == user.pk

    members = company.representatives.filter(
        revoked_at=None
    )

    requests = AccessRequest.objects.filter(
        company=company,
        state__in=["requested", "endorsed"]
    ).select_related("applicant")

    form = ContactForm(instance=company)

    if request.method == "POST":

        action = request.POST.get("action")

        # Update company information
        if action == "save":

            # Prevent conflicting profile updates
            if (
                request.POST.get("revision")
                != company.updated_at.isoformat()
            ):

                messages.warning(
                    request,
                    "Details changed. Check the latest values."
                )

                return redirect(
                    "workspace",
                    pk=pk
                )

            form = ContactForm(
                request.POST,
                instance=company
            )

            if form.is_valid():

                company.save(
                    update_fields=[
                        "email",
                        "phone",
                        "address",
                        "updated_at"
                    ]
                )

                record(
                    user,
                    "company.contact.updated",
                    company,
                    company.registered_by_id
                )

                messages.success(
                    request,
                    "Company contact details saved."
                )

                return redirect(
                    "workspace",
                    pk=pk
                )

        else:

            # Restrict membership management to registrant
            if not owner:
                raise PermissionDenied

            if action == "revoke":

                member = get_object_or_404(
                    members.exclude(user=user),
                    pk=identifier(request)
                )

                member.revoked_at = timezone.now()

                member.save(
                    update_fields=["revoked_at"]
                )

                record(
                    user,
                    "access.revoked",
                    member,
                    member.user_id
                )

            elif action in ("endorse", "decline"):

                item = get_object_or_404(
                    requests.exclude(applicant=user),
                    pk=identifier(request)
                )

                if (
                    action == "endorse"
                    and item.state != "requested"
                ):
                    raise PermissionDenied

                item.state = (
                    "endorsed"
                    if action == "endorse"
                    else "declined"
                )

                item.save(
                    update_fields=["state"]
                )

                record(
                    user,
                    "access." + item.state,
                    item,
                    item.applicant_id
                )

            else:

                raise PermissionDenied

            messages.success(
                request,
                "Representative access updated."
            )

            return redirect(
                "workspace",
                pk=pk
            )

    return render(
        request,
        "companies/workspace.html",
        {
            "company": company,
            "form": form,
            "owner": owner,

            "revision": company.updated_at.isoformat(),

            "members": members.select_related(
                "user"
            ).order_by("pk"),

            "requests": requests if owner else [],

            "total": company.submissions.count(),
        }
    )


def reviewable(user):

    conflicts = CompanyRepresentative.objects.filter(
        user=user,
        revoked_at=None
    ).values("company_id")

    return AccessRequest.objects.filter(
        state="endorsed",
        company__status="approved"
    ).exclude(
        applicant=user
    ).exclude(
        company__registered_by=user
    ).exclude(
        company_id__in=conflicts
    )


@never_cache
@require_http_methods(["GET", "POST"])
@transaction.atomic
def access_reviews(request):

    user = request.user

    # Require procurement MFA session
    if Role.PROCUREMENT not in request.session.get(
        "staff_roles",
        []
    ):
        raise PermissionDenied

    require_role(user, Role.PROCUREMENT)

    queue = reviewable(user)

    if request.method == "POST":

        action = request.POST.get("action")

        if action not in ("approve", "decline"):
            raise PermissionDenied

        item = get_object_or_404(
            queue,
            pk=identifier(request)
        )

        company = Company.objects.select_for_update().get(
            pk=item.company_id
        )

        item = get_object_or_404(
            queue.select_related("applicant"),
            pk=item.pk
        )

        if action == "approve":

            require_submission_access(
                company.registered_by,
                company.pk
            )

            if (
                not company_only(item.applicant)
                or item.applicant_id == company.registered_by_id
            ):
                raise PermissionDenied

            members = company.representatives

            if members.filter(
                user=item.applicant,
                revoked_at=None
            ).exists():
                raise PermissionDenied

            member = members.create(
                user=item.applicant
            )

            record(
                user,
                "access.granted",
                member,
                company.registered_by_id
            )

        item.state = (
            "approved"
            if action == "approve"
            else "declined"
        )

        item.save(update_fields=["state"])

        record(
            user,
            "access." + item.state,
            item,
            item.applicant_id
        )

        messages.success(
            request,
            "Decision recorded."
        )

        return redirect("access_reviews")

    return render(
        request,
        "companies/access_reviews.html",
        {
            "queue": queue.select_related(
                "company",
                "applicant"
            ).order_by("pk")
        }
    )