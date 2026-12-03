"""Daily action plans: choose eligible tasks, ask the AI to order them, check its answer, and save the plan.

Eligibility is decided here, deterministically, before any AI call. The AI only orders and explains the
candidates it is given. Blocked tasks are never recommended; their open prerequisites are recommended instead.
"""
from datetime import date, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.ai_engine import features as F
from apps.ai_engine.models import AIGenerationJob
from apps.ai_engine.services.generation import FeatureUnavailable, run_feature
from apps.ai_engine.services.limits import GenerationBlocked
from apps.ai_engine.services.subjects import user_subject
from apps.core.models import PlatformSettings

from .models import (
    BusinessExecution,
    BusinessExecutionPreferences,
    BusinessGap,
    DailyActionItem,
    DailyActionPlan,
    Task,
    TaskActivity,
)
from .progress import readiness
from .task_rules import change_status, is_overdue, unmet_prerequisites
from .task_rules import TaskRuleError

S = Task.Status
PRIORITY_POINTS = {"critical": 40, "high": 30, "medium": 20, "low": 10}
MIN_MINUTES, MAX_MINUTES, DEFAULT_MINUTES = 5, 240, 30
MAX_CANDIDATES = 15
MAX_SUGGESTIONS = 3


def task_ref(task):
    return f"task-{task.pk}"


def preferences_for(execution):
    prefs, _ = BusinessExecutionPreferences.objects.get_or_create(execution=execution)
    return prefs


def local_now(prefs):
    try:
        zone = ZoneInfo(prefs.timezone)
    except ZoneInfoNotFoundError:
        zone = ZoneInfo("UTC")
    return timezone.now().astimezone(zone)


def available_minutes(prefs, day):
    if str(day.isoweekday()) not in (prefs.working_days or ""):
        return 0
    return int(prefs.working_hours_per_day * 60)


def candidates(execution, today):
    """Open tasks worth doing now, plus open prerequisites of blocked tasks. Returns [(task, extra_reason)]."""
    tasks = list(Task.objects.filter(execution=execution, archived=False))
    open_tasks = {t.pk: t for t in tasks if t.status in (S.PENDING, S.IN_PROGRESS)}
    reasons = {}
    for blocked in (t for t in tasks if t.status == S.BLOCKED):
        for prerequisite in unmet_prerequisites(blocked):
            if prerequisite.status in (S.PENDING, S.IN_PROGRESS) and not prerequisite.archived:
                open_tasks.setdefault(prerequisite.pk, prerequisite)
                reasons.setdefault(prerequisite.pk, f"Unblocks “{blocked.title}”.")

    def score(task):
        points = PRIORITY_POINTS.get(task.priority, 10)
        if is_overdue(task, today):
            points += 100
        elif task.due_date and (task.due_date - today).days <= 3:
            points += 40
        if task.status == S.IN_PROGRESS:
            points += 10
        return points

    ordered = sorted(open_tasks.values(), key=lambda t: (-score(t), t.due_date or date.max, t.pk))
    return [(t, reasons.get(t.pk, "")) for t in ordered[:MAX_CANDIDATES]]


def build_variables(execution, plan, prefs, chosen):
    tasks = list(Task.objects.filter(execution=execution, archived=False))
    today = plan.plan_date
    blocked = [t for t in tasks if t.status == S.BLOCKED]
    overdue = [t for t in tasks if is_overdue(t, today)]
    gaps = BusinessGap.objects.filter(execution=execution, status__in=["open", "in_progress",
                                                                     "requires_verification"])[:20]

    def line(t):
        due = f", due {t.due_date}" if t.due_date else ""
        return f"{task_ref(t)}: {t.title} ({t.get_priority_display()}{due})"

    hours = available_minutes(prefs, today) / 60
    from .progress import department_progress

    return {
        "business_name": execution.name,
        "current_date": str(today),
        "business_readiness": "Not started" if readiness(execution) is None else f"{readiness(execution)}%",
        "pending_tasks": "\n".join(line(t) for t, _ in chosen) or "None.",
        "blocked_tasks": "\n".join(line(t) for t in blocked[:30]) or "None.",
        "overdue_tasks": "\n".join(line(t) for t in overdue[:30]) or "None.",
        "existing_business_gaps": "\n".join(f"- {g.title}" for g in gaps) or "None recorded.",
        "department_progress": "; ".join(
            f"{r['department'].name}: {'not started' if r['percent'] is None else str(r['percent']) + '%'}"
            for r in department_progress(execution)) or "None.",
        "available_working_hours": f"{hours:g} hours today",
        "target_launch_date": str(execution.target_launch_date or "Not set"),
        "previous_action_plan": "None.",
    }


def _minutes(value):
    try:
        number = int(float(str(value).replace(",", "")))
    except (TypeError, ValueError):
        return DEFAULT_MINUTES
    return max(MIN_MINUTES, min(MAX_MINUTES, number))


def _fail(plan, message):
    plan.status = DailyActionPlan.Status.FAILED
    plan.error_message = message[:300]
    plan.save(update_fields=["status", "error_message", "updated_at"])
    from . import notify
    notify.plan_failed(plan)
    return plan


def generate_plan(plan):
    """Fill in one plan. Failures are recorded on the plan; nothing is left half-written."""
    execution = plan.execution
    prefs = preferences_for(execution)
    plan.status = DailyActionPlan.Status.GENERATING
    plan.save(update_fields=["status", "updated_at"])
    plan.items.all().delete()
    available = available_minutes(prefs, plan.plan_date)
    plan.available_minutes = available
    plan.total_minutes = 0
    plan.alerts = ""

    if available == 0:
        plan.focus = "Today is not one of your working days. Rest, or change your working days in preferences."
        plan.status = DailyActionPlan.Status.READY
        plan.save()
        return plan

    chosen = candidates(execution, plan.plan_date)
    if not chosen:
        plan.focus = "There are no open tasks to act on today. Generate tasks or run an audit to find the next steps."
        plan.status = DailyActionPlan.Status.READY
        plan.save()
        return plan

    variables = build_variables(execution, plan, prefs, chosen)
    try:
        ai_job = run_feature(F.DAILY_ACTION_PLAN, variables, user_subject(execution.owner),
                             owner=execution.owner, enforce_limits=True)
    except (FeatureUnavailable, GenerationBlocked) as exc:
        return _fail(plan, str(exc))
    if ai_job.status != AIGenerationJob.Status.SUCCEEDED:
        return _fail(plan, ai_job.error_message or "The plan could not be created.")

    result = ai_job.result or {}
    allowed = {task_ref(t): (t, reason) for t, reason in chosen}
    remaining = available
    position = 0
    seen = set()
    for entry in (result.get("items") or []):
        if not isinstance(entry, dict) or position >= prefs_max():
            break
        ref = str(entry.get("task_id", "")).strip()
        if ref not in allowed or ref in seen:
            continue
        seen.add(ref)
        task, extra = allowed[ref]
        minutes = _minutes(entry.get("estimated_minutes"))
        if minutes > remaining:
            continue
        remaining -= minutes
        position += 1
        reason = str(entry.get("reason") or extra or f"{task.get_priority_display()} priority open task.")[:400]
        DailyActionItem.objects.create(
            plan=plan, position=position, task=task, title=task.title, reason=reason[:400],
            priority=task.priority, estimated_minutes=minutes,
            expected_impact=str(entry.get("expected_impact") or "")[:300],
            department_name=task.department.name if task.department else "",
            phase_number=task.phase_number,
        )
    if position == 0:
        return _fail(plan, "The AI did not choose any task from the list. Refresh the plan to try again.")

    for number, suggestion in enumerate((result.get("suggested_tasks") or [])[:MAX_SUGGESTIONS], start=1):
        if not isinstance(suggestion, dict) or not str(suggestion.get("title", "")).strip():
            continue
        priority = str(suggestion.get("priority") or "").lower()
        DailyActionItem.objects.create(
            plan=plan, position=100 + number, title=str(suggestion["title"]).strip()[:200],
            reason=str(suggestion.get("reason", ""))[:400],
            priority=priority if priority in PRIORITY_POINTS else "medium",
            estimated_minutes=_minutes(suggestion.get("estimated_minutes")),
            status=DailyActionItem.Status.SUGGESTION,
            suggestion_description=str(suggestion.get("description", ""))[:1000],
        )

    alerts = []
    overdue = [t for t, _ in chosen if is_overdue(t, plan.plan_date)]
    if overdue:
        alerts.append(f"{len(overdue)} overdue task(s) need attention.")
    blocked = Task.objects.filter(execution=execution, status=S.BLOCKED, archived=False).count()
    if blocked:
        alerts.append(f"{blocked} task(s) are blocked. Their prerequisites are listed above.")
    alerts += [str(a).strip() for a in (result.get("alerts") or []) if str(a).strip()][:3]

    plan.focus = str(result.get("focus") or "Focus on the first actions below.")[:400]
    plan.alerts = "\n".join(alerts)[:1000]
    plan.total_minutes = available - remaining
    plan.ai_job = ai_job
    plan.status = DailyActionPlan.Status.READY
    plan.save()
    from . import notify
    notify.plan_ready(plan, email=prefs.notify_when_ready)
    return plan


def prefs_max():
    return PlatformSettings.load().daily_action_max


def create_plan(execution, plan_date, automatic):
    return DailyActionPlan.objects.create(execution=execution, plan_date=plan_date, is_automatic=automatic)


def create_automatic_plan(execution, plan_date):
    """The one scheduled plan for a business and local day. Returns None if it already exists."""
    try:
        with transaction.atomic():
            return create_plan(execution, plan_date, automatic=True)
    except IntegrityError:
        return None


def refreshes_today(execution, plan_date):
    return DailyActionPlan.objects.filter(execution=execution, plan_date=plan_date, is_automatic=False).count()


def complete_item(item, actor=None):
    if item.task is not None:
        change_status(item.task, S.COMPLETED, actor=actor)
    item.status = DailyActionItem.Status.COMPLETED
    item.save(update_fields=["status", "updated_at"])
    return item


def set_item_status(item, status):
    item.status = status
    item.save(update_fields=["status", "updated_at"])
    return item


def accept_suggestion(item, actor=None):
    """Create a real task from an AI suggestion, only after the user accepts it."""
    if item.status != DailyActionItem.Status.SUGGESTION:
        raise TaskRuleError("Only suggestions can be accepted.")
    execution = item.plan.execution
    task = Task.objects.create(
        execution=execution,
        title=item.title,
        description=item.suggestion_description,
        priority=item.priority,
        status=S.PENDING,
        ai_generated=True,
        source_section="Daily plan suggestion",
    )
    item.task = task
    item.status = DailyActionItem.Status.ACCEPTED
    item.save(update_fields=["task", "status", "updated_at"])
    TaskActivity.objects.create(execution=execution, actor=actor, task=task, action="task_created",
                                detail=f"Accepted from daily plan: {task.title}")
    return task


def due_plans(now=None):
    """Plans that the schedule should create now. Idempotent: a business gets one automatic plan per local day."""
    from apps.core.flags import is_enabled

    if not (is_enabled("AUTOMATIC_DAILY_PLANS") and is_enabled("DAILY_ACTION_PLAN")):
        return []
    now = now or timezone.now()
    created = []
    prefs_rows = BusinessExecutionPreferences.objects.filter(
        auto_generation_enabled=True, execution__status=BusinessExecution.Status.ACTIVE).select_related("execution")
    for prefs in prefs_rows:
        local = now.astimezone(ZoneInfo(prefs.timezone)) if _zone_ok(prefs.timezone) else None
        if local is None or local.time() < prefs.generation_time:
            continue
        today = local.date()
        if available_minutes(prefs, today) == 0:
            continue
        plan = create_automatic_plan(prefs.execution, today)
        if plan is not None:
            created.append(plan)
    return created


def _zone_ok(name):
    try:
        ZoneInfo(name)
        return True
    except ZoneInfoNotFoundError:
        return False
