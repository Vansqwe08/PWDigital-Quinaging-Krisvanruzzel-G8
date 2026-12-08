import warnings
from pathlib import PurePath

from django import forms
from PIL import Image, UnidentifiedImageError

from accounts.forms import BootstrapFormMixin

from .models import Application, ApplicationDocument

MAX_DOCUMENT_SIZE = 5 * 1024 * 1024
ACTIVE_STATUSES = Application.ACTIVE_STATUSES

DOCUMENT_UPLOAD_FIELDS = {
    "government_id_file": ApplicationDocument.DocumentType.GOVERNMENT_ID,
    "medical_certificate_file": ApplicationDocument.DocumentType.MEDICAL_CERTIFICATE,
    "photo_2x2_file": ApplicationDocument.DocumentType.PHOTO_2X2,
}


def validate_document_upload(uploaded_file, allowed_extensions):
    if uploaded_file is None:
        return uploaded_file
    if uploaded_file.size > MAX_DOCUMENT_SIZE:
        raise forms.ValidationError("Each document must be no larger than 5 MB.")

    extension = PurePath(uploaded_file.name).suffix.lower()
    if extension not in allowed_extensions:
        if ".pdf" in allowed_extensions:
            raise forms.ValidationError("Upload a PDF, JPG, JPEG, or PNG file.")
        raise forms.ValidationError("Upload a JPG, JPEG, or PNG image.")

    uploaded_file.seek(0)
    try:
        if extension == ".pdf":
            if not uploaded_file.read(5).startswith(b"%PDF-"):
                raise forms.ValidationError("The uploaded file is not a valid PDF.")
        else:
            expected_format = "PNG" if extension == ".png" else "JPEG"
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                with Image.open(uploaded_file) as image:
                    if image.format != expected_format:
                        raise forms.ValidationError(
                            "The image contents do not match the file extension."
                        )
                    image.verify()
    except forms.ValidationError:
        raise
    except (
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
        OSError,
        UnidentifiedImageError,
    ) as exc:
        raise forms.ValidationError(
            "Upload a valid PDF or image file with matching contents."
        ) from exc
    finally:
        uploaded_file.seek(0)
    return uploaded_file


class ApplicationForm(BootstrapFormMixin, forms.ModelForm):
    government_id_file = forms.FileField(
        label="Valid Government ID",
        help_text="PDF, JPG, JPEG, or PNG; maximum 5 MB.",
        widget=forms.FileInput(attrs={"accept": ".pdf,.jpg,.jpeg,.png"}),
    )
    medical_certificate_file = forms.FileField(
        label="Medical Certificate",
        help_text="PDF, JPG, JPEG, or PNG; maximum 5 MB.",
        widget=forms.FileInput(attrs={"accept": ".pdf,.jpg,.jpeg,.png"}),
    )
    photo_2x2_file = forms.FileField(
        label="2x2 Applicant Photo",
        help_text="JPG, JPEG, or PNG; maximum 5 MB.",
        widget=forms.FileInput(attrs={"accept": ".jpg,.jpeg,.png"}),
    )

    class Meta:
        model = Application
        fields = (
            "government_id_number",
            "disability_type",
            "additional_information",
        )
        widgets = {
            "government_id_number": forms.TextInput(
                attrs={"autocomplete": "off", "maxlength": "100"}
            ),
            "disability_type": forms.TextInput(attrs={"maxlength": "120"}),
            "additional_information": forms.Textarea(
                attrs={"rows": 4, "maxlength": "2000"}
            ),
        }
        help_texts = {
            "government_id_number": (
                "Enter the number exactly as shown on your government-issued ID."
            ),
            "additional_information": (
                "Provide any other information needed to support your application."
            ),
        }

    def __init__(self, *args, applicant=None, **kwargs):
        self.applicant = applicant
        super().__init__(*args, **kwargs)
        self.existing_documents = {}
        if self.instance.pk:
            self.existing_documents = {
                document.document_type: document
                for document in self.instance.documents.all()
            }
        for field_name, document_type in DOCUMENT_UPLOAD_FIELDS.items():
            document = self.existing_documents.get(document_type)
            self.fields[field_name].required = not bool(
                document and document.file
            )
            if document:
                self.fields[field_name].help_text = (
                    "A document is already uploaded. Select a replacement only if needed. "
                    "PDF, JPG, JPEG, or PNG; maximum 5 MB."
                )

    def clean_government_id_number(self):
        value = self.cleaned_data["government_id_number"].strip().upper()
        if not value:
            raise forms.ValidationError("Government ID number is required.")
        if len(value) < 3 or not any(ch.isalnum() for ch in value):
            raise forms.ValidationError(
                "Enter a valid government ID number (at least 3 alphanumeric characters)."
            )
        active_applications = Application.objects.filter(
            government_id_number__iexact=value,
            status__in=ACTIVE_STATUSES,
        )
        if self.instance.pk:
            active_applications = active_applications.exclude(pk=self.instance.pk)
        if active_applications.exists():
            raise forms.ValidationError(
                "An active application already exists for this government ID number."
            )
        return value

    def clean_disability_type(self):
        value = self.cleaned_data["disability_type"].strip()
        if not value:
            raise forms.ValidationError("Disability type is required.")
        if len(value) < 2:
            raise forms.ValidationError("Disability type must be at least 2 characters.")
        return value

    def clean_additional_information(self):
        value = self.cleaned_data["additional_information"].strip()
        if not value:
            raise forms.ValidationError("Additional information is required.")
        return value
    def clean_government_id_file(self):
        return validate_document_upload(
            self.cleaned_data.get("government_id_file"),
            {".pdf", ".jpg", ".jpeg", ".png"},
        )

    def clean_medical_certificate_file(self):
        return validate_document_upload(
            self.cleaned_data.get("medical_certificate_file"),
            {".pdf", ".jpg", ".jpeg", ".png"},
        )

    def clean_photo_2x2_file(self):
        return validate_document_upload(
            self.cleaned_data.get("photo_2x2_file"),
            {".jpg", ".jpeg", ".png"},
        )

    def clean(self):
        cleaned_data = super().clean()
        if not self.instance.pk and self.applicant is not None:
            existing = (
                Application.objects.filter(applicant=self.applicant)
                .exclude(status=Application.Status.REJECTED)
                .order_by("-submitted_at")
                .first()
            )
            if existing:
                if existing.status == Application.Status.APPROVED:
                    raise forms.ValidationError(
                        "You already have an approved PWD application and cannot submit another one."
                    )
                raise forms.ValidationError(
                    "You already have an ongoing PWD application. "
                    "You can only submit a new application if your previous one is rejected."
                )
        if self.instance.pk and self.instance.status not in (
            Application.Status.PENDING,
            Application.Status.NEEDS_RESUBMISSION,
        ):
            raise forms.ValidationError(
                "Only pending or resubmission applications can be modified."
            )
        for field_name, document_type in DOCUMENT_UPLOAD_FIELDS.items():
            existing = self.existing_documents.get(document_type)
            has_existing = bool(existing and existing.file)
            if not cleaned_data.get(field_name) and not has_existing and field_name not in self.errors:
                self.add_error(field_name, "This document is required.")
        return cleaned_data


class ApplicationReviewFilterForm(BootstrapFormMixin, forms.Form):
    status = forms.ChoiceField(
        required=False,
        choices=(("", "All statuses"), *Application.Status.choices),
    )
    search = forms.CharField(
        required=False,
        max_length=100,
        label="Reference or applicant",
    )

    def clean_search(self):
        return self.cleaned_data.get("search", "").strip()


class ApplicationReviewForm(BootstrapFormMixin, forms.ModelForm):
    reviewer_comment = forms.CharField(
        required=False,
        max_length=2000,
        widget=forms.Textarea(attrs={"rows": 4}),
        label="Feedback for applicant",
    )

    class Meta:
        model = Application
        fields = ("status", "reviewer_comment")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        allowed_statuses = {
            Application.Status.PENDING: (
                Application.Status.UNDER_REVIEW,
                Application.Status.APPROVED,
                Application.Status.NEEDS_RESUBMISSION,
                Application.Status.REJECTED,
            ),
            Application.Status.UNDER_REVIEW: (
                Application.Status.APPROVED,
                Application.Status.NEEDS_RESUBMISSION,
                Application.Status.REJECTED,
            ),
        }.get(self.instance.status, ())
        self.fields["status"].choices = [
            choice
            for choice in Application.Status.choices
            if choice[0] in allowed_statuses
        ]

    def clean(self):
        cleaned_data = super().clean()
        if self.instance.pk and self.instance.status not in (
            Application.Status.PENDING,
            Application.Status.UNDER_REVIEW,
        ):
            raise forms.ValidationError(
                "This application has already been finalized and cannot be reviewed again."
            )
        status = cleaned_data.get("status")
        comment = cleaned_data.get("reviewer_comment", "").strip()
        if status in (
            Application.Status.NEEDS_RESUBMISSION,
            Application.Status.REJECTED,
        ) and not comment:
            self.add_error(
                "reviewer_comment",
                "Feedback is required when requesting changes or rejecting an application.",
            )
        return cleaned_data
