import logging
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST, require_http_methods

from apps.core.flags import is_enabled, require_feature
from apps.core.seo import seo_context

from .models import (
    BusinessDepartment,
    BusinessExecution,
    DepartmentWork,
    Roadmap,
    Task,
    TaskActivity,
    TaskDependency,
    TaskGenerationJob,
    VirtualDepartment,
)
from .progress import counts, department_progress, phase_progress, readiness
from .task_forms import TaskForm
from .task_rules import (
    ConfirmationRequired,
    TaskRuleError,
    add_dependency,
    approve_drafts,
    change_status,
    remove_dependency,
    set_archived,
    unmet_prerequisites,
    ALLOWED_TRANSITIONS,
)

logger = logging.getLogger(__name__)
PAGE_SIZE = 25
SORTS = {"due": "due_date", "priority": "priority", "title": "title", "status": "status", "phase": "phase_number"}
PRIORITY_RANK = {"critical": 0, "high": 1, "medium": 2, "low": 3}
GENERATION_UNAVAILABLE = ("Task generation is not running. Start the Celery worker, or set "
                          "CELERY_TASK_ALWAYS_EAGER=1 for local use, then try again.")


def _execution(request, pk):
    return get_object_or_404(BusinessExecution.objects.select_related("roadmap"), pk=pk, owner=request.user)


def _task(execution, task_pk):
    try:
        return execution.tasks.get(pk=task_pk)
    except Task.DoesNotExist as exc:
        raise Http404 from exc


def _back(execution):
    return redirect("business:tasks", pk=execution.pk)


def _error_text(exc):
    return str(exc)


@login_required
@require_feature("TASK_MANAGEMENT")
@require_http_methods(["GET"])
def tasks_list(request, pk):
    execution = _execution(request, pk)
    params = request.GET
    view = params.get("view", "list")
    qs = execution.tasks.select_related("department").exclude(status=Task.Status.DRAFT)
    if params.get("archived") == "1":
        qs = qs.filter(archived=True)
    else:
        qs = qs.filter(archived=False)

    query = params.get("q", "").strip()
    if query:
        qs = qs.filter(Q(title__icontains=query) | Q(description__icontains=query))
    if params.get("phase"):
        qs = qs.filter(phase_number=params["phase"])
    if params.get("department"):
        qs = qs.filter(department_id=params["department"])
    if params.get("priority"):
        qs = qs.filter(priority=params["priority"])
    if params.get("status"):
        qs = qs.filter(status=params["status"])
    today = timezone.localdate()
    due = params.get("due", "")
    if due == "overdue":
        qs = qs.filter(due_date__lt=today).exclude(status__in=[Task.Status.COMPLETED, Task.Status.NOT_APPLICABLE])
    elif due == "week":
        qs = qs.filter(due_date__gte=today, due_date__lte=today + timedelta(days=7))
    elif due == "none":
        qs = qs.filter(due_date__isnull=True)

    sort = params.get("sort", "due")
    field = SORTS.get(sort.lstrip("-"), "due_date")
    descending = sort.startswith("-")
    qs = qs.order_by(("-" if descending else "") + field, "title")

    tasks = list(qs)
    kanban = [
        {"status": status, "label": label, "tasks": [t for t in tasks if t.status == status]}
        for status, label in [(Task.Status.PENDING, "Pending"), (Task.Status.IN_PROGRESS, "In progress"),
                              (Task.Status.BLOCKED, "Blocked"), (Task.Status.COMPLETED, "Completed")]
    ]
    page = Paginator(tasks, PAGE_SIZE).get_page(params.get("page"))
    stats = counts(execution.tasks.all(), today=today)
    context = {
        "execution": execution,
        "roadmap": execution.roadmap,
        "page": page,
        "view": "kanban" if view == "kanban" else "list",
        "kanban": kanban,
        "stats": stats,
        "readiness": readiness(execution),
        "departments": BusinessDepartment.objects.filter(execution=execution, status=BusinessDepartment.Status.ACTIVE),
        "priorities": Task.Priority.choices,
        "statuses": [(s.value, s.label) for s in Task.Status if s != Task.Status.DRAFT],
        "filters": {k: params.get(k, "") for k in ("q", "phase", "department", "priority", "status", "due", "sort")},
        "archived_view": params.get("archived") == "1",
        "open_add": params.get("add") == "1",
        "form": TaskForm(execution=execution),
        "draft_count": stats["drafts"],
        # Every business of this user, newest first, so the page can switch between them.
        "switcher": BusinessExecution.objects.filter(owner=request.user).select_related("roadmap")
        .order_by("-roadmap__created_at", "-pk"),
        **seo_context("Tasks", noindex=True),
    }
    return render(request, "business/tasks_list.html", context)


@login_required
@require_feature("TASK_MANAGEMENT")
@require_POST
def task_create(request, pk):
    execution = _execution(request, pk)
    form = TaskForm(request.POST, execution=execution)
    if not form.is_valid():
        messages.error(request, _first_error(form))
        return _back(execution)
    task = form.apply_to(Task(execution=execution, status=Task.Status.PENDING))
    task.save()
    TaskActivity.objects.create(execution=execution, actor=request.user, task=task, action="task_created",
                                detail=task.title)
    messages.success(request, "Task created.")
    return redirect("business:task_detail", pk=execution.pk, task_pk=task.pk)


def _first_error(form):
    for errors in form.errors.values():
        return errors[0]
    return "Check the details and try again."


@login_required
@require_feature("TASK_MANAGEMENT")
@require_http_methods(["GET"])
def task_detail(request, pk, task_pk):
    execution = _execution(request, pk)
    task = _task(execution, task_pk)
    prereqs = list(task.dependencies.select_related("prerequisite"))
    dependents = list(task.dependents.select_related("task"))
    initial = {
        "title": task.title, "description": task.description,
        "phase_number": str(task.phase_number or ""), "department": task.department_id,
        "priority": task.priority, "start_date": task.start_date, "due_date": task.due_date,
        "estimated_duration_days": task.estimated_duration_days, "estimated_cost": task.estimated_cost,
        "actual_cost": task.actual_cost, "required_resources": task.required_resources,
        "completion_criteria": task.completion_criteria, "expected_outcome": task.expected_outcome,
        "recommended_steps": task.recommended_steps, "version": task.version,
    }
    context = {
        "execution": execution,
        "task": task,
        "form": TaskForm(initial=initial, execution=execution),
        "prerequisites": prereqs,
        "dependents": dependents,
        "unmet": unmet_prerequisites(task) if task.status != Task.Status.DRAFT else [],
        "transitions": sorted(ALLOWED_TRANSITIONS.get(task.status, set()), key=lambda s: s),
        "candidates": execution.tasks.exclude(pk=task.pk).exclude(archived=True).order_by("title"),
        "attachments": task.attachments.all(),
        "virtual_enabled": is_enabled("VIRTUAL_DEPARTMENTS"),
        "ai_departments": VirtualDepartment.objects.filter(is_enabled=True),
        "task_works": DepartmentWork.objects.filter(task=task).select_related("department")[:3],
        "activity": TaskActivity.objects.filter(execution=execution, task=task)[:20],
        "dependency_enabled": True,
        "dependency_kinds": TaskDependency.Kind.choices,
        "is_overdue": bool(task.due_date and task.due_date < timezone.localdate() and task.status not in
                           (Task.Status.COMPLETED, Task.Status.NOT_APPLICABLE)),
        **seo_context(task.title, noindex=True),
    }
    return render(request, "business/task_detail.html", context)


@login_required
@require_feature("TASK_MANAGEMENT")
@require_POST
def task_update(request, pk, task_pk):
    execution = _execution(request, pk)
    task = _task(execution, task_pk)
    form = TaskForm(request.POST, execution=execution)
    if not form.is_valid():
        messages.error(request, _first_error(form))
        return redirect("business:task_detail", pk=execution.pk, task_pk=task.pk)
    posted_version = form.cleaned_data.get("version")
    if posted_version is not None and posted_version != task.version:
        messages.error(request, "This task was changed by someone else while you were editing. Reload and try again.")
        return redirect("business:task_detail", pk=execution.pk, task_pk=task.pk)
    form.apply_to(task)
    if task.ai_generated:
        task.user_edited = True
    task.version += 1
    task.save()
    TaskActivity.objects.create(execution=execution, actor=request.user, task=task, action="task_edited",
                               detail=task.title)
    messages.success(request, "Task saved.")
    return redirect("business:task_detail", pk=execution.pk, task_pk=task.pk)


@login_required
@require_feature("TASK_MANAGEMENT")
@require_POST
def task_status(request, pk, task_pk):
    execution = _execution(request, pk)
    task = _task(execution, task_pk)
    try:
        change_status(task, request.POST.get("status", ""), actor=request.user)
    except TaskRuleError as exc:
        messages.error(request, _error_text(exc))
    else:
        messages.success(request, "Status updated.")
    return redirect(request.POST.get("next") or reverse("business:task_detail", args=[execution.pk, task.pk]))


@login_required
@require_feature("TASK_MANAGEMENT")
@require_POST
def task_note(request, pk, task_pk):
    execution = _execution(request, pk)
    task = _task(execution, task_pk)
    text = request.POST.get("note", "").strip()
    if not text:
        messages.error(request, "Write a note before saving.")
    elif len(text) > 1000:
        messages.error(request, "Keep notes under 1000 characters.")
    else:
        stamp = timezone.localtime().strftime("%d %b %Y %H:%M")
        task.notes = (task.notes + "\n" if task.notes else "") + f"[{stamp}] {text}"
        task.save(update_fields=["notes", "updated_at"])
        messages.success(request, "Note added.")
    return redirect("business:task_detail", pk=execution.pk, task_pk=task.pk)


@login_required
@require_feature("TASK_MANAGEMENT")
@require_POST
def task_archive(request, pk, task_pk):
    execution = _execution(request, pk)
    task = _task(execution, task_pk)
    archive = request.POST.get("action") != "restore"
    set_archived(task, archive, actor=request.user)
    messages.success(request, "Task archived." if archive else "Task restored.")
    return redirect("business:tasks", pk=execution.pk)


@login_required
@require_feature("TASK_DEPENDENCIES")
@require_POST
def dependency_add(request, pk, task_pk):
    execution = _execution(request, pk)
    task = _task(execution, task_pk)
    raw = request.POST.get("prerequisite", "")
    if not raw.isdigit():
        messages.error(request, "Choose the task this one should wait for.")
        return redirect("business:task_detail", pk=execution.pk, task_pk=task.pk)
    prerequisite = _task(execution, int(raw))
    kind = request.POST.get("kind", TaskDependency.Kind.MANDATORY)
    if kind not in TaskDependency.Kind.values:
        kind = TaskDependency.Kind.MANDATORY
    try:
        add_dependency(task, prerequisite, kind=kind, description=request.POST.get("description", "")[:300],
                       actor=request.user)
    except TaskRuleError as exc:
        messages.error(request, _error_text(exc))
    else:
        messages.success(request, "Dependency added.")
    return redirect("business:task_detail", pk=execution.pk, task_pk=task.pk)


@login_required
@require_feature("TASK_DEPENDENCIES")
@require_POST
def dependency_remove(request, pk, dependency_pk):
    execution = _execution(request, pk)
    try:
        dep = TaskDependency.objects.select_related("task", "prerequisite").get(pk=dependency_pk,
                                                                             task__execution=execution)
    except TaskDependency.DoesNotExist as exc:
        raise Http404 from exc
    task_pk = dep.task_id
    try:
        remove_dependency(dep, confirmed=request.POST.get("confirm") == "yes", actor=request.user)
    except ConfirmationRequired as exc:
        messages.warning(request, str(exc))
    except TaskRuleError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, "Dependency removed.")
    return redirect("business:task_detail", pk=execution.pk, task_pk=task_pk)


# ---------------------------------------------------------------------------
# AI drafts and generation
# ---------------------------------------------------------------------------
@login_required
@require_feature("TASK_MANAGEMENT")
@require_http_methods(["GET"])
def drafts_page(request, pk):
    execution = _execution(request, pk)
    drafts = list(execution.tasks.filter(status=Task.Status.DRAFT, archived=False).select_related("department")
                  .order_by("phase_number", "title"))
    phases = []
    progress = {row["number"]: row for row in phase_progress(execution)}
    roadmap_phases = {p.phase_number: p for p in execution.roadmap.phases.all()}
    for number in range(1, 6):
        jobs = TaskGenerationJob.objects.filter(execution=execution, phase_number=number)
        latest = jobs.first()
        phases.append({
            "number": number,
            "name": progress[number]["name"],
            "roadmap_ready": bool(roadmap_phases.get(number) and roadmap_phases[number].status == "succeeded"),
            "latest": latest,
            "busy": jobs.filter(status__in=[TaskGenerationJob.Status.QUEUED, TaskGenerationJob.Status.RUNNING]).exists(),
            "draft_count": sum(1 for d in drafts if d.phase_number == number),
        })
    context = {
        "execution": execution,
        "drafts": drafts,
        "phases": phases,
        "recent_jobs": TaskGenerationJob.objects.filter(execution=execution)[:10],
        **seo_context("Review AI tasks", noindex=True),
    }
    return render(request, "business/task_drafts.html", context)


@login_required
@require_feature("TASK_MANAGEMENT")
@require_POST
def drafts_approve(request, pk):
    execution = _execution(request, pk)
    ids = [int(i) for i in request.POST.getlist("task") if i.isdigit()]
    if request.POST.get("all_phase", "").isdigit():
        phase = int(request.POST["all_phase"])
        selected = list(execution.tasks.filter(status=Task.Status.DRAFT, phase_number=phase, archived=False))
    else:
        selected = list(execution.tasks.filter(pk__in=ids, status=Task.Status.DRAFT, archived=False))
    if not selected:
        messages.info(request, "No draft tasks were selected.")
    else:
        count = approve_drafts(selected, actor=request.user)
        messages.success(request, f"{count} task(s) approved.")
    return redirect("business:task_drafts", pk=execution.pk)


@login_required
@require_feature("TASK_MANAGEMENT")
@require_POST
def drafts_reject(request, pk, task_pk):
    execution = _execution(request, pk)
    task = _task(execution, task_pk)
    if task.status != Task.Status.DRAFT:
        messages.error(request, "Only draft tasks can be rejected here.")
    else:
        TaskActivity.objects.create(execution=execution, actor=request.user, action="draft_rejected",
                                    detail=task.title)
        task.delete()
        messages.success(request, "Draft removed.")
    return redirect("business:task_drafts", pk=execution.pk)


@login_required
@require_feature("TASK_MANAGEMENT")
@require_POST
def generate_tasks(request, pk, phase):
    from .tasks import generate_phase_tasks

    execution = _execution(request, pk)
    if phase not in range(1, 6):
        raise Http404
    roadmap_phase = execution.roadmap.phases.filter(phase_number=phase).first()
    if roadmap_phase is None or roadmap_phase.status != "succeeded":
        messages.error(request, "Generate this roadmap phase before creating its tasks.")
        return redirect("business:task_drafts", pk=execution.pk)
    if TaskGenerationJob.objects.filter(execution=execution, phase_number=phase,
                                        status__in=[TaskGenerationJob.Status.QUEUED,
                                                    TaskGenerationJob.Status.RUNNING]).exists():
        messages.info(request, f"Tasks for phase {phase} are already being generated.")
        return redirect("business:task_drafts", pk=execution.pk)
    job = TaskGenerationJob.objects.create(execution=execution, phase_number=phase)
    try:
        generate_phase_tasks.delay(job.pk)
    except Exception:  # noqa: BLE001 - broker or worker not reachable
        logger.exception("Could not queue task generation job %s", job.pk)
        job.status = TaskGenerationJob.Status.FAILED
        job.error_message = GENERATION_UNAVAILABLE
        job.finished_at = timezone.now()
        job.save(update_fields=["status", "error_message", "finished_at", "updated_at"])
        messages.error(request, GENERATION_UNAVAILABLE)
        return redirect("business:task_drafts", pk=execution.pk)
    messages.success(request, f"Generating tasks for phase {phase}. Drafts appear here when ready.")
    return redirect("business:task_drafts", pk=execution.pk)
