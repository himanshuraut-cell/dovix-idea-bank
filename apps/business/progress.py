"""Progress calculations. Derived only from task records; AI never supplies a percentage.

Readiness = completed applicable weight / total applicable weight x 100.
Applicable tasks are not drafts, not archived, and not marked Not Applicable.
Weights come from TaskPriorityWeight (admin-configurable). With no applicable tasks, progress is None
("Not started"), never a misleading 0% or 100%.
"""
from django.utils import timezone

from .models import BusinessDepartment, Task, TaskPriorityWeight
from .task_rules import is_overdue

DEFAULT_WEIGHTS = {"low": 1, "medium": 2, "high": 3, "critical": 4}
PHASE_NAMES = {
    1: "Idea & Market Validation",
    2: "Business Plan & Finances",
    3: "Legal, Tax & Banking Setup",
    4: "Build & Launch",
    5: "Operations, Growth & Scaling",
}


def priority_weights():
    weights = dict(DEFAULT_WEIGHTS)
    weights.update({row.priority: row.weight for row in TaskPriorityWeight.objects.all()})
    return weights


def _weight(task, weights):
    return weights.get(task.priority, 1)


def weighted_percent(tasks, weights=None):
    """Percent of applicable weight that is completed, or None when nothing is applicable."""
    weights = weights or priority_weights()
    applicable = [t for t in tasks if t.is_applicable]
    total = sum(_weight(t, weights) for t in applicable)
    if total == 0:
        return None
    done = sum(_weight(t, weights) for t in applicable if t.status == Task.Status.COMPLETED)
    return round(done / total * 100)


def counts(tasks, today=None):
    """Task statistics used by dashboards. Drafts and archived tasks are shown separately, not in progress."""
    today = today or timezone.localdate()
    live = [t for t in tasks if not t.archived and t.status != Task.Status.DRAFT]
    return {
        "total": len(live),
        "completed": sum(1 for t in live if t.status == Task.Status.COMPLETED),
        "pending": sum(1 for t in live if t.status in (Task.Status.PENDING, Task.Status.IN_PROGRESS)),
        "in_progress": sum(1 for t in live if t.status == Task.Status.IN_PROGRESS),
        "blocked": sum(1 for t in live if t.status == Task.Status.BLOCKED),
        "overdue": sum(1 for t in live if is_overdue(t, today)),
        "drafts": sum(1 for t in tasks if t.status == Task.Status.DRAFT and not t.archived),
    }


def readiness(execution):
    tasks = list(Task.objects.filter(execution=execution, archived=False))
    return weighted_percent(tasks)


def phase_progress(execution):
    """Progress for each of the five roadmap phases, in order."""
    tasks = list(Task.objects.filter(execution=execution, archived=False))
    weights = priority_weights()
    rows = []
    for number in range(1, 6):
        phase_tasks = [t for t in tasks if t.phase_number == number]
        stats = counts(phase_tasks)
        percent = weighted_percent(phase_tasks, weights)
        applicable = [t for t in phase_tasks if t.is_applicable]
        if not applicable:
            status = "not_started"
        elif stats["completed"] == len(applicable):
            status = "completed"
        elif stats["blocked"]:
            status = "blocked"
        elif stats["completed"] or stats["in_progress"]:
            status = "in_progress"
        else:
            status = "not_started"
        rows.append({
            "number": number,
            "name": PHASE_NAMES[number],
            "percent": percent,
            "status": status,
            "stats": stats,
        })
    return rows


def department_progress(execution):
    tasks = list(Task.objects.filter(execution=execution, archived=False))
    weights = priority_weights()
    rows = []
    departments = BusinessDepartment.objects.filter(execution=execution,
                                                    status=BusinessDepartment.Status.ACTIVE)
    for department in departments:
        dept_tasks = [t for t in tasks if t.department_id == department.pk]
        rows.append({
            "department": department,
            "percent": weighted_percent(dept_tasks, weights),
            "stats": counts(dept_tasks),
        })
    return rows
