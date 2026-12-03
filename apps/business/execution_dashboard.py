"""Data for one business's dashboard. Every figure is computed from database records.

The AI's estimated investment (from the roadmap) is shown separately from the investment actually recorded.
"""
from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Sum

from . import progress
from .models import FinancialTransaction, Roadmap, RoadmapPhase, Task, TaskActivity
from .roadmap_logic import PHASE_TITLES
from .task_rules import is_overdue

DEADLINE_WINDOW_DAYS = 14
PRIORITY_RANK = {"critical": 0, "high": 1, "medium": 2, "low": 3}
PHASE_STATUS_LABELS = {
    "not_started": "Not started",
    "in_progress": "In progress",
    "blocked": "Blocked",
    "completed": "Completed",
}


def _sum(qs):
    return qs.aggregate(total=Sum("amount"))["total"] or Decimal("0")


def estimated_investment(execution):
    """The AI's estimate from roadmap phase 2, or None when the roadmap has not produced one."""
    phase = execution.roadmap.phases.filter(phase_number=2, status=RoadmapPhase.Status.SUCCEEDED).first()
    model = (phase.content or {}).get("financial_model") if phase else None
    value = (model or {}).get("initial_investment")
    try:
        return Decimal(str(value)) if value is not None else None
    except Exception:  # noqa: BLE001 - a bad estimate must not break the dashboard
        return None


def money(execution, today):
    recorded = FinancialTransaction.objects.filter(execution=execution)
    month_start = today.replace(day=1)
    investment = _sum(recorded.filter(kind__in=[FinancialTransaction.Kind.INITIAL_INVESTMENT,
                                                FinancialTransaction.Kind.ADDITIONAL_INVESTMENT]))
    expenses = _sum(recorded.filter(kind=FinancialTransaction.Kind.EXPENSE))
    revenue = _sum(recorded.filter(kind=FinancialTransaction.Kind.REVENUE))
    monthly_revenue = _sum(recorded.filter(kind=FinancialTransaction.Kind.REVENUE,
                                           transaction_date__gte=month_start, transaction_date__lte=today))
    monthly_expenses = _sum(recorded.filter(kind=FinancialTransaction.Kind.EXPENSE,
                                            transaction_date__gte=month_start, transaction_date__lte=today))
    return {
        "estimated_investment": estimated_investment(execution),
        "actual_investment": investment,
        "expenses": expenses,
        "revenue": revenue,
        "net": revenue - expenses,
        "monthly_revenue": monthly_revenue,
        "monthly_expenses": monthly_expenses,
    }


def current_phase(phases):
    for row in phases:
        if row["status"] != "completed":
            return row
    return None


def phase_rows(execution, today):
    tasks = list(Task.objects.filter(execution=execution, archived=False))
    rows = []
    for row in progress.phase_progress(execution):
        phase_tasks = [t for t in tasks if t.phase_number == row["number"] and t.is_applicable]
        open_due = [t.due_date for t in phase_tasks if t.due_date and t.status != Task.Status.COMPLETED]
        rows.append({
            **row,
            "label": PHASE_STATUS_LABELS[row["status"]],
            "estimated_completion": max(open_due) if open_due else None,
            "title": PHASE_TITLES[row["number"]],
            "overdue": any(is_overdue(t, today) for t in phase_tasks),
        })
    return rows


def deadlines(execution, today):
    horizon = today + timedelta(days=DEADLINE_WINDOW_DAYS)
    open_tasks = (Task.objects.filter(execution=execution, archived=False, due_date__isnull=False, due_date__lte=horizon)
                  .exclude(status__in=[Task.Status.COMPLETED, Task.Status.NOT_APPLICABLE, Task.Status.DRAFT])
                  .select_related("department").order_by("due_date", "title"))
    return [{"task": t, "overdue": t.due_date < today} for t in open_tasks[:10]]


def today_focus(execution):
    """Deterministic shortlist: open, unblocked tasks ordered by priority then due date. No AI."""
    candidates = (Task.objects.filter(execution=execution, archived=False,
                                      status__in=[Task.Status.PENDING, Task.Status.IN_PROGRESS])
                  .select_related("department"))
    ordered = sorted(candidates, key=lambda t: (PRIORITY_RANK.get(t.priority, 9),
                                                t.due_date or date.max, t.title))
    return ordered[:5]


def task_summary(execution, today):
    tasks = list(Task.objects.filter(execution=execution))
    stats = progress.counts(tasks, today=today)
    stats["not_applicable"] = sum(1 for t in tasks if t.status == Task.Status.NOT_APPLICABLE and not t.archived)
    return stats


def build(execution, today):
    phases = phase_rows(execution, today)
    departments = progress.department_progress(execution)
    tasks_stats = task_summary(execution, today)
    readiness = progress.readiness(execution)
    activity = TaskActivity.objects.filter(execution=execution).select_related("actor")[:10]
    inputs = execution.roadmap.inputs or {}
    return {
        "execution": execution,
        "roadmap": execution.roadmap,
        "business": {
            "name": execution.name,
            "sector": inputs.get("industry", "Not stated"),
            "description": inputs.get("business_description", ""),
            "status": execution.get_status_display(),
            "start_date": execution.business_start_date,
            "target_launch_date": execution.target_launch_date,
            "currency": execution.currency,
        },
        "readiness": readiness,
        "readiness_label": "Not started" if readiness is None else f"{readiness}%",
        "current_phase": current_phase(phases),
        "phases": phases,
        "departments": departments,
        "tasks": tasks_stats,
        "money": money(execution, today),
        "deadlines": deadlines(execution, today),
        "focus": today_focus(execution),
        "activity": activity,
        "chart": {
            "phase_labels": [f"Phase {p['number']}" for p in phases],
            "phase_values": [p["percent"] or 0 for p in phases],
            "status_labels": ["Completed", "Pending", "Blocked", "Overdue"],
            "status_values": [tasks_stats["completed"], tasks_stats["pending"], tasks_stats["blocked"],
                              tasks_stats["overdue"]],
        },
    }
