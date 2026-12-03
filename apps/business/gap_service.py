"""Business gap audits: run the AI, save gaps without duplicates, and manage gap status.

The AI suggests gaps. Django decides what is saved and keeps the user's own decisions (notes, dismissals,
resolutions) when an audit runs again.
"""
import hashlib
import re
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from apps.ai_engine import features as F
from apps.ai_engine.models import AIGenerationJob
from apps.ai_engine.services.generation import FeatureUnavailable, run_feature
from apps.ai_engine.services.limits import GenerationBlocked
from apps.ai_engine.services.subjects import user_subject
from apps.core.flags import is_enabled

from . import progress
from .models import (
    BusinessAudit,
    BusinessDepartment,
    BusinessExecution,
    BusinessGap,
    BusinessGapActivity,
    FinancialTransaction,
    GapCategory,
    GapTaskLink,
    Task,
)

S = BusinessGap.Status
SEVERITIES = {"critical", "high", "medium", "low"}
SEVERITY_TO_PRIORITY = {"critical": "critical", "high": "high", "medium": "medium", "low": "low"}
SEVERITY_RANK = {"critical": 0, "high": 1, "medium": 2, "low": 3}
MAX_GAPS_PER_AUDIT = 12
MANUAL_STATUSES = {S.OPEN, S.IN_PROGRESS, S.RESOLVED, S.DISMISSED, S.REQUIRES_VERIFICATION}


class AuditProblem(Exception):
    pass


def _clean(text, limit):
    return re.sub(r"\s+", " ", str(text or "")).strip()[:limit]


def _slug(text):
    return re.sub(r"[^a-z0-9]+", "_", str(text or "").lower()).strip("_")


def _text(value):
    if isinstance(value, list):
        return "; ".join(_clean(v, 400) for v in value if str(v).strip())
    return _clean(value, 1500)


def gap_key(category_key, title):
    normalised = re.sub(r"[^a-z0-9 ]+", "", title.lower())
    normalised = re.sub(r"\s+", " ", normalised).strip()
    return hashlib.sha1(f"{category_key}|{normalised}".encode()).hexdigest()[:32]


def fingerprint(execution):
    """A summary of the business state. Scheduled audits skip the AI when this has not changed."""
    tasks = list(Task.objects.filter(execution=execution).order_by("id")
                 .values_list("id", "status", "due_date", "archived", "priority"))
    money = FinancialTransaction.objects.filter(execution=execution).aggregate(total=Sum("amount"))
    count = FinancialTransaction.objects.filter(execution=execution).count()
    raw = repr((tasks, str(money["total"]), count, execution.roadmap.updated_at.isoformat()))
    return hashlib.sha256(raw.encode()).hexdigest()


def build_variables(execution):
    from .execution_dashboard import money as money_figures

    roadmap = execution.roadmap
    inputs = dict(roadmap.inputs or {})
    tasks = list(Task.objects.filter(execution=execution, archived=False))
    gaps = list(BusinessGap.objects.filter(execution=execution).select_related("category")[:40])
    departments = progress.department_progress(execution)
    figures = money_figures(execution, timezone.localdate())

    def titles(items):
        return "\n".join(f"- {t.ref or t.pk}: {t.title}" for t in items[:60]) or "None."

    return {
        "business_name": roadmap.title,
        "business_description": inputs.get("business_description", ""),
        "industry": inputs.get("industry", ""),
        "country": inputs.get("country", ""),
        "state": inputs.get("state", ""),
        "budget": inputs.get("budget", ""),
        "business_model": inputs.get("business_type", ""),
        "target_audience": inputs.get("target_audience", ""),
        "roadmap": "\n".join(f"Phase {p.phase_number}: {p.status}" for p in roadmap.phases.all()),
        "completed_tasks": titles([t for t in tasks if t.status == Task.Status.COMPLETED]),
        "pending_tasks": titles([t for t in tasks if t.status in (Task.Status.PENDING, Task.Status.IN_PROGRESS)]),
        "blocked_tasks": titles([t for t in tasks if t.status == Task.Status.BLOCKED]),
        "department_progress": "; ".join(
            f"{r['department'].name}: {'not started' if r['percent'] is None else str(r['percent']) + '%'}"
            for r in departments) or "None.",
        "financial_summary": (f"Actual investment {figures['actual_investment']}, expenses {figures['expenses']}, "
                              f"revenue {figures['revenue']}, estimated investment "
                              f"{figures['estimated_investment'] or 'not estimated'}."),
        "existing_business_gaps": "\n".join(f"- {g.title} ({g.get_status_display()})" for g in gaps) or "None recorded.",
    }


def _fail(audit, message):
    audit.status = BusinessAudit.Status.FAILED
    audit.error_message = _clean(message, 300)
    audit.finished_at = timezone.now()
    audit.save(update_fields=["status", "error_message", "finished_at", "updated_at"])
    from . import notify
    notify.audit_failed(audit)
    return audit


def _activity(gap, action, detail, actor=None):
    BusinessGapActivity.objects.create(gap=gap, actor=actor, action=action, detail=_clean(detail, 400))


def upsert_gaps(execution, audit, raw_gaps):
    """Save the AI's gaps. Returns counts. Existing gaps are updated, never duplicated."""
    categories = {c.key: c for c in GapCategory.objects.filter(is_active=True)}
    other = categories.get("other") or next(iter(categories.values()), None)
    if other is None:
        raise AuditProblem("No gap categories are configured. Ask an administrator to seed them.")
    phases = {}
    departments = {d.name.lower(): d for d in BusinessDepartment.objects.filter(
        execution=execution, status=BusinessDepartment.Status.ACTIVE)}
    existing = {g.gap_key: g for g in BusinessGap.objects.filter(execution=execution)}
    counts = {"new": 0, "updated": 0, "reopened": 0}
    seen = set()

    for entry in (raw_gaps or [])[:MAX_GAPS_PER_AUDIT]:
        if not isinstance(entry, dict):
            continue
        title = _clean(entry.get("title"), 200)
        if not title:
            continue
        category = categories.get(_slug(entry.get("category"))) or other
        key = gap_key(category.key, title)
        if key in seen:
            continue
        seen.add(key)

        severity = str(entry.get("severity") or "medium").strip().lower()
        if severity not in SEVERITIES:
            severity = "medium"
        evidence = _text(entry.get("evidence"))
        confidence = str(entry.get("confidence") or "").lower()
        needs_verification = "verif" in confidence or not evidence
        status_for_new = S.REQUIRES_VERIFICATION if needs_verification else S.OPEN
        try:
            phase_number = int(float(entry.get("related_phase")))
            phase_number = phase_number if 1 <= phase_number <= 5 else None
        except (TypeError, ValueError):
            phase_number = None

        fields = {
            "title": title,
            "description": _text(entry.get("description")),
            "category": category,
            "severity": severity,
            "phase_number": phase_number,
            "department": departments.get(str(entry.get("related_department") or "").strip().lower()),
            "evidence": evidence,
            "evidence_hash": hashlib.md5(evidence.encode()).hexdigest() if evidence else "",
            "potential_impact": _text(entry.get("potential_impact")),
            "recommended_solution": _text(entry.get("recommended_solution")),
            "suggested_action": _text(entry.get("suggested_action")),
            "estimated_effort": _clean(entry.get("estimated_effort"), 120),
            "suggested_task_title": _clean(entry.get("suggested_task_title"), 200),
            "confidence_note": _text(entry.get("confidence_note")),
        }

        gap = existing.get(key)
        if gap is None:
            gap = BusinessGap.objects.create(execution=execution, gap_key=key, status=status_for_new,
                                             first_audit=audit, last_audit=audit, **fields)
            _activity(gap, "identified", f"Found in audit {audit.pk}")
            counts["new"] += 1
            if severity == "critical":
                from . import notify
                notify.critical_gap(gap)
            continue

        gap.last_audit = audit
        if gap.status == S.DISMISSED:
            # A dismissed gap returns only when the AI supplies different evidence.
            if fields["evidence_hash"] and fields["evidence_hash"] != gap.evidence_hash:
                gap.status = status_for_new
                _activity(gap, "reopened", "New evidence found in a later audit")
                counts["reopened"] += 1
        elif gap.status == S.REQUIRES_VERIFICATION and status_for_new == S.OPEN:
            gap.status = S.OPEN
            _activity(gap, "verified_by_audit", "Audit found enough evidence to treat this as open")
        for name, value in fields.items():
            setattr(gap, name, value)
        gap.save()
        counts["updated"] += 1
    return counts


def run_audit(audit):
    """Run one audit. Records the outcome on the audit. Safe to call again after a failure."""
    execution = audit.execution
    audit.status = BusinessAudit.Status.RUNNING
    audit.started_at = timezone.now()
    audit.error_message = ""
    audit.fingerprint = fingerprint(execution)
    audit.save(update_fields=["status", "started_at", "error_message", "fingerprint", "updated_at"])
    try:
        ai_job = run_feature(F.BUSINESS_GAP_DETECTION, build_variables(execution), user_subject(execution.owner),
                             owner=execution.owner, enforce_limits=True)
    except (FeatureUnavailable, GenerationBlocked) as exc:
        return _fail(audit, str(exc))
    if ai_job.status != AIGenerationJob.Status.SUCCEEDED:
        return _fail(audit, ai_job.error_message or "The audit could not be completed.")
    try:
        with transaction.atomic():
            counts = upsert_gaps(execution, audit, (ai_job.result or {}).get("gaps", []))
    except AuditProblem as exc:
        return _fail(audit, str(exc))
    audit.ai_job = ai_job
    audit.new_count = counts["new"]
    audit.updated_count = counts["updated"]
    audit.reopened_count = counts["reopened"]
    audit.status = BusinessAudit.Status.SUCCEEDED
    audit.finished_at = timezone.now()
    audit.save()
    from . import notify
    notify.audit_done(audit)
    return audit


def create_audit(execution, trigger="manual"):
    """Queue an audit, unless one is already queued or running for this business."""
    with transaction.atomic():
        locked = BusinessExecution.objects.select_for_update().get(pk=execution.pk)
        if BusinessAudit.objects.filter(execution=locked, status__in=[BusinessAudit.Status.QUEUED,
                                                                      BusinessAudit.Status.RUNNING]).exists():
            return None
        return BusinessAudit.objects.create(execution=locked, trigger=trigger)


def schedule_due_audits(now=None):
    """Queue audits for businesses whose schedule is due and whose data has changed. Returns the audits queued."""
    if not (is_enabled("AUTOMATIC_BUSINESS_AUDITS") and is_enabled("BUSINESS_GAP_DETECTION")):
        return []
    now = now or timezone.now()
    queued = []
    executions = BusinessExecution.objects.filter(
        audit_frequency_days__isnull=False, status=BusinessExecution.Status.ACTIVE).select_related("owner", "roadmap")
    for execution in executions:
        last = (BusinessAudit.objects.filter(execution=execution, status=BusinessAudit.Status.SUCCEEDED)
                .order_by("-finished_at").first())
        if last and last.finished_at and last.finished_at > now - timedelta(days=execution.audit_frequency_days):
            continue
        if last and last.fingerprint == fingerprint(execution):
            continue
        audit = create_audit(execution, trigger="scheduled")
        if audit is not None:
            queued.append(audit)
    return queued


def flag_gaps_for_task(task, actor=None):
    """A linked task was completed: ask for a review of the gap. The gap is not closed automatically."""
    for gap in BusinessGap.objects.filter(task_links__task=task, needs_review=False):
        gap.needs_review = True
        gap.save(update_fields=["needs_review", "updated_at"])
        _activity(gap, "review_requested", f"Linked task completed: {task.title}", actor)


def convert_to_task(gap, actor=None):
    """Create a task from a gap. Converting the same gap twice returns the existing task."""
    existing = GapTaskLink.objects.filter(gap=gap).select_related("task").first()
    if existing is not None:
        return existing.task, False
    department = gap.department
    if department is None:
        department = BusinessDepartment.objects.filter(execution=gap.execution, name="Operations",
                                                       status=BusinessDepartment.Status.ACTIVE).first()
    task = Task.objects.create(
        execution=gap.execution,
        title=(gap.suggested_task_title or gap.title)[:200],
        description=_clean(f"{gap.recommended_solution} {gap.suggested_action}".strip(), 5000),
        phase_number=gap.phase_number,
        department=department,
        priority=SEVERITY_TO_PRIORITY.get(gap.severity, "medium"),
        status=Task.Status.PENDING,
        source_section=f"Gap: {gap.title}"[:200],
        ai_generated=False,
    )
    GapTaskLink.objects.create(gap=gap, task=task)
    _activity(gap, "converted_to_task", f"Task created: {task.title}", actor)
    return task, True


def link_task(gap, task, actor=None):
    if task.execution_id != gap.execution_id:
        raise AuditProblem("That task belongs to another business.")
    link, created = GapTaskLink.objects.get_or_create(gap=gap, task=task)
    if created:
        _activity(gap, "task_linked", f"Linked to task: {task.title}", actor)
    return created


def set_status(gap, status, actor=None, reason=""):
    if status not in MANUAL_STATUSES:
        raise AuditProblem("Unknown gap status.")
    if status == S.DISMISSED and not reason.strip():
        raise AuditProblem("Give a reason before dismissing a gap.")
    if status == gap.status:
        return gap
    gap.status = status
    if status == S.DISMISSED:
        gap.dismissed_reason = _clean(reason, 300)
    if status in (S.RESOLVED, S.DISMISSED):
        gap.needs_review = False
    gap.save()
    _activity(gap, "status_changed", f"Marked {gap.get_status_display()}", actor)
    return gap


def add_note(gap, text, actor=None):
    stamp = timezone.localtime().strftime("%d %b %Y %H:%M")
    gap.user_notes = (gap.user_notes + "\n" if gap.user_notes else "") + f"[{stamp}] {_clean(text, 1000)}"
    gap.save(update_fields=["user_notes", "updated_at"])
    _activity(gap, "note_added", _clean(text, 200), actor)
    return gap
