from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db.models import OuterRef, Subquery
from django.shortcuts import get_object_or_404, redirect, render

from django.views.decorators.cache import never_cache

from django.views.decorators.http import (
    require_GET,
    require_http_methods
)

from accounts.roles import Role

from evaluations.models import Evaluation
from evaluations.views import guard

from tenders.models import TenderSubmission as Bid

from . import services
from .forms import DecisionForm, PanelForm
from .models import ApprovalStage


def cases(user, buying):

    # Retrieve finalized evaluations awaiting approval
    rows = Evaluation.objects.filter(
        submission__status=Bid.Status.APPROVAL,
        finalized_at__isnull=False,
    ).exclude(
        submission__created_by=user
    ).exclude(
        submission__company__registered_by=user
    ).exclude(
        submission__company__representatives__user=user
    )

    # Procurement officers can assign their own tenders
    if buying:

        return rows.filter(
            submission__tender__created_by=user,
            stages__isnull=True
        )

    # Determine the earliest unfinished approval stage
    pending = ApprovalStage.objects.filter(
        evaluation_id=OuterRef("pk"),
        decision__isnull=True
    ).order_by("level")

    # Restrict committee members to their current stage
    return rows.annotate(
        next_member=Subquery(
            pending.values("approver_id")[:1]
        )
    ).filter(
        next_member=user.pk
    ).exclude(
        officer=user
    ).exclude(
        assigned_by=user
    ).exclude(
        submission__tender__created_by=user
    ).exclude(
        submission__company__reviews__reviewer=user
    )


@never_cache
@require_GET
def queue(request):

    buying = (
        request.session.get("staff_roles")
        == [Role.PROCUREMENT]
    )

    guard(
        request,
        Role.PROCUREMENT if buying else Role.COMMITTEE
    )

    rows = cases(
        request.user,
        buying
    ).select_related(
        "submission__tender",
        "submission__company"
    ).order_by(
        "finalized_at",
        "pk"
    )

    return render(
        request,
        "approvals/queue.html",
        {
            "rows": rows,
            "buying": buying
        }
    )


@never_cache
@require_http_methods(["GET", "POST"])
def panel(request, reference):

    guard(request, Role.PROCUREMENT)

    # Verify tender ownership and eligibility
    case = get_object_or_404(
        cases(request.user, True),
        submission__reference=reference
    )

    form = PanelForm(
        request.POST if request.method == "POST" else None
    )

    if request.method == "POST" and form.is_valid():

        try:

            services.assign_panel(
                request.user,
                reference,
                form.cleaned_data["members"]
            )

        except ValidationError as exc:

            form.add_error(
                None,
                " ".join(exc.messages)
            )

        else:

            messages.success(
                request,
                "Panel assigned. Level 1 can now review."
            )

            return redirect("approval_queue")

    return render(
        request,
        "approvals/review.html",
        {
            "form": form,
            "bid": case.submission,
            "buying": True,
        }
    )


@never_cache
@require_http_methods(["GET", "POST"])
def review(request, reference):

    guard(request, Role.COMMITTEE)

    # Reject access to other members' approval tasks
    get_object_or_404(
        cases(request.user, False),
        submission__reference=reference
    )

    form = (
        DecisionForm(request.POST)
        if request.method == "POST"
        else None
    )

    try:

        if form is not None and form.is_valid():

            data = form.cleaned_data.copy()

            data.pop("confirm")

            # Execute transactional approval decision
            services.decide(
                request.user,
                reference,
                **data
            )

            messages.success(
                request,
                "Decision recorded."
            )

            return redirect("approval_queue")

        # Verify approval order and document integrity
        stage = services.current_stage(
            request.user,
            reference
        )

    except ValidationError as exc:

        messages.error(
            request,
            " ".join(exc.messages)
        )

        return redirect("approval_queue")

    if form is None:

        form = DecisionForm(
            initial={
                "level": stage.level
            }
        )

    return render(
        request,
        "approvals/review.html",
        {
            "form": form,
            "bid": stage.evaluation.submission,
            "case": stage.evaluation,
            "stage": stage,
            "buying": False,
        }
    )