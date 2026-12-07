from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.shortcuts import render
from django.views.decorators.http import require_GET

from accounts.decorators import role_required

from applications.models import Application


@login_required
@role_required("Applicant")
@require_GET
def applicant_dashboard(request):
    return render(request, "dashboard/applicant_dashboard.html")


@login_required
@role_required("Applicant")
@require_GET
def applicant_health_access(request):
    return render(request, "dashboard/applicant_health_access.html")


@login_required
@role_required("Applicant")
@require_GET
def applicant_qr_code(request):
    return render(request, "dashboard/applicant_qr_code.html")


@login_required
@role_required("LGU_Staff")
@require_GET
def lgu_dashboard(request):
    counts = Application.objects.aggregate(
        pending_count=Count(
            "application_id",
            filter=Q(status=Application.Status.PENDING),
        ),
        under_review=Count(
            "application_id",
            filter=Q(status=Application.Status.UNDER_REVIEW),
        ),
    )
    return render(request, "dashboard/lgu_dashboard.html", counts)


@login_required
@role_required("Partner")
@require_GET
def partner_dashboard(request):
    return render(request, "dashboard/partner_dashboard.html")


@login_required
@role_required("Admin")
@require_GET
def admin_dashboard(request):
    return render(request, "dashboard/admin_dashboard.html")
