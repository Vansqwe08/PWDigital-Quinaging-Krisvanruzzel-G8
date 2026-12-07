import logging
import mimetypes
from pathlib import PurePath

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from accounts.decorators import role_required

from .forms import (
    DOCUMENT_UPLOAD_FIELDS,
    ApplicationForm,
    ApplicationReviewFilterForm,
    ApplicationReviewForm,
)
from .models import Application, ApplicationDocument

logger = logging.getLogger(__name__)
EDITABLE_STATUSES = (
    Application.Status.PENDING,
    Application.Status.NEEDS_RESUBMISSION,
)


def _save_document_uploads(application, form):
    old_files = []
    for field_name, document_type in DOCUMENT_UPLOAD_FIELDS.items():
        uploaded_file = form.cleaned_data.get(field_name)
        if not uploaded_file:
            continue

        document = form.existing_documents.get(document_type)
        if document:
            if document.file:
                old_files.append((document.file.storage, document.file.name))
            document.file = uploaded_file
            document.save(update_fields=("file",))
        else:
            ApplicationDocument.objects.create(
                application=application,
                document_type=document_type,
                file=uploaded_file,
            )
    return old_files


def _cleanup_files(file_refs):
    failed = False
    for storage, name in file_refs:
        try:
            storage.delete(name)
        except OSError:
            logger.exception("Could not remove stored application document %s", name)
            failed = True
    return failed


def _persist_form(form, applicant):
    application = form.save(commit=False)
    if not application.pk:
        application.applicant = applicant
        application.status = Application.Status.PENDING

    with transaction.atomic():
        application.save()
        form.save_m2m()
        old_files = _save_document_uploads(application, form)
    return application, old_files


def _add_concurrent_duplicate_error(form):
    government_id_number = form.cleaned_data.get("government_id_number")
    if not government_id_number:
        return False
    return Application.objects.filter(
        government_id_number__iexact=government_id_number,
        status__in=Application.ACTIVE_STATUSES,
    ).exclude(pk=form.instance.pk).exists()


def _render_application_form(request, form, *, application=None):
    return render(
        request,
        "applications/application_form.html",
        {
            "form": form,
            "application": application,
            "is_update": application is not None,
        },
    )


@login_required
@role_required("Applicant")
def application_list(request):
    applications = Application.objects.filter(applicant=request.user).select_related(
        "applicant", "reviewed_by"
    )
    return render(
        request,
        "applications/application_list.html",
        {"applications": applications},
    )


@login_required
@role_required("Applicant")
def application_create(request):
    form = ApplicationForm(
        request.POST or None,
        request.FILES or None,
    )
    if request.method == "POST" and form.is_valid():
        try:
            application, old_files = _persist_form(form, request.user)
        except IntegrityError:
            if not _add_concurrent_duplicate_error(form):
                raise
            form.add_error(
                "government_id_number",
                "An active application already exists for this government ID number.",
            )
        else:
            if _cleanup_files(old_files):
                messages.warning(
                    request,
                    "The application was saved, but an older document could not be removed.",
                )
            messages.success(request, "Your application was submitted successfully.")
            return redirect("applications:detail", pk=application.pk)
    if request.method == "POST":
        messages.error(request, "Please correct the highlighted application information.")
    return _render_application_form(request, form)


@login_required
@role_required("Applicant")
def application_detail(request, pk):
    application = get_object_or_404(
        Application.objects.select_related("applicant", "reviewed_by")
        .prefetch_related("documents"),
        pk=pk,
        applicant=request.user,
    )
    return render(
        request,
        "applications/application_detail.html",
        {"application": application},
    )


@login_required
@role_required("LGU_Staff")
def application_review_list(request):
    filter_form = ApplicationReviewFilterForm(request.GET)
    applications = Application.objects.select_related("applicant", "reviewed_by")
    if filter_form.is_valid():
        status = filter_form.cleaned_data["status"]
        search = filter_form.cleaned_data["search"].strip()
        if status:
            applications = applications.filter(status=status)
        if search:
            applications = applications.filter(
                Q(reference_number__icontains=search)
                | Q(applicant__username__icontains=search)
                | Q(applicant__first_name__icontains=search)
                | Q(applicant__last_name__icontains=search)
            )
    return render(
        request,
        "applications/application_review_list.html",
        {
            "applications": applications,
            "filter_form": filter_form,
        },
    )


@login_required
@role_required("LGU_Staff")
def application_review_detail(request, pk):
    if request.method == "POST":
        with transaction.atomic():
            application = get_object_or_404(
                Application.objects.select_for_update(of=("self",))
                .select_related("applicant")
                .prefetch_related("documents"),
                pk=pk,
            )
            if application.status not in (
                Application.Status.PENDING,
                Application.Status.UNDER_REVIEW,
            ):
                raise PermissionDenied

            form = ApplicationReviewForm(request.POST, instance=application)
            if form.is_valid():
                application.status = form.cleaned_data["status"]
                application.reviewer_comment = form.cleaned_data[
                    "reviewer_comment"
                ].strip()
                application.reviewed_by = request.user
                application.reviewed_at = timezone.now()
                application.save()
                messages.success(request, "The application review was saved.")
                return redirect("applications:review_detail", pk=application.pk)
            messages.error(request, "Please correct the review decision.")
    else:
        application = get_object_or_404(
            Application.objects.select_related("applicant", "reviewed_by")
            .prefetch_related("documents"),
            pk=pk,
        )
        if application.status not in (
            Application.Status.PENDING,
            Application.Status.UNDER_REVIEW,
        ):
            form = None
        else:
            form = ApplicationReviewForm(instance=application)

    return render(
        request,
        "applications/application_review_detail.html",
        {
            "application": application,
            "form": form,
        },
    )


@login_required
@role_required("Applicant")
def application_update(request, pk):
    if request.method == "POST":
        try:
            with transaction.atomic():
                application = get_object_or_404(
                    Application.objects.select_for_update(of=("self",))
                    .select_related("applicant")
                    .prefetch_related("documents"),
                    pk=pk,
                    applicant=request.user,
                )
                if application.status not in EDITABLE_STATUSES:
                    messages.error(
                        request, "This application can no longer be modified."
                    )
                    raise PermissionDenied

                form = ApplicationForm(
                    request.POST,
                    request.FILES,
                    instance=application,
                )
                if form.is_valid():
                    if application.status == Application.Status.NEEDS_RESUBMISSION:
                        application.status = Application.Status.PENDING
                    application, old_files = _persist_form(form, request.user)
                    saved = True
                else:
                    saved = False
        except IntegrityError:
            if not _add_concurrent_duplicate_error(form):
                raise
            form.add_error(
                "government_id_number",
                "An active application already exists for this government ID number.",
            )
            saved = False

        if saved:
            if _cleanup_files(old_files):
                messages.warning(
                    request,
                    "Your changes were saved, but an older document could not be removed.",
                )
            messages.success(request, "Your application was updated successfully.")
            return redirect("applications:detail", pk=application.pk)
        messages.error(request, "Please correct the highlighted update information.")
        return _render_application_form(request, form, application=application)

    application = get_object_or_404(
        Application.objects.select_related("applicant").prefetch_related(
            "documents"
        ),
        pk=pk,
        applicant=request.user,
    )
    if application.status not in EDITABLE_STATUSES:
        messages.error(request, "This application can no longer be modified.")
        raise PermissionDenied

    form = ApplicationForm(instance=application)
    return _render_application_form(request, form, application=application)


@login_required
@role_required("Applicant")
def application_delete(request, pk):
    if request.method == "POST":
        with transaction.atomic():
            application = get_object_or_404(
                Application.objects.select_for_update(of=("self",)).prefetch_related(
                    "documents"
                ),
                pk=pk,
                applicant=request.user,
            )
            if application.status != Application.Status.PENDING:
                messages.error(request, "Only pending applications can be deleted.")
                raise PermissionDenied
            file_refs = [
                (document.file.storage, document.file.name)
                for document in application.documents.all()
                if document.file
            ]
            application.delete()
        if _cleanup_files(file_refs):
            messages.warning(
                request,
                "The application was deleted, but one or more uploaded files could not be removed.",
            )
        else:
            messages.success(request, "Your application was deleted.")
        return redirect("applications:list")

    application = get_object_or_404(
        Application.objects.select_related("applicant"),
        pk=pk,
        applicant=request.user,
    )
    if application.status != Application.Status.PENDING:
        messages.error(request, "Only pending applications can be deleted.")
        raise PermissionDenied

    return render(
        request,
        "applications/application_confirm_delete.html",
        {"application": application},
    )


@login_required
def document_download(request, document_id):
    document = get_object_or_404(
        ApplicationDocument.objects.select_related("application"),
        document_id=document_id,
    )
    role_name = getattr(getattr(request.user, "role", None), "role_name", None)
    is_owner = (
        role_name == "Applicant"
        and document.application.applicant_id == request.user.pk
    )
    if not is_owner and role_name != "LGU_Staff":
        raise Http404

    filename = PurePath(document.file.name).name
    content_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    response = FileResponse(
        document.file.open("rb"),
        as_attachment=True,
        filename=filename,
        content_type=content_type,
    )
    response["X-Content-Type-Options"] = "nosniff"
    response["Cache-Control"] = "private, no-store"
    return response
