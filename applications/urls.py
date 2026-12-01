from django.urls import path

from . import views

app_name = "applications"

urlpatterns = [
    path("review/", views.application_review_list, name="review_list"),
    path(
        "review/<int:pk>/",
        views.application_review_detail,
        name="review_detail",
    ),
    path("", views.application_list, name="list"),
    path("new/", views.application_create, name="create"),
    path("<int:pk>/", views.application_detail, name="detail"),
    path("<int:pk>/edit/", views.application_update, name="update"),
    path("<int:pk>/delete/", views.application_delete, name="delete"),
    path(
        "documents/<int:document_id>/download/",
        views.document_download,
        name="document_download",
    ),
]
