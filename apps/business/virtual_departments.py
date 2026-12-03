"""AI virtual departments: chat, task recommendations you approve, and work reports on tasks.

Django decides what each department may read, saves what the AI said, and creates a task only when you approve
a recommendation. The AI never marks a task completed; that stays with you, through the normal task rules.
"""
from apps.ai_engine import features as F
from apps.ai_engine.models import AIGenerationJob
from apps.ai_engine.services.generation import FeatureUnavailable, run_feature
from apps.ai_engine.services.limits import GenerationBlocked
from apps.ai_engine.services.subjects import user_subject

from .gap_service import build_variables
from .models import (
    CompetitorSnapshot,
    DepartmentConversation,
    DepartmentMessage,
    DepartmentWork,
    Task,
    TaskActivity,
)

HISTORY_MESSAGES = 10
MAX_CONTEXT = 6000
MAX_RECOMMENDATIONS = 5
PRIORITIES = {"low", "medium", "high", "critical"}
CRITERIA_STATUSES = {"met", "not_met", "unknown"}
CONFIDENCE_LEVELS = {"low", "medium", "high"}


class DepartmentProblem(Exception):
    """A user-facing reason why a department could not do what was asked."""


def _text(value, limit):
    return " ".join(str(value or "").split())[:limit]


def _lines(value, limit):
    return str(value or "").strip()[:limit]


def _competitor_lines(execution):
    lines = []
    for competitor in execution.competitors.filter(is_active=True):
        snapshot = competitor.snapshots.filter(status=CompetitorSnapshot.Status.OK).first()
        if snapshot is None:
            lines.append(f"- {competitor.name}: not read yet.")
        else:
            prices = ", ".join(snapshot.prices[:4]) or "none found"
            lines.append(f"- {competitor.name}: prices {prices}; {len(snapshot.offers)} offer(s) found.")
    return "\n".join(lines) or "No competitors are monitored."


def business_context(execution, department):
    """Only the sections this department may read. Everything comes from the database, not from the user."""
    variables = build_variables(execution)
    parts = []
    if department.allows("roadmap"):
        parts.append("Roadmap:\n" + variables.get("roadmap", "None."))
    if department.allows("tasks"):
        parts.append("Completed tasks:\n" + variables.get("completed_tasks", "None."))
        parts.append("Pending tasks:\n" + variables.get("pending_tasks", "None."))
        parts.append("Blocked tasks:\n" + variables.get("blocked_tasks", "None."))
    if department.allows("department_progress"):
        parts.append("Department progress: " + variables.get("department_progress", "None."))
    if department.allows("financials"):
        parts.append("Financial summary: " + variables.get("financial_summary", "None."))
    if department.allows("competitors"):
        parts.append("Competitors:\n" + _competitor_lines(execution))
    return ("\n\n".join(parts) or "No business information is shared with this department.")[:MAX_CONTEXT]


def task_details(task):
    parts = []
    if task.description:
        parts.append(f"Description: {task.description}")
    if task.expected_outcome:
        parts.append(f"Expected outcome: {task.expected_outcome}")
    if task.criteria:
        parts.append("Completion criteria:\n" + "\n".join(f"- {c}" for c in task.criteria))
    if task.steps:
        parts.append("Recommended steps:\n" + "\n".join(f"- {s}" for s in task.steps))
    if task.resources:
        parts.append("Required resources: " + "; ".join(task.resources))
    if task.due_date:
        parts.append(f"Due: {task.due_date:%d %b %Y}")
    if task.notes:
        parts.append("Notes so far:\n" + task.notes[-500:])
    return ("\n".join(parts) or "No further details.")[:MAX_CONTEXT]


def _history(conversation, department):
    recent = list(conversation.messages.order_by("-created_at")[:HISTORY_MESSAGES])[::-1]
    lines = []
    for message in recent:
        speaker = "User" if message.role == DepartmentMessage.Role.USER else department.name
        lines.append(f"{speaker}: {message.content[:800]}")
    return "\n".join(lines) or "No messages yet."


def clean_recommendations(raw):
    if not isinstance(raw, list):
        return []
    cleaned = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        title = _text(item.get("title"), 200)
        if not title:
            continue
        priority = _text(item.get("priority"), 12).lower()
        cleaned.append({
            "title": title,
            "description": _lines(item.get("description"), 1000),
            "priority": priority if priority in PRIORITIES else "medium",
            "task_id": None,
        })
        if len(cleaned) == MAX_RECOMMENDATIONS:
            break
    return cleaned


def ask(conversation, text, actor=None):
    """Send one question to a department and save the exchange. Returns the department's message."""
    execution = conversation.execution
    department = conversation.department
    question = (text or "").strip()[:2000]
    if not question:
        raise DepartmentProblem("Write a question first.")
    variables = {
        "department_name": department.name,
        "department_responsibilities": department.responsibilities,
        "business_name": execution.name,
        "business_context": business_context(execution, department),
        "conversation_history": _history(conversation, department) + f"\nUser: {question}",
    }
    try:
        job = run_feature(F.VIRTUAL_DEPARTMENT_CHAT, variables, user_subject(execution.owner),
                          owner=execution.owner, enforce_limits=True)
    except (FeatureUnavailable, GenerationBlocked) as exc:
        raise DepartmentProblem(str(exc)) from exc
    if job.status != AIGenerationJob.Status.SUCCEEDED:
        raise DepartmentProblem(job.error_message or "The department could not answer. Try again.")
    result = job.result or {}
    reply = _lines(result.get("reply"), 4000)
    if not reply:
        raise DepartmentProblem("The department returned an empty answer. Try again.")
    DepartmentMessage.objects.create(conversation=conversation, role=DepartmentMessage.Role.USER, content=question)
    message = DepartmentMessage.objects.create(
        conversation=conversation, role=DepartmentMessage.Role.ASSISTANT, content=reply,
        recommended_tasks=clean_recommendations(result.get("recommended_tasks")), ai_job=job)
    conversation.save(update_fields=["updated_at"])
    return message


def approve_recommendation(message, index, actor):
    """Create the task for one recommendation. Only ever runs from a button press by the user."""
    items = list(message.recommended_tasks or [])
    if not 0 <= index < len(items):
        raise DepartmentProblem("That recommendation is no longer available.")
    item = items[index]
    if item.get("task_id"):
        raise DepartmentProblem("A task was already created from this recommendation.")
    execution = message.conversation.execution
    department = message.conversation.department
    task = Task.objects.create(
        execution=execution, title=item["title"][:200], description=item.get("description", ""),
        priority=item.get("priority", Task.Priority.MEDIUM), status=Task.Status.PENDING,
        source_section=f"{department.name} recommendation"[:200], ai_generated=True,
    )
    TaskActivity.objects.create(execution=execution, actor=actor, task=task, action="task_created",
                                detail=f"{department.name} recommended: {task.title}"[:400])
    item["task_id"] = task.pk
    message.recommended_tasks = items
    message.save(update_fields=["recommended_tasks", "updated_at"])
    return task


def _strings(raw, limit):
    if not isinstance(raw, list):
        return []
    return [_text(item, 300) for item in raw if _text(item, 300)][:limit]


def clean_report(raw):
    raw = raw if isinstance(raw, dict) else {}
    deliverables = []
    for item in raw.get("deliverables") if isinstance(raw.get("deliverables"), list) else []:
        if isinstance(item, dict) and _text(item.get("title"), 200):
            deliverables.append({"title": _text(item.get("title"), 200),
                                 "content": _lines(item.get("content"), 3000)})
    criteria = []
    for item in raw.get("criteria_check") if isinstance(raw.get("criteria_check"), list) else []:
        if isinstance(item, dict) and _text(item.get("criterion"), 300):
            status = _text(item.get("status"), 12).lower()
            criteria.append({"criterion": _text(item.get("criterion"), 300),
                             "status": status if status in CRITERIA_STATUSES else "unknown",
                             "evidence": _text(item.get("evidence"), 600)})
    confidence = _text(raw.get("confidence"), 10).lower()
    return {
        "summary": _lines(raw.get("summary"), 1500),
        "deliverables": deliverables[:6],
        "criteria_check": criteria[:12],
        "open_questions": _strings(raw.get("open_questions"), 8),
        "next_actions": _strings(raw.get("next_actions"), 8),
        "confidence": confidence if confidence in CONFIDENCE_LEVELS else "medium",
    }


def work_on_task(execution, task, department, note, actor):
    """Ask a department to do the work for one task and keep its report. The task itself is not changed."""
    if task.status == Task.Status.COMPLETED:
        raise DepartmentProblem("This task is already completed.")
    if task.archived:
        raise DepartmentProblem("Restore this task before asking a department to work on it.")
    variables = {
        "department_name": department.name,
        "department_responsibilities": department.responsibilities,
        "business_name": execution.name,
        "business_context": business_context(execution, department),
        "task_title": task.title,
        "task_details": task_details(task),
    }
    try:
        job = run_feature(F.VIRTUAL_DEPARTMENT_TASK, variables, user_subject(execution.owner),
                          owner=execution.owner, enforce_limits=True)
    except (FeatureUnavailable, GenerationBlocked) as exc:
        raise DepartmentProblem(str(exc)) from exc
    if job.status != AIGenerationJob.Status.SUCCEEDED:
        raise DepartmentProblem(job.error_message or "The department could not finish the report. Try again.")
    report = clean_report(job.result)
    if not report["summary"]:
        raise DepartmentProblem("The department returned no report. Try again.")
    work = DepartmentWork.objects.create(execution=execution, task=task, department=department,
                                         note=_text(note, 300), report=report, ai_job=job, created_by=actor)
    TaskActivity.objects.create(execution=execution, actor=actor, task=task, action="department_work",
                                detail=f"{department.name} prepared a report"[:400])
    return work


def conversation_for(execution, department):
    conversation, _ = DepartmentConversation.objects.get_or_create(execution=execution, department=department)
    return conversation
