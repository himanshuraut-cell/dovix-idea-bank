"""Deterministic task rules: status transitions, dependency blocking and cycle detection.

Django enforces these rules. AI may suggest tasks and dependencies, but nothing becomes active
without passing through these functions.
"""
from collections import deque
from datetime import date

from django.db import transaction
from django.utils import timezone

from .models import Task, TaskActivity, TaskDependency

S = Task.Status
DONE_STATES = (S.COMPLETED, S.NOT_APPLICABLE)

# Manual status changes. Blocked is set automatically from dependencies, never chosen by hand.
ALLOWED_TRANSITIONS = {
    S.DRAFT: {S.PENDING, S.NOT_APPLICABLE},
    S.PENDING: {S.IN_PROGRESS, S.COMPLETED, S.NOT_APPLICABLE},
    S.IN_PROGRESS: {S.PENDING, S.COMPLETED, S.NOT_APPLICABLE},
    S.BLOCKED: {S.NOT_APPLICABLE},
    S.COMPLETED: {S.IN_PROGRESS, S.PENDING},
    S.NOT_APPLICABLE: {S.PENDING},
}


class TaskRuleError(Exception):
    """A rule prevented the change. The message is safe to show users."""


class ConfirmationRequired(TaskRuleError):
    """A change that removes an important dependency needs an explicit confirmation."""


# ---------------------------------------------------------------------------
# Graph helpers (pure functions over {task_id: set(prerequisite_ids)})
# ---------------------------------------------------------------------------
def would_create_cycle(graph, task_id, prerequisite_id):
    """True if task -> prerequisite would close a loop: the prerequisite already leads back to the task."""
    if task_id == prerequisite_id:
        return True
    seen = set()
    queue = deque([prerequisite_id])
    while queue:
        current = queue.popleft()
        if current == task_id:
            return True
        if current in seen:
            continue
        seen.add(current)
        queue.extend(graph.get(current, ()))
    return False


def find_cycle(graph):
    """Return one cycle as a list of task ids, or None. Depth-first search, deterministic order."""
    WHITE, GREY, BLACK = 0, 1, 2
    colour = {node: WHITE for node in graph}
    parent = {}

    for start in sorted(graph):
        if colour.get(start, WHITE) != WHITE:
            continue
        stack = [(start, iter(sorted(graph.get(start, ()))))]
        colour[start] = GREY
        while stack:
            node, children = stack[-1]
            advanced = False
            for child in children:
                state = colour.get(child, WHITE)
                if state == WHITE:
                    colour[child] = GREY
                    parent[child] = node
                    stack.append((child, iter(sorted(graph.get(child, ())))))
                    advanced = True
                    break
                if state == GREY:
                    cycle = [child]
                    current = node
                    while current != child:
                        cycle.append(current)
                        current = parent[current]
                    cycle.append(child)
                    return list(reversed(cycle))
            if not advanced:
                colour[node] = BLACK
                stack.pop()
    return None


def execution_graph(execution, mandatory_only=True):
    """Adjacency of task -> prerequisites for one business."""
    qs = TaskDependency.objects.filter(task__execution=execution)
    if mandatory_only:
        qs = qs.filter(dependency_type=TaskDependency.Kind.MANDATORY)
    graph = {}
    for dep in qs.values_list("task_id", "prerequisite_id"):
        graph.setdefault(dep[0], set()).add(dep[1])
    return graph


# ---------------------------------------------------------------------------
# Blocking
# ---------------------------------------------------------------------------
def unmet_prerequisites(task):
    return [dep.prerequisite for dep in task.dependencies.select_related("prerequisite")
            .filter(dependency_type=TaskDependency.Kind.MANDATORY)
            if dep.prerequisite.status not in DONE_STATES and not dep.prerequisite.archived]


def recompute_blocking(execution):
    """Block or unblock every open task from its mandatory prerequisites. Completed work is never changed."""
    tasks = {t.pk: t for t in Task.objects.filter(execution=execution, archived=False)}
    deps = TaskDependency.objects.filter(task__execution=execution, dependency_type=TaskDependency.Kind.MANDATORY)
    waiting = {}
    for task_id, prereq_id in deps.values_list("task_id", "prerequisite_id"):
        prereq = tasks.get(prereq_id)
        if prereq is not None and prereq.status not in DONE_STATES:
            waiting.setdefault(task_id, []).append(prereq.title)

    for task in tasks.values():
        if task.status in (S.DRAFT, S.COMPLETED, S.NOT_APPLICABLE):
            continue
        names = waiting.get(task.pk, [])
        if names:
            reason = "Waiting for: " + "; ".join(sorted(names))[:380]
            if task.status != S.BLOCKED or task.blocked_reason != reason:
                Task.objects.filter(pk=task.pk).update(status=S.BLOCKED, blocked_reason=reason)
        elif task.status == S.BLOCKED:
            Task.objects.filter(pk=task.pk).update(status=S.PENDING, blocked_reason="")
            from . import notify
            notify.task_unblocked(task)


def _log(execution, actor, action, detail, task=None):
    TaskActivity.objects.create(execution=execution, actor=actor, action=action,
                                detail=detail[:400], task=task)


# ---------------------------------------------------------------------------
# Status changes
# ---------------------------------------------------------------------------
@transaction.atomic
def change_status(task, new_status, actor=None):
    task = Task.objects.select_for_update().get(pk=task.pk)
    old = task.status
    if new_status == old:
        return task
    if task.archived:
        raise TaskRuleError("Archived tasks cannot change status. Restore the task first.")
    if new_status == S.COMPLETED and unmet_prerequisites(task):
        names = ", ".join(p.title for p in unmet_prerequisites(task))
        raise TaskRuleError(f"Finish the prerequisites first: {names}.")
    if new_status not in ALLOWED_TRANSITIONS.get(old, set()):
        raise TaskRuleError(f"A task cannot move from {Task.Status(old).label} to {Task.Status(new_status).label}.")

    task.status = new_status
    task.version += 1
    if new_status == S.COMPLETED:
        task.completed_at = timezone.now()
        task.progress_percent = 100
    elif old == S.COMPLETED:
        task.completed_at = None
        task.progress_percent = min(task.progress_percent, 99)
    if new_status == S.NOT_APPLICABLE:
        task.blocked_reason = ""
    task.save()
    _log(task.execution, actor, "status_changed", f"{task.title}: {old} -> {new_status}", task)
    if new_status == S.COMPLETED:
        from .gap_service import flag_gaps_for_task

        flag_gaps_for_task(task, actor)
        _notify_phase_done(task)
    recompute_blocking(task.execution)
    task.refresh_from_db()
    return task


def _notify_phase_done(task):
    """Tell the owner when every applicable task in a roadmap phase is finished."""
    if task.phase_number is None:
        return
    from . import notify
    from .progress import phase_progress

    row = next((r for r in phase_progress(task.execution) if r["number"] == task.phase_number), None)
    if row and row["status"] == "completed":
        notify.phase_completed(task.execution, row["number"], row["name"])


@transaction.atomic
def approve_drafts(tasks, actor=None):
    approved = 0
    for task in tasks:
        locked = Task.objects.select_for_update().get(pk=task.pk)
        if locked.status == S.DRAFT and not locked.archived:
            locked.status = S.PENDING
            locked.version += 1
            locked.save(update_fields=["status", "version", "updated_at"])
            _log(locked.execution, actor, "task_approved", locked.title, locked)
            approved += 1
    if tasks:
        recompute_blocking(tasks[0].execution)
    return approved


# ---------------------------------------------------------------------------
# Dependencies
# ---------------------------------------------------------------------------
@transaction.atomic
def add_dependency(task, prerequisite, kind=TaskDependency.Kind.MANDATORY, description="", actor=None):
    if task.execution_id != prerequisite.execution_id:
        raise TaskRuleError("Tasks from different businesses cannot depend on each other.")
    if task.pk == prerequisite.pk:
        raise TaskRuleError("A task cannot depend on itself.")
    if TaskDependency.objects.filter(task=task, prerequisite=prerequisite).exists():
        raise TaskRuleError("That dependency already exists.")
    graph = execution_graph(task.execution, mandatory_only=(kind == TaskDependency.Kind.MANDATORY))
    if kind == TaskDependency.Kind.MANDATORY and would_create_cycle(graph, task.pk, prerequisite.pk):
        raise TaskRuleError("This dependency would create a loop: the tasks would wait for each other.")
    dep = TaskDependency.objects.create(task=task, prerequisite=prerequisite, dependency_type=kind,
                                        description=description[:300])
    _log(task.execution, actor, "dependency_added", f"{task.title} waits for {prerequisite.title}", task)
    recompute_blocking(task.execution)
    return dep


@transaction.atomic
def remove_dependency(dep, confirmed=False, actor=None):
    if dep.dependency_type == TaskDependency.Kind.MANDATORY and not confirmed:
        raise ConfirmationRequired(
            f"Removing this dependency lets {dep.task.title} start before {dep.prerequisite.title} is done. "
            "Confirm to continue."
        )
    execution = dep.task.execution
    label = f"{dep.task.title} no longer waits for {dep.prerequisite.title}"
    task = dep.task
    dep.delete()
    _log(execution, actor, "dependency_removed", label, task)
    recompute_blocking(execution)


# ---------------------------------------------------------------------------
# Archive
# ---------------------------------------------------------------------------
@transaction.atomic
def set_archived(task, archived, actor=None):
    task.archived = archived
    task.version += 1
    task.save(update_fields=["archived", "version", "updated_at"])
    _log(task.execution, actor, "task_archived" if archived else "task_restored", task.title, task)
    recompute_blocking(task.execution)


def is_overdue(task, today=None):
    today = today or date.today()
    return bool(task.due_date and task.due_date < today and task.status not in DONE_STATES
                and not task.archived and task.status != S.DRAFT)
