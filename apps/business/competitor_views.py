"""Competitor monitoring pages. Owner-only, behind the COMPETITOR_MONITORING flag."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST, require_http_methods

from apps.core.flags import require_feature
from apps.core.seo import seo_context

from . import competitor_service as service
from .competitor_service import CompetitorProblem
from .models import (
    BusinessExecution,
    Competitor,
    CompetitorAnalysis,
    CompetitorChange,
    CompetitorSnapshot,
    MonitoringSettings,
)


def _owned(request, pk):
    return get_object_or_404(BusinessExecution.objects.select_related("roadmap"), pk=pk, owner=request.user)


def _competitor(execution, competitor_pk):
    return get_object_or_404(Competitor, pk=competitor_pk, execution=execution)


@login_required
@require_feature("COMPETITOR_MONITORING")
@require_http_methods(["GET"])
def competitors_page(request, pk):
    execution = _owned(request, pk)
    rows = []
    for competitor in execution.competitors.all():
        rows.append({
            "competitor": competitor,
            "latest": competitor.snapshots.filter(status=CompetitorSnapshot.Status.OK).first(),
            "significant_changes": competitor.changes.filter(significant=True).count(),
        })
    context = {
        "execution": execution,
        "rows": rows,
        "changes": CompetitorChange.objects.filter(competitor__execution=execution).select_related("competitor")[:20],
        "analysis": CompetitorAnalysis.objects.filter(execution=execution).first(),
        "limits": MonitoringSettings.load(),
        **seo_context("Competitors", noindex=True),
    }
    return render(request, "business/competitors.html", context)


@login_required
@require_feature("COMPETITOR_MONITORING")
@require_POST
def competitor_add(request, pk):
    execution = _owned(request, pk)
    default_days = MonitoringSettings.load().default_check_days
    try:
        days = int(request.POST.get("check_every_days") or default_days)
    except ValueError:
        days = default_days
    days = min(max(days, 1), 90)
    try:
        service.add_competitor(execution, request.POST.get("name", ""), request.POST.get("website", ""),
                               location=request.POST.get("location", ""), check_every_days=days,
                               created_by=request.user)
    except CompetitorProblem as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, "Competitor added. Press Check now to read its website straight away.")
    return redirect("business:competitors", pk=execution.pk)


@login_required
@require_feature("COMPETITOR_MONITORING")
@require_POST
def competitor_check(request, pk, competitor_pk):
    execution = _owned(request, pk)
    competitor = _competitor(execution, competitor_pk)
    snapshot = service.check_competitor(competitor)
    if snapshot is None:
        messages.info(request, f"{competitor.name} was checked recently. Checks are spaced out to be fair to "
                               "the website.")
    elif snapshot.status == CompetitorSnapshot.Status.OK:
        messages.success(request, f"{competitor.name} was read.")
    else:
        messages.error(request, f"{competitor.name} could not be read: {snapshot.message}")
    return redirect("business:competitor_detail", pk=execution.pk, competitor_pk=competitor.pk)


@login_required
@require_feature("COMPETITOR_MONITORING")
@require_http_methods(["GET"])
def competitor_detail(request, pk, competitor_pk):
    execution = _owned(request, pk)
    competitor = _competitor(execution, competitor_pk)
    context = {
        "execution": execution,
        "competitor": competitor,
        "snapshots": competitor.snapshots.all()[:20],
        "changes": competitor.changes.all()[:20],
        "latest": competitor.snapshots.filter(status=CompetitorSnapshot.Status.OK).first(),
        **seo_context(competitor.name, noindex=True),
    }
    return render(request, "business/competitor_detail.html", context)


@login_required
@require_feature("COMPETITOR_MONITORING")
@require_POST
def competitor_delete(request, pk, competitor_pk):
    execution = _owned(request, pk)
    competitor = _competitor(execution, competitor_pk)
    name = competitor.name
    competitor.delete()
    messages.success(request, f"{name} removed. Its history was removed with it.")
    return redirect("business:competitors", pk=execution.pk)


@login_required
@require_feature("COMPETITOR_MONITORING")
@require_POST
def competitor_discover(request, pk):
    execution = _owned(request, pk)
    try:
        added = service.discover(execution)
    except CompetitorProblem as exc:
        messages.error(request, str(exc))
    else:
        if added:
            messages.success(request, f"{added} competitor(s) suggested. Each stays unverified until its website is read.")
        else:
            messages.info(request, "No new competitors were suggested.")
    return redirect("business:competitors", pk=execution.pk)


@login_required
@require_feature("COMPETITOR_MONITORING")
@require_POST
def competitor_analyse(request, pk):
    execution = _owned(request, pk)
    try:
        service.analyse(execution, user=request.user)
    except CompetitorProblem as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, "Competitor review ready.")
    return redirect("business:competitors", pk=execution.pk)
