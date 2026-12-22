import json

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.signing import Signer
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from accounts.roles import Role, require_role
from companies.services import require_submission_access
from documents.models import Document
from documents.services import upload_batch

from . import services
from .forms import BidForm, TenderForm
from .models import Tender, TenderCategory
from .models import TenderSubmission as Bid


def procurement(request):

    # Require an authenticated procurement MFA session
    if request.session.get("staff_roles") != [Role.PROCUREMENT]:

        raise PermissionDenied

    require_role(
        request.user,
        Role.PROCUREMENT
    )


@never_cache
@require_http_methods(["GET", "POST"])
def manage(request):

    procurement(request)

    form = TenderForm(
        request.POST if request.method == "POST" else None
    )

    if request.method == "POST" and form.is_valid():

        data = form.cleaned_data.copy()

        try:

            services.create_tender(
                request.user,
                category_id=data.pop("category").pk,
                **data
            )

        except ValidationError as exc:

            form.add_error(
                None,
                " ".join(exc.messages)
            )

        except (
            TenderCategory.DoesNotExist,
            IntegrityError
        ):

            form.add_error(
                None,
                "Check the category and unique reference."
            )

        else:

            messages.success(
                request,
                "Draft created. Review it before publishing."
            )

            return redirect("manage_tenders")

    # Restrict management to the tender creator
    rows = request.user.created_tenders.select_related(
        "category"
    ).order_by("-pk")

    return render(
        request,
        "tenders/manage.html",
        {
            "form": form,
            "rows": rows
        }
    )


@require_POST
def transition(request, pk):

    procurement(request)

    try:

        services.change_tender_status(
            request.user,
            pk,
            request.POST.get("status")
        )

    except Tender.DoesNotExist:

        raise PermissionDenied

    except ValidationError as exc:

        messages.error(
            request,
            " ".join(exc.messages)
        )

    else:

        messages.success(
            request,
            "Tender status updated."
        )

    return redirect("manage_tenders")



@never_cache
@require_GET
def board(request, pk):

    company = require_submission_access(
        request.user,
        pk
    )

    now = timezone.now()

    # Display currently available published tenders
    rows = Tender.objects.filter(
        status="published",
        opens_at__lte=now,
        closes_at__gt=now
    ).select_related(
        "category"
    ).order_by("closes_at")

    # Retrieve applications belonging to this representative
    bids = company.submissions.filter(
        created_by=request.user
    ).select_related("tender")

    return render(
        request,
        "tenders/board.html",
        {
            "company": company,
            "rows": rows,
            "bids": bids.order_by("-pk")
        }
    )


@require_POST
@transaction.atomic
def begin(request, pk, tender_id):

    company = require_submission_access(
        request.user,
        pk,
        lock=True
    )

    tender = get_object_or_404(
        Tender,
        pk=tender_id,
        status="published"
    )

    # Resume an existing draft when available
    bid = company.submissions.filter(
        tender=tender,
        created_by=request.user,
        status="draft"
    ).first()

    if not bid:

        try:

            bid = services.save_draft(
                request.user,
                pk,
                tender.pk,
                "",
                None
            )

        except ValidationError as exc:

            messages.error(
                request,
                " ".join(exc.messages)
            )

            return redirect(
                "tender_board",
                pk=pk
            )

    return redirect(
        "bid",
        pk=pk,
        ref=bid.reference
    )




def snapshot(bid):

    files = []

    for doc in bid.documents.order_by("pk"):

        version = doc.versions.order_by(
            "-version"
        ).first()

        if version:

            files.append(
                (doc, version)
            )

    # Identify the exact saved application state
    state = [
        str(bid.reference),
        bid.proposal,
        str(bid.amount),

        [
            [v.pk, v.sha256]
            for doc, v in files
        ],
    ]

    revision = Signer(
        salt="trms.bid"
    ).signature(
        json.dumps(state)
    )

    return files, revision



def process(request, pk, ref):

    actor = request.user

    with upload_batch() as store:

        company = require_submission_access(
            actor,
            pk,
            lock=True
        )

        bid = get_object_or_404(
            Bid.objects.select_for_update(),
            company=company,
            created_by=actor,
            reference=ref
        )

        # Return an existing receipt for an already submitted bid
        if bid.submitted_at:

            return redirect(
                "bid",
                pk=pk,
                ref=ref
            )

        files, revision = snapshot(bid)

        # Reject outdated application data
        if request.POST.get("revision") != revision:

            raise ValidationError(
                "Draft changed. Review the latest saved version."
            )

        action = request.POST.get("action")

        if action == "submit":

            services.submit_draft(
                actor,
                pk,
                ref
            )

        elif action == "save":

            form = BidForm(
                bid,
                request.POST,
                request.FILES
            )

            if not form.is_valid():

                return render(
                    request,
                    "tenders/bid.html",
                    {
                        "bid": bid,
                        "files": files,
                        "revision": revision,
                        "form": form
                    }
                )

            data = form.cleaned_data

            # Save proposal and financial quotation
            services.save_draft(
                actor,
                pk,
                bid.tender_id,
                data["proposal"],
                data["amount"],
                reference=ref
            )

            # Upload or replace proposal document
            if data["offer"]:

                store(
                    actor,
                    pk,
                    Document.Kind.PROPOSAL,
                    data["offer"],
                    reference=ref
                )

            # Upload or replace supporting document
            if data["evidence"]:

                store(
                    actor,
                    pk,
                    Document.Kind.SUPPORTING,
                    data["evidence"],
                    reference=ref,
                    supporting_id=getattr(
                        data["replace"],
                        "pk",
                        None
                    )
                )

        else:

            raise PermissionDenied

    if action == "save":

        messages.success(
            request,
            "Draft saved. New files must pass inspection."
        )

    return redirect(
        "bid",
        pk=pk,
        ref=ref
    )



@never_cache
@require_http_methods(["GET", "POST"])
@sensitive_post_parameters()
def bid_page(request, pk, ref):

    if request.method == "POST":

        try:

            return process(
                request,
                pk,
                ref
            )

        except ValidationError as exc:

            messages.error(
                request,
                " ".join(exc.messages)
            )

        except (OSError, IntegrityError):

            messages.error(
                request,
                "Could not save. Check your files and retry."
            )

        return redirect(
            "bid",
            pk=pk,
            ref=ref
        )

    company = require_submission_access(
        request.user,
        pk
    )

    bid = get_object_or_404(
        company.submissions,
        reference=ref,
        created_by=request.user
    )

    files, revision = snapshot(bid)

    review = request.GET.get("review") == "1"

    # Check final submission eligibility
    ready = (
        review
        and not bid.submitted_at
        and bid.tender.is_open()
        and bool(bid.proposal.strip())
        and bid.amount is not None
        and services.documents_cleared(bid)
    )

    return render(
        request,
        "tenders/bid.html",
        {
            "bid": bid,
            "files": files,
            "revision": revision,
            "review": review,
            "ready": ready,

            "form": BidForm(
                bid,
                initial={
                    "proposal": bid.proposal,
                    "amount": bid.amount
                }
            ),
        }
    )