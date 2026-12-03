from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST, require_http_methods

from apps.core.flags import is_enabled, require_feature
from apps.core.seo import seo_context

from .execution_forms import DepartmentForm, ExecutionStartForm
from .execution_logic import (
    ExecutionError,
    add_department,
    can_start,
    set_department_status,
    start_execution,
    update_department,
)
from .department_suggest import MAX_SUGGESTIONS, add_suggestions
from .department_suggest import suggest as suggest_departments
from .models import BusinessDepartment, BusinessExecution, Roadmap


def _owned_execution(request, pk):
    # Owner-only: another user's business is a 404, never a hint that it exists.
    return get_object_or_404(BusinessExecution.objects.select_related("roadmap"), pk=pk, owner=request.user)


def _department_or_404(execution, department_pk):
    try:
        return execution.departments.get(pk=department_pk)
    except BusinessDepartment.DoesNotExist as exc:
        raise Http404 from exc


def _first_error(form):
    for errors in form.errors.values():
        return errors[0]
    return "Check the details and try again."


def _department_fields(form):
    data = form.cleaned_data
    return {
        "name": data["name"],
        "description": data.get("description", ""),
        "icon_class": data.get("icon_class", ""),
        "objectives": data.get("objectives", ""),
    }


@login_required
@require_feature("BUSINESS_EXECUTION")
@require_http_methods(["GET"])
def execution_start(request, roadmap_pk):
    roadmap = get_object_or_404(Roadmap, pk=roadmap_pk, owner=request.user)
    existing = BusinessExecution.objects.filter(roadmap=roadmap).first()
    if existing is not None:
        return redirect("business:execution_workspace", pk=existing.pk)
    try:
        can_start(roadmap)
    except ExecutionError as exc:
        messages.error(request, str(exc))
        return redirect("business:roadmap_detail", pk=roadmap.pk)
    context = {
        "roadmap": roadmap,
        "inputs": roadmap.inputs or {},
        "form": ExecutionStartForm(),
        **seo_context("Start business execution", noindex=True),
    }
    return render(request, "business/execution_start.html", context)


@login_required
@require_feature("BUSINESS_EXECUTION")
@require_POST
def execution_create(request, roadmap_pk):
    roadmap = get_object_or_404(Roadmap, pk=roadmap_pk, owner=request.user)
    form = ExecutionStartForm(request.POST)
    if not form.is_valid():
        messages.error(request, _first_error(form))
        return redirect("business:execution_start", roadmap_pk=roadmap.pk)
    try:
        execution, created = start_execution(
            roadmap,
            request.user,
            business_start_date=form.cleaned_data.get("business_start_date"),
            target_launch_date=form.cleaned_data.get("target_launch_date"),
        )
    except ExecutionError as exc:
        messages.error(request, str(exc))
        return redirect("business:roadmap_detail", pk=roadmap.pk)
    messages.success(request, "Business execution started." if created else "This business is already in execution.")
    return redirect("business:execution_workspace", pk=execution.pk)


@login_required
@require_feature("BUSINESS_EXECUTION")
@require_http_methods(["GET"])
def execution_workspace(request, pk):
    """The business dashboard: summary, progress, money, deadlines and departments for one business."""
    from datetime import date

    from . import execution_dashboard

    execution = _owned_execution(request, pk)
    departments = list(execution.departments.all())
    context = {
        **execution_dashboard.build(execution, date.today()),
        "active_departments": [d for d in departments if d.status == BusinessDepartment.Status.ACTIVE],
        "archived_departments": [d for d in departments if d.status == BusinessDepartment.Status.ARCHIVED],
        "department_enabled": is_enabled("DEPARTMENT_PROGRESS"),
        "finance_enabled": is_enabled("BASIC_FINANCIAL_TRACKING"),
        "gaps_enabled": is_enabled("BUSINESS_GAP_DETECTION"),
        "plan_enabled": is_enabled("DAILY_ACTION_PLAN"),
        "simulator_enabled": is_enabled("FINANCIAL_SIMULATOR"),
        "competitors_enabled": is_enabled("COMPETITOR_MONITORING"),
        "virtual_enabled": is_enabled("VIRTUAL_DEPARTMENTS"),
        "tasks_enabled": is_enabled("TASK_MANAGEMENT"),
        "department_form": DepartmentForm(),
        "switcher": BusinessExecution.objects.filter(owner=request.user).select_related("roadmap"),
        **seo_context(execution.name, noindex=True),
    }
    return render(request, "business/execution_workspace.html", context)


@login_required
@require_feature("DEPARTMENT_PROGRESS")
@require_POST
def department_add(request, pk):
    execution = _owned_execution(request, pk)
    form = DepartmentForm(request.POST)
    if not form.is_valid():
        messages.error(request, _first_error(form))
    else:
        try:
            add_department(execution, **_department_fields(form))
        except ExecutionError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, "Department added.")
    return redirect("business:execution_workspace", pk=execution.pk)


@login_required
@require_feature("DEPARTMENT_PROGRESS")
@require_POST
def department_update(request, pk, department_pk):
    execution = _owned_execution(request, pk)
    department = _department_or_404(execution, department_pk)
    form = DepartmentForm(request.POST)
    if not form.is_valid():
        messages.error(request, _first_error(form))
    else:
        try:
            update_department(department, **_department_fields(form))
        except ExecutionError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, "Department updated.")
    return redirect("business:execution_workspace", pk=execution.pk)


@login_required
@require_feature("DEPARTMENT_PROGRESS")
@require_POST
def department_archive(request, pk, department_pk):
    execution = _owned_execution(request, pk)
    department = _department_or_404(execution, department_pk)
    archive = request.POST.get("action") != "restore"
    set_department_status(department, archived=archive)
    messages.success(request, "Department archived." if archive else "Department restored.")
    return redirect("business:execution_workspace", pk=execution.pk)


@login_required
@require_feature("DEPARTMENT_PROGRESS")
@require_POST
def department_suggest(request, pk):
    execution = _owned_execution(request, pk)
    suggestions, error = suggest_departments(execution)
    if error:
        messages.error(request, error)
        return redirect("business:execution_workspace", pk=execution.pk)
    if not suggestions:
        messages.info(request, "The AI found no new departments to suggest.")
        return redirect("business:execution_workspace", pk=execution.pk)
    return render(request, "business/department_suggestions.html", {
        "execution": execution,
        "suggestions": suggestions,
        **seo_context("Suggested departments", noindex=True),
    })


@login_required
@require_feature("DEPARTMENT_PROGRESS")
@require_POST
def department_suggest_accept(request, pk):
    execution = _owned_execution(request, pk)
    picks = []
    for raw in request.POST.getlist("pick")[:MAX_SUGGESTIONS]:
        if not raw.isdigit():
            continue
        index = int(raw)
        picks.append({
            "name": request.POST.get(f"name_{index}", ""),
            "description": request.POST.get(f"description_{index}", ""),
            "objectives": request.POST.get(f"objectives_{index}", ""),
        })
    added = add_suggestions(execution, picks)
    if added:
        messages.success(request, f"{added} department(s) added.")
    else:
        messages.info(request, "No departments were added. Choose at least one new name.")
    return redirect("business:execution_workspace", pk=execution.pk)
