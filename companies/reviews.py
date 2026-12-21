from django import forms
from django.contrib import messages
from django.core import signing
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods

from accounts.roles import Role, require_role

from documents.models import Document, DocumentVersion
from documents.views import _attachment

from .models import Company, CompanyRepresentative, RegistrationReview
from .services import review_registration


class DecisionForm(forms.Form):

    decision = forms.ChoiceField(
        choices=RegistrationReview.Decision.choices,
        widget=forms.RadioSelect,
    )

    remarks = forms.CharField(
        required=False,
        max_length=500,
        widget=forms.Textarea(
            attrs={"rows": 3}
        ),
    )


def pending(request):

    # Require a verified staff MFA session
    if Role.PROCUREMENT not in request.session.get(
        "staff_roles",
        []
    ):
        raise PermissionDenied

    # Verify current database role
    require_role(
        request.user,
        Role.PROCUREMENT
    )

    # Exclude registrations involving the officer
    memberships = CompanyRepresentative.objects.filter(
        user=request.user,
        revoked_at__isnull=True
    ).values("company_id")

    return Company.objects.filter(
        status=Company.Status.PENDING
    ).exclude(
        registered_by=request.user
    ).exclude(
        pk__in=memberships
    )


@never_cache
@require_GET
def dashboard(request):

    # Retrieve oldest pending applications first
    queue = pending(request).order_by(
        "created_at",
        "pk"
    )

    page = Paginator(
        queue,
        10
    ).get_page(
        request.GET.get("page")
    )

    reviews = request.user.registration_reviews

    return render(
        request,
        "companies/dashboard.html",
        {
            "page": page,

            "approved": reviews.filter(
                decision="approved"
            ).count(),

            "rejected": reviews.filter(
                decision="rejected"
            ).count(),
        }
    )


@never_cache
@require_GET
@transaction.atomic
def review_file(request, pk, version_id):

    # Verify officer authorization and registration status
    company = get_object_or_404(
        pending(request).select_for_update(),
        pk=pk
    )

    # Restrict document access to this registration
    version = get_object_or_404(
        DocumentVersion,
        pk=version_id,
        document__company=company
    )

    # Reuse existing secure download and integrity checks
    return _attachment(
        request.user,
        version.document,
        [version.pk, version.sha256]
    )


@never_cache
@require_http_methods(["GET", "POST"])
@transaction.atomic
def review(request, pk):

    queue = pending(request)

    # Lock the registration during decision submission
    if request.method == "POST":

        queue = queue.select_for_update()

    company = get_object_or_404(
        queue,
        pk=pk
    )

    files = []

    # Retrieve the latest document versions
    for doc in company.documents.order_by("pk"):

        version = doc.versions.order_by(
            "-version"
        ).first()

        if version:

            files.append(
                (doc, version)
            )

    # Check required document inspection statuses
    cleared = {
        d.kind
        for d, v in files
        if v.status == "clean"
    }

    ready = {
        Document.Kind.SSM,
        Document.Kind.PROFILE
    } <= cleared

    # Create a snapshot of the reviewed information
    state = [
        request.user.pk,
        company.pk,
        company.updated_at.isoformat(),

        [
            [v.pk, v.status, v.sha256]
            for d, v in files
        ],
    ]

    salt = "companies.registration.review"

    form = DecisionForm(
        request.POST if request.method == "POST" else None
    )

    if request.method == "POST" and form.is_valid():

        # Detect expired or modified review information
        try:

            previous = signing.loads(
                request.POST.get("snapshot", ""),
                salt=salt,
                max_age=1800
            )

            if previous != state:

                raise signing.BadSignature

        except signing.BadSignature:

            messages.warning(
                request,
                "Review expired or changed. Check the files again."
            )

            return redirect(
                "review",
                pk=pk
            )

        # Execute the existing registration review service
        try:

            result = review_registration(
                request.user,
                pk,
                **form.cleaned_data
            )

        except ValidationError as exc:

            form.add_error(
                None,
                " ".join(exc.messages)
            )

        else:

            messages.success(
                request,
                f"{company.name} — {result.get_decision_display()}"
            )

            return redirect("procurement")

    return render(
        request,
        "companies/review.html",
        {
            "company": company,
            "files": files,
            "ready": ready,
            "form": form,
            "snapshot": signing.dumps(
                state,
                salt=salt
            ),
        }
    )