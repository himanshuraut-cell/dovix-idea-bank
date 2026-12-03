import logging

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST, require_http_methods

from apps.core.flags import is_enabled, require_feature
from apps.core.seo import seo_context

from . import gap_service
from .models import BusinessAudit, BusinessExecution, BusinessGap, GapCategory, Task
from .tasks import run_business_audit

logger = logging.getLogger(__name__)
AUDIT_UNAVAILABLE = ("The audit runner is not running. Start the Celery worker, or set CELERY_TASK_ALWAYS_EAGER=1 "
                     "for local use, then try again.")
FREQUENCIES = [(None, "Never (run audits by hand)"), (7, "Every week"), (14, "Every two weeks"), (30, "Every month")]
SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}


def _owned(request, pk):
    return get_object_or_404(BusinessExecution.objects.select_related("roadmap"), pk=pk, owner=request.user)


def _gap(execution, gap_pk):
    try:
        return BusinessGap.objects.get(pk=gap_pk, execution=execution)
    except BusinessGap.DoesNotExist as exc:
        raise Http404 from exc


@login_required
@require_feature("BUSINESS_GAP_DETECTION")
@require_http_methods(["GET"])
def audit_page(request, pk):
    execution = _owned(request, pk)
    gaps = BusinessGap.objects.filter(execution=execution).select_related("category", "department")
    if request.GET.get("category"):
        gaps = gaps.filter(category__key=request.GET["category"])
    if request.GET.get("severity"):
        gaps = gaps.filter(severity=request.GET["severity"])
    if request.GET.get("status"):
        gaps = gaps.filter(status=request.GET["status"])
    gap_list = sorted(gaps, key=lambda g: (SEVERITY_ORDER.get(g.severity, 9), g.title))
    everything = BusinessGap.objects.filter(execution=execution)
    last_done = BusinessAudit.objects.filter(execution=execution, status=BusinessAudit.Status.SUCCEEDED).first()
    busy = BusinessAudit.objects.filter(execution=execution, status__in=[BusinessAudit.Status.QUEUED,
                                                                         BusinessAudit.Status.RUNNING]).exists()
    context = {
        "execution": execution,
        "gaps": gap_list,
        "stats": {
            "total": everything.count(),
            "critical": everything.filter(severity="critical").count(),
            "high": everything.filter(severity="high").count(),
            "resolved": everything.filter(status="resolved").count(),
            "open": sum(1 for g in everything if g.is_open),
        },
        "last_audit": last_done,
        "history": BusinessAudit.objects.filter(execution=execution)[:10],
        "busy": busy,
        "categories": GapCategory.objects.filter(is_active=True),
        "severities": BusinessGap.Severity.choices,
        "statuses": BusinessGap.Status.choices,
        "filters": {k: request.GET.get(k, "") for k in ("category", "severity", "status")},
        "schedule_enabled": is_enabled("AUTOMATIC_BUSINESS_AUDITS"),
        "frequencies": FREQUENCIES,
        "current_frequency": execution.audit_frequency_days,
        **seo_context("Business audit", noindex=True),
    }
    return render(request, "business/audit.html", context)


@login_required
@require_feature("BUSINESS_GAP_DETECTION")
@require_POST
def audit_run(request, pk):
    execution = _owned(request, pk)
    audit = gap_service.create_audit(execution, trigger="manual")
    if audit is None:
        messages.info(request, "An audit is already running for this business.")
        return redirect("business:audit", pk=execution.pk)
    try:
        run_business_audit.delay(audit.pk)
    except Exception:  # noqa: BLE001 - broker or worker not reachable
        logger.exception("Could not queue business audit %s", audit.pk)
        audit.status = BusinessAudit.Status.FAILED
        audit.error_message = AUDIT_UNAVAILABLE
        audit.finished_at = timezone.now()
        audit.save(update_fields=["status", "error_message", "finished_at", "updated_at"])
        messages.error(request, AUDIT_UNAVAILABLE)
        return redirect("business:audit", pk=execution.pk)
    messages.success(request, "Audit started. Gaps appear here when it finishes.")
    return redirect("business:audit", pk=execution.pk)


@login_required
@require_feature("BUSINESS_GAP_DETECTION")
@require_POST
def audit_schedule(request, pk):
    execution = _owned(request, pk)
    if not is_enabled("AUTOMATIC_BUSINESS_AUDITS"):
        raise Http404
    raw = request.POST.get("frequency", "")
    allowed = {str(value) for value, _ in FREQUENCIES if value}
    if raw in allowed:
        execution.audit_frequency_days = int(raw)
        messages.success(request, "Automatic audits turned on.")
    else:
        execution.audit_frequency_days = None
        messages.success(request, "Automatic audits turned off.")
    execution.save(update_fields=["audit_frequency_days", "updated_at"])
    return redirect("business:audit", pk=execution.pk)


@login_required
@require_feature("BUSINESS_GAP_DETECTION")
@require_http_methods(["GET"])
def gap_detail(request, pk, gap_pk):
    execution = _owned(request, pk)
    gap = _gap(execution, gap_pk)
    context = {
        "execution": execution,
        "gap": gap,
        "links": gap.task_links.select_related("task"),
        "activity": gap.activity.select_related("actor")[:25],
        "candidates": execution.tasks.filter(archived=False).exclude(
            pk__in=gap.task_links.values_list("task_id", flat=True)).order_by("title")[:200],
        "statuses": BusinessGap.Status.choices,
        **seo_context(gap.title, noindex=True),
    }
    return render(request, "business/gap_detail.html", context)


@login_required
@require_feature("BUSINESS_GAP_DETECTION")
@require_POST
def gap_status(request, pk, gap_pk):
    execution = _owned(request, pk)
    gap = _gap(execution, gap_pk)
    action = request.POST.get("status", "")
    try:
        gap_service.set_status(gap, action, actor=request.user, reason=request.POST.get("reason", ""))
    except gap_service.AuditProblem as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, "Gap updated.")
    return redirect("business:gap_detail", pk=execution.pk, gap_pk=gap.pk)


@login_required
@require_feature("BUSINESS_GAP_DETECTION")
@require_POST
def gap_note(request, pk, gap_pk):
    execution = _owned(request, pk)
    gap = _gap(execution, gap_pk)
    text = request.POST.get("note", "").strip()
    if not text:
        messages.error(request, "Write a note before saving.")
    else:
        gap_service.add_note(gap, text, actor=request.user)
        messages.success(request, "Note added.")
    return redirect("business:gap_detail", pk=execution.pk, gap_pk=gap.pk)


@login_required
@require_feature("BUSINESS_GAP_DETECTION")
@require_POST
def gap_convert(request, pk, gap_pk):
    execution = _owned(request, pk)
    gap = _gap(execution, gap_pk)
    task, created = gap_service.convert_to_task(gap, actor=request.user)
    messages.success(request, "Task created from this gap." if created else "This gap already has a task.")
    return redirect("business:task_detail", pk=execution.pk, task_pk=task.pk)


@login_required
@require_feature("BUSINESS_GAP_DETECTION")
@require_POST
def gap_link_task(request, pk, gap_pk):
    execution = _owned(request, pk)
    gap = _gap(execution, gap_pk)
    raw = request.POST.get("task", "")
    if not raw.isdigit():
        messages.error(request, "Choose a task to link.")
        return redirect("business:gap_detail", pk=execution.pk, gap_pk=gap.pk)
    task = get_object_or_404(Task, pk=int(raw), execution=execution)
    try:
        created = gap_service.link_task(gap, task, actor=request.user)
    except gap_service.AuditProblem as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, "Task linked." if created else "That task is already linked.")
    return redirect("business:gap_detail", pk=execution.pk, gap_pk=gap.pk)
