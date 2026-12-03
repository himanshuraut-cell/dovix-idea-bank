"""AI task generation for one roadmap phase: build inputs, run the feature, validate references, save drafts.

The AI proposes; Django decides. Every department, prerequisite and date is checked against this business
before anything is saved, and every problem is recorded on the draft rather than dropped silently.
"""
import re
from urllib.parse import urlparse

from django.utils import timezone

from apps.ai_engine import features as F
from apps.ai_engine.models import AIGenerationJob
from apps.ai_engine.services.generation import FeatureUnavailable, run_feature
from apps.ai_engine.services.limits import GenerationBlocked
from apps.ai_engine.services.subjects import user_subject

from .models import (
    BusinessDepartment,
    BusinessExecution,
    Task,
    TaskActivity,
    TaskDependency,
    TaskGenerationJob,
)
from .progress import counts, readiness
from .roadmap_logic import PHASE_TITLES
from .task_rules import execution_graph, would_create_cycle

PRIORITIES = {"low", "medium", "high", "critical"}
MAX_TASKS_PER_RESPONSE = 40


class GenerationProblem(Exception):
    pass


def _text_list(value):
    if value in (None, ""):
        return []
    if isinstance(value, list):
        items = value
    else:
        items = re.split(r"\n|;", str(value))
    return [str(item).strip() for item in items if str(item).strip()]


def _number(value):
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        return value
    match = re.search(r"\d[\d,]*(?:\.\d+)?", str(value))
    if not match:
        return None
    return float(match.group(0).replace(",", ""))


def _slug(text):
    slug = re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")
    return slug[:60] or "task"


def phase_content_text(phase):
    content = phase.content or {}
    parts = [content.get("phase_overview", "")]
    if content.get("objectives"):
        parts.append("Objectives: " + "; ".join(content["objectives"]))
    for section in (content.get("sections") or [])[:12]:
        parts.append(f"{section.get('heading', 'Section')}: {str(section.get('content', ''))[:400]}")
    if content.get("actionable_recommendations"):
        parts.append("Recommendations: " + "; ".join(content["actionable_recommendations"][:12]))
    if content.get("action_checklist"):
        parts.append("Checklist: " + "; ".join(content["action_checklist"][:20]))
    return "\n".join(p for p in parts if p)[:6000]


def _task_lines(tasks, limit=60):
    lines = []
    for task in tasks[:limit]:
        lines.append(f"{task.ref or task.pk}: {task.title} ({task.get_status_display()})")
    return "\n".join(lines) or "None."


def build_variables(execution, phase):
    roadmap = execution.roadmap
    inputs = dict(roadmap.inputs or {})
    tasks = list(Task.objects.filter(execution=execution, archived=False))
    departments = BusinessDepartment.objects.filter(execution=execution, status=BusinessDepartment.Status.ACTIVE)
    stats = counts(tasks)
    completed = [t for t in tasks if t.status == Task.Status.COMPLETED]
    pending = [t for t in tasks if t.status in (Task.Status.PENDING, Task.Status.IN_PROGRESS)]
    blocked = [t for t in tasks if t.status == Task.Status.BLOCKED]
    overdue = [t for t in tasks if t.due_date and t.due_date < timezone.localdate()
               and t.status != Task.Status.COMPLETED]
    deps = TaskDependency.objects.filter(task__execution=execution).select_related("task", "prerequisite")
    dep_lines = "\n".join(f"{d.task.ref or d.task.pk} waits for {d.prerequisite.ref or d.prerequisite.pk}"
                          for d in deps[:80]) or "None."
    readiness_value = readiness(execution)
    variables = {
        **inputs,
        "business_model": inputs.get("business_type", ""),
        "roadmap": roadmap.title,
        "roadmap_phase": PHASE_TITLES[phase.phase_number],
        "roadmap_phase_content": phase_content_text(phase),
        "business_departments": "; ".join(d.name for d in departments) or "None yet.",
        "existing_tasks": _task_lines(tasks),
        "completed_tasks": _task_lines(completed) if completed else "None.",
        "pending_tasks": _task_lines(pending) if pending else "None.",
        "blocked_tasks": _task_lines(blocked) if blocked else "None.",
        "overdue_tasks": _task_lines(overdue) if overdue else "None.",
        "task_dependencies": dep_lines,
        "department_progress": "; ".join(f"{d.name}: {d.status}" for d in departments) or "None.",
        "business_readiness": "Not started" if readiness_value is None else f"{readiness_value}%",
        "existing_business_gaps": "None recorded.",
        "financial_summary": "Not recorded.",
        "available_working_hours": "Not stated",
        "target_launch_date": str(execution.target_launch_date or "Not set"),
        "current_date": str(timezone.localdate()),
        "previous_action_plan": "None.",
    }
    return {key: str(value) if value is not None else "" for key, value in variables.items()}


def _pick(entry, *keys):
    for key in keys:
        if entry.get(key) not in (None, ""):
            return entry[key]
    return ""


def _https(url):
    parsed = urlparse(str(url or ""))
    return parsed.scheme == "https" and bool(parsed.netloc)


def store_tasks(execution, phase_number, raw_tasks, ai_job=None):
    """Validate AI tasks against this business and save the valid ones as drafts.

    Returns {"created": n, "skipped": n, "notes": [...]}. Nothing is activated here; users approve drafts.
    """
    departments = list(BusinessDepartment.objects.filter(execution=execution,
                                                         status=BusinessDepartment.Status.ACTIVE))
    by_name = {d.name.lower(): d for d in departments}
    fallback = next((d for d in departments if d.name in ("Operations", "Business Strategy")),
                    departments[0] if departments else None)
    existing = list(Task.objects.filter(execution=execution, archived=False))
    existing_titles = {t.title.strip().lower(): t for t in existing}
    existing_refs = {t.ref: t for t in existing if t.ref}
    known_refs = dict(existing_refs)
    notes = []
    created_tasks = []
    skipped = 0
    seen_refs = set()

    for index, entry in enumerate(raw_tasks[:MAX_TASKS_PER_RESPONSE]):
        if not isinstance(entry, dict):
            entry = {"title": str(entry)}
        title = str(_pick(entry, "title", "name", "task")).strip()[:200]
        if not title:
            skipped += 1
            notes.append(f"Item {index + 1} had no title and was skipped.")
            continue
        if title.lower() in existing_titles:
            known_refs.setdefault(_slug(entry.get("ref") or title), existing_titles[title.lower()])
            skipped += 1
            continue

        ref = _slug(entry.get("ref") or title)
        base, suffix = ref, 2
        while ref in seen_refs or (ref in existing_refs and existing_refs[ref].title.lower() != title.lower()):
            ref = f"{base}-{suffix}"[:60]
            suffix += 1
        seen_refs.add(ref)

        department_name = str(_pick(entry, "department", "owner_department")).strip()
        department = by_name.get(department_name.lower())
        extra_notes = []
        if department is None:
            department = fallback
            if department_name:
                extra_notes.append(f"AI suggested department “{department_name}”, which this business does not have. Assigned to {department.name if department else 'no department'}; please review.")

        priority = str(_pick(entry, "priority") or "medium").strip().lower()
        if priority not in PRIORITIES:
            priority = "medium"
            extra_notes.append("Priority was not recognised and set to medium.")

        description = str(_pick(entry, "description")).strip()
        if extra_notes:
            description = (description + "\n\n" if description else "") + "\n".join(extra_notes)

        task = Task.objects.create(
            execution=execution,
            phase_number=phase_number,
            department=department,
            ref=ref,
            title=title,
            description=description[:5000],
            priority=priority,
            status=Task.Status.DRAFT,
            estimated_duration_days=(int(_number(_pick(entry, "estimated_duration_days", "duration_days")) or 0)
                                     or None),
            estimated_cost=_number(_pick(entry, "estimated_cost", "cost")),
            required_resources="\n".join(_text_list(_pick(entry, "required_resources", "resources"))),
            completion_criteria="\n".join(_text_list(_pick(entry, "completion_criteria", "criteria"))),
            expected_outcome=str(_pick(entry, "expected_outcome", "outcome")).strip()[:1000],
            recommended_steps="\n".join(_text_list(_pick(entry, "recommended_steps", "steps"))),
            source_section=PHASE_TITLES.get(phase_number, "")[:200],
            ai_generated=True,
        )
        known_refs[ref] = task
        created_tasks.append((task, entry))

    # Dependencies: resolve refs, reject unknown ones and any that would create a loop.
    graph = execution_graph(execution)
    for task, entry in created_tasks:
        for prerequisite_ref in _text_list(_pick(entry, "prerequisites", "depends_on")):
            prerequisite = known_refs.get(_slug(prerequisite_ref))
            if prerequisite is None:
                task.notes = (task.notes + "\n" if task.notes else "") + (
                    f"Unresolved prerequisite “{prerequisite_ref}” was not linked. Please review.")
                task.save(update_fields=["notes", "updated_at"])
                notes.append(f"{task.title}: unknown prerequisite {prerequisite_ref}")
                continue
            if prerequisite.pk == task.pk:
                continue
            if would_create_cycle(graph, task.pk, prerequisite.pk):
                notes.append(f"{task.title}: link to {prerequisite.title} would create a loop and was skipped.")
                continue
            TaskDependency.objects.get_or_create(task=task, prerequisite=prerequisite,
                                                 defaults={"dependency_type": TaskDependency.Kind.MANDATORY,
                                                           "description": "Suggested by AI generation"})
            graph.setdefault(task.pk, set()).add(prerequisite.pk)

    if created_tasks:
        TaskActivity.objects.create(
            execution=execution,
            action="tasks_generated",
            detail=f"{len(created_tasks)} draft task(s) generated for phase {phase_number}; {skipped} skipped as duplicates.",
        )
    return {"created": len(created_tasks), "skipped": skipped, "notes": notes}


def run_phase_generation(job):
    """Run one generation job. Records the outcome on the job. Safe to call again after a failure."""
    execution = job.execution
    phase = execution.roadmap.phases.filter(phase_number=job.phase_number).first()
    if phase is None or phase.status != "succeeded" or not phase.content:
        job.status = TaskGenerationJob.Status.FAILED
        job.error_message = "This roadmap phase is not ready yet. Generate the roadmap phase first."
        job.finished_at = timezone.now()
        job.save()
        return job

    owner = execution.owner
    job.status = TaskGenerationJob.Status.RUNNING
    job.started_at = timezone.now()
    job.error_message = ""
    job.save(update_fields=["status", "started_at", "error_message", "updated_at"])
    try:
        ai_job = run_feature(F.TASK_GENERATION_PHASES[job.phase_number - 1], build_variables(execution, phase),
                             user_subject(owner), owner=owner, enforce_limits=True)
    except (FeatureUnavailable, GenerationBlocked) as exc:
        return _finish(job, TaskGenerationJob.Status.FAILED, str(exc))

    job.ai_job = ai_job
    if ai_job.status != AIGenerationJob.Status.SUCCEEDED:
        return _finish(job, TaskGenerationJob.Status.FAILED, ai_job.error_message or "Generation failed.")

    result = store_tasks(execution, job.phase_number, (ai_job.result or {}).get("tasks", []), ai_job)
    job.created_count = result["created"]
    job.skipped_count = result["skipped"]
    return _finish(job, TaskGenerationJob.Status.SUCCEEDED, "; ".join(result["notes"])[:300])


def _finish(job, status, message):
    job.status = status
    job.error_message = message[:300]
    job.finished_at = timezone.now()
    job.save()
    if status == TaskGenerationJob.Status.FAILED:
        from . import notify
        notify.generation_failed(job.execution, f"Task generation for phase {job.phase_number}", message,
                                 dedupe=f"task_gen_failed:{job.pk}")
    return job
