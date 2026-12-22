from django.contrib.auth.views import LogoutView
from django.urls import path

from accounts.views import CompanyLogin, account

from documents.views import (
    download_document,
    evaluator_download
)

from companies.views import register

from accounts.staff import staff

from companies import reviews

from companies import portal

from accounts.administration import administration

from tenders import views as tv

from evaluations import views as ev

from approvals import views as av

from audit import views as audit_views

from accounts import recovery

urlpatterns = [

    path("staff/", staff, name="staff"),

    path("register/", register, name="register"),
    # Authentication
    path(
        "",
        CompanyLogin.as_view(),
        name="login"
    ),

    path(
        "account/",
        account,
        name="account"
    ),

    path(
        "logout/",
        LogoutView.as_view(),
        name="logout"
    ),

    # Company document download
    path(
        "documents/<int:document_id>/download/",
        download_document,
        name="download_document"
    ),

    # Evaluation document download
    path(
        "evaluations/<uuid:reference>/documents/<int:document_id>/",
        evaluator_download,
        name="evaluator_download"
    ),

    # Procurement dashboard
    path(
        "procurement/",
        reviews.dashboard,
        name="procurement"
    ),

    # Company registration review
    path(
        "procurement/registrations/<int:pk>/",
        reviews.review,
        name="review"
    ),

    # Secure registration document download
    path(
        "procurement/registrations/<int:pk>/files/<int:version_id>/",
        reviews.review_file,
        name="review_file"
    ),


        # Approved company dashboard
    path(
        "companies/<int:pk>/",
        portal.workspace,
        name="workspace"
    ),

    # Representative access request
    path(
        "companies/apply/",
        portal.apply,
        name="apply"
    ),

    # Independent representative authorization
    path(
        "procurement/access/",
        portal.access_reviews,
        name="access_reviews"
    ),

        # System administration
    path(
        "administration/",
        administration,
        name="administration"
    ),


        # Procurement tender management
    path(
        "procurement/tenders/",
        tv.manage,
        name="manage_tenders"
    ),

    # Tender publication and cancellation
    path(
        "procurement/tenders/<int:pk>/status/",
        tv.transition,
        name="tender_status"
    ),

    # Company tender opportunities
    path(
        "companies/<int:pk>/tenders/",
        tv.board,
        name="tender_board"
    ),

    # Create or resume application
    path(
        "companies/<int:pk>/tenders/<int:tender_id>/begin/",
        tv.begin,
        name="begin_bid"
    ),

    # Application and submission receipt
    path(
        "companies/<int:pk>/bids/<uuid:ref>/",
        tv.bid_page,
        name="bid"
    ),

        # Evaluation assignment and dashboard
    path(
        "evaluations/",
        ev.queue,
        name="evaluation_queue"
    ),

    # Assign evaluation officer
    path(
        "evaluations/<uuid:reference>/assign/",
        ev.assign,
        name="assign_evaluator"
    ),

    # Technical and financial assessment
    path(
        "evaluations/<uuid:reference>/",
        ev.assess,
        name="assess"
    ),

        # Approval dashboard
    path(
        "approvals/",
        av.queue,
        name="approval_queue"
    ),

    # Three-level committee assignment
    path(
        "approvals/<uuid:reference>/panel/",
        av.panel,
        name="assign_panel"
    ),

    # Committee approval decision
    path(
        "approvals/<uuid:reference>/review/",
        av.review,
        name="approval_review"
    ),


        # Restricted administrative audit dashboard
    path(
        "administration/audit/",
        audit_views.dashboard,
        name="audit_dashboard"
    ),

        # Password recovery request
    path(
        "recover/",
        recovery.request_reset,
        name="reset_request"
    ),

    # Password recovery completion
    path(
        "recover/done/",
        recovery.done,
        name="reset_done"
    ),

    # Password reset confirmation
    path(
        "recover/<int:job_id>/",
        recovery.confirm,
        name="reset_confirm"
    ),


]