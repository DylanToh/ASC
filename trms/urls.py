from django.contrib import admin
from django.urls import path

from documents.views import download_document


urlpatterns = [

    path(
        "admin/",
        admin.site.urls
    ),

    path(
        "documents/<int:document_id>/download/",
        download_document,
        name="download_document"
    ),
]