from django.contrib.auth.views import LogoutView
from django.urls import path

from accounts.views import CompanyLogin, account

from documents.views import (
    download_document,
    evaluator_download
)

from companies.views import register

from accounts.staff import staff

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
]