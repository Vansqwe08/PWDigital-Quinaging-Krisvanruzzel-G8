from django.contrib import admin

from .models import Application


@admin.register(Application)
class ApplicationAdmin(admin.ModelAdmin):
    list_display = (
        "reference_number",
        "applicant",
        "disability_type",
        "status",
        "submitted_at",
    )
    list_filter = ("status", "submitted_at")
    search_fields = (
        "reference_number",
        "government_id_number",
        "applicant__username",
        "applicant__email",
    )
    readonly_fields = (
        "reference_number",
        "applicant",
        "government_id_number",
        "disability_type",
        "additional_information",
        "status",
        "reviewer_comment",
        "submitted_at",
        "updated_at",
        "reviewed_by",
        "reviewed_at",
    )

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
