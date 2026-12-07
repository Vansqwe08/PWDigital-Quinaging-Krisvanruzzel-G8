from pathlib import PurePath
from uuid import uuid4

from django.conf import settings
from django.core.validators import MinLengthValidator
from django.db import models
from django.db.models import Q
from django.db.models.functions import Upper

from .storage import PrivateDocumentStorage


def generate_reference_number():
    return f"PWD-{uuid4().hex[:12].upper()}"


def application_document_path(instance, filename):
    extension = PurePath(filename).suffix.lower()
    return (
        f"application_documents/{instance.application.reference_number}/"
        f"{instance.document_type}/{uuid4().hex}{extension}"
    )


class Application(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        UNDER_REVIEW = "under_review", "Under Review"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        NEEDS_RESUBMISSION = "needs_resubmission", "Needs Resubmission"

    ACTIVE_STATUSES = (
        Status.PENDING,
        Status.UNDER_REVIEW,
        Status.NEEDS_RESUBMISSION,
    )

    application_id = models.BigAutoField(primary_key=True)
    applicant = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="pwd_applications",
    )
    reference_number = models.CharField(
        max_length=16,
        unique=True,
        default=generate_reference_number,
        editable=False,
    )
    government_id_number = models.CharField(
        max_length=100,
        validators=[MinLengthValidator(3)],
    )
    disability_type = models.CharField(
        max_length=120,
        validators=[MinLengthValidator(2)],
    )
    additional_information = models.TextField(max_length=2000)
    status = models.CharField(
        max_length=24,
        choices=Status.choices,
        default=Status.PENDING,
    )
    reviewer_comment = models.TextField(blank=True)
    submitted_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="reviewed_pwd_applications",
        null=True,
        blank=True,
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-submitted_at",)
        constraints = [
            models.UniqueConstraint(
                Upper("government_id_number"),
                condition=Q(
                    status__in=("pending", "under_review", "needs_resubmission")
                ),
                name="uniq_active_pwd_gov_id",
            ),
            models.CheckConstraint(
                condition=Q(
                    status__in=(
                        "pending",
                        "under_review",
                        "approved",
                        "rejected",
                        "needs_resubmission",
                    )
                ),
                name="chk_application_valid_status",
            ),
        ]
        indexes = [
            models.Index(
                fields=("applicant", "-submitted_at"),
                name="pwd_applicant_submitted_idx",
            ),
            models.Index(
                fields=("status", "-submitted_at"),
                name="pwd_status_submitted_idx",
            ),
        ]

    def __str__(self):
        return self.reference_number


class ApplicationDocument(models.Model):
    class DocumentType(models.TextChoices):
        GOVERNMENT_ID = "government_id", "Government ID"
        MEDICAL_CERTIFICATE = "medical_certificate", "Medical Certificate"
        PHOTO_2X2 = "photo_2x2", "2x2 Applicant Photo"

    document_id = models.BigAutoField(primary_key=True)
    application = models.ForeignKey(
        Application,
        on_delete=models.CASCADE,
        related_name="documents",
    )
    document_type = models.CharField(max_length=24, choices=DocumentType.choices)
    file = models.FileField(
        storage=PrivateDocumentStorage(),
        upload_to=application_document_path,
    )
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("document_type",)
        constraints = [
            models.UniqueConstraint(
                fields=("application", "document_type"),
                name="uniq_application_doc_type",
            ),
            models.CheckConstraint(
                condition=Q(
                    document_type__in=(
                        "government_id",
                        "medical_certificate",
                        "photo_2x2",
                    )
                ),
                name="chk_application_doc_valid_type",
            ),
        ]

    def __str__(self):
        return f"{self.application.reference_number} - {self.get_document_type_display()}"
