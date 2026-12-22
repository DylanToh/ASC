from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.shortcuts import redirect, render
from django.utils import timezone

from django.views.decorators.cache import never_cache

from django.views.decorators.http import (
    require_GET,
    require_POST,
    require_http_methods
)

from accounts.models import User
from accounts.roles import Role, require_role

from documents.models import DocumentVersion
from tenders.models import TenderSubmission as Bid

from . import services
from .forms import AssignmentForm, ScoreForm


def guard(request, role):

    # Require the correct authenticated staff session
    if request.session.get("staff_roles") != [role]:

        raise PermissionDenied

    # Recheck current database permissions
    require_role(request.user, role)


@never_cache
@require_GET
def queue(request):

    buying = (
        request.session.get("staff_roles")
        == [Role.PROCUREMENT]
    )

    guard(
        request,
        Role.PROCUREMENT if buying else Role.EVALUATOR
    )

    user = request.user

    # Only consider closed tenders with approved companies
    rows = Bid.objects.filter(
        tender__status="published",
        tender__closes_at__lte=timezone.now(),
        company__status="approved",
        submitted_at__isnull=False,
    ).exclude(
        created_by=user
    ).exclude(
        company__registered_by=user
    ).exclude(
        company__representatives__user=user
    ).select_related(
        "tender",
        "company"
    ).order_by(
        "submitted_at",
        "pk"
    )

    if buying:

        # Procurement officers manage their own tenders
        rows = rows.filter(
            tender__created_by=user,
            status=Bid.Status.SUBMITTED
        )

    else:

        # Evaluators see only their active assignments
        rows = rows.filter(
            evaluation__officer=user,
            evaluation__finalized_at__isnull=True,
            status=Bid.Status.EVALUATING,
        ).exclude(
            tender__created_by=user
        ).exclude(
            company__reviews__reviewer=user
        )

    return render(
        request,
        "evaluations/queue.html",
        {
            "rows": rows,
            "buying": buying,
            "assignment": (
                AssignmentForm(auto_id=False)
                if buying else None
            ),
        }
    )


@require_POST
def assign(request, reference):

    guard(request, Role.PROCUREMENT)

    form = AssignmentForm(request.POST)

    if not form.is_valid():

        messages.error(
            request,
            "Select an active evaluation officer."
        )

    else:

        try:

            services.assign_evaluator(
                request.user,
                reference,
                form.cleaned_data["officer"].pk
            )

        except (
            Bid.DoesNotExist,
            User.DoesNotExist
        ):

            raise Http404

        except ValidationError as exc:

            messages.error(
                request,
                " ".join(exc.messages)
            )

        else:

            messages.success(
                request,
                "Evaluation assigned."
            )

    return redirect("evaluation_queue")


@never_cache
@require_http_methods(["GET", "POST"])
def assess(request, reference):

    guard(request, Role.EVALUATOR)

    form = (
        ScoreForm(request.POST)
        if request.method == "POST"
        else None
    )

    try:

        # Process evaluation submission
        if form is not None and form.is_valid():

            data = form.cleaned_data.copy()

            data.pop("confirm")

            final = request.POST["action"] == "finalize"

            services.save_evaluation(
                request.user,
                reference,
                finalize=final,
                **data
            )

            if final:

                messages.success(
                    request,
                    "Evaluation finalized. Awaiting approval."
                )

                return redirect("evaluation_queue")

            messages.success(
                request,
                "Draft saved."
            )

            return redirect(
                "assess",
                reference=reference
            )

        # Verify assignment and document integrity
        case = services.assigned_evaluation(
            request.user,
            reference
        )

    except ValidationError as exc:

        messages.error(
            request,
            " ".join(exc.messages)
        )

        return redirect("evaluation_queue")

    # Restore previously saved evaluation results
    if form is None:

        form = ScoreForm(
            initial={
                "revision": case.revision,
                "technical": case.technical,
                "financial": case.financial,
                "remarks": case.remarks,
            }
        )

    # Retrieve only assigned submission document versions
    files = DocumentVersion.objects.filter(
        document__submission=case.submission,
        pk__in=[
            pair[0]
            for pair in case.document_versions.values()
        ],
    ).select_related(
        "document"
    ).order_by(
        "document_id"
    )

    return render(
        request,
        "evaluations/assess.html",
        {
            "bid": case.submission,
            "form": form,
            "files": files,
        }
    )