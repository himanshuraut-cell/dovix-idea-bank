"""AI department suggestions. The AI proposes; Django filters the proposals; the user chooses what to add.

Nothing is saved when the AI answers. Departments are created only from the user's own selection.
"""
from apps.ai_engine import features as F
from apps.ai_engine.models import AIGenerationJob
from apps.ai_engine.services.generation import FeatureUnavailable, run_feature
from apps.ai_engine.services.limits import GenerationBlocked
from apps.ai_engine.services.subjects import user_subject

from .execution_logic import ExecutionError, add_department
from .gap_service import build_variables
from .models import BusinessDepartment

MAX_SUGGESTIONS = 8


def _clean(value, limit):
    return " ".join(str(value or "").split())[:limit]


def clean_suggestions(execution, raw):
    """Keep well-formed suggestions whose names the business does not already use."""
    if not isinstance(raw, list):
        return []
    taken = {name.lower() for name in BusinessDepartment.objects.filter(execution=execution)
             .values_list("name", flat=True)}
    cleaned = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        name = _clean(item.get("name"), 120)
        if not name or name.lower() in taken:
            continue
        taken.add(name.lower())
        objectives = item.get("objectives") or []
        if isinstance(objectives, str):
            objectives = objectives.splitlines()
        cleaned.append({
            "name": name,
            "description": _clean(item.get("description"), 600),
            "objectives": "\n".join(_clean(o, 200) for o in objectives if str(o).strip())[:1500],
        })
        if len(cleaned) == MAX_SUGGESTIONS:
            break
    return cleaned


def suggest(execution):
    """Ask the AI for departments. Returns (suggestions, error_message)."""
    try:
        job = run_feature(F.DEPARTMENT_SUGGESTION, build_variables(execution), user_subject(execution.owner),
                          owner=execution.owner, enforce_limits=True)
    except (FeatureUnavailable, GenerationBlocked) as exc:
        return [], str(exc)
    if job.status != AIGenerationJob.Status.SUCCEEDED:
        return [], job.error_message or "Department suggestions could not be created."
    return clean_suggestions(execution, (job.result or {}).get("departments")), ""


def add_suggestions(execution, picks):
    """Create the departments the user chose. Returns how many were added."""
    added = 0
    for item in clean_suggestions(execution, picks):
        try:
            add_department(execution, name=item["name"], description=item["description"],
                           objectives=item["objectives"])
        except ExecutionError:
            continue
        added += 1
    return added
