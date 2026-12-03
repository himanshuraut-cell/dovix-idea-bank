"""Data for the registered user's dashboard. Everything is read from the user's own records."""
from django.urls import reverse

from apps.ai_engine import features as F
from apps.ai_engine.models import AIGenerationJob

from .models import BusinessExecution, BusinessIdea, BusinessValidation, Roadmap, RoadmapPhase, Task

RECENT_LIMIT = 5
GENERATION_LIMIT = 10

# Kinds of saved item the dashboard can rename or delete. Each maps to its model and the URL it opens.
SAVED_KINDS = {
    "idea": BusinessIdea,
    "validation": BusinessValidation,
    "roadmap": Roadmap,
}


def _generation_link(job):
    if job.feature_identifier == F.IDEA_DISCOVERY and job.status == AIGenerationJob.Status.SUCCEEDED:
        return reverse("business:results", args=[job.pk])
    if job.feature_identifier == F.IDEA_VALIDATION and job.status == AIGenerationJob.Status.SUCCEEDED:
        return reverse("business:validation_report", args=[job.pk])
    if job.feature_identifier.startswith("ROADMAP_PHASE_"):
        phase = job.roadmap_phases.select_related("roadmap").first()
        if phase is not None:
            return reverse("business:roadmap_detail", args=[phase.roadmap_id])
    return None


PHASE_NAMES = [
    "Idea & Market Validation",
    "Business Plan & Finances",
    "Legal, Tax & Banking Setup",
    "Build & Launch",
    "Operations, Growth & Scaling",
]
PHASE_COUNT = len(PHASE_NAMES)
# Share of one phase that counts towards progress, by phase status.
PHASE_WEIGHT = {
    RoadmapPhase.Status.SUCCEEDED: 1.0,
    RoadmapPhase.Status.RUNNING: 0.5,
}


def _roadmap_progress(roadmap):
    """Percent of the five phases that are ready, plus one step entry per phase for the stepper."""
    phases = {phase.phase_number: phase for phase in roadmap.phases.all()}
    steps = []
    current_found = False
    for number, name in enumerate(PHASE_NAMES, start=1):
        phase = phases.get(number)
        status = phase.status if phase else RoadmapPhase.Status.PENDING
        if status == RoadmapPhase.Status.SUCCEEDED:
            state = "done"
        elif not current_found:
            state = "current"
            current_found = True
        else:
            state = "upcoming"
        steps.append({
            "number": number,
            "name": name,
            "state": state,
            "percent": round(PHASE_WEIGHT.get(status, 0) * 100),
            "failed": status == RoadmapPhase.Status.FAILED,
        })
    total = sum(PHASE_WEIGHT.get(phase.status, 0) for phase in phases.values())
    percent = round(total / PHASE_COUNT * 100)
    return percent, steps


def build_dashboard(user):
    ideas = BusinessIdea.objects.filter(owner=user)
    validations = BusinessValidation.objects.filter(owner=user)
    roadmaps = Roadmap.objects.filter(owner=user).prefetch_related("phases")
    generations = AIGenerationJob.objects.filter(owner=user).order_by("-created_at")[:GENERATION_LIMIT]

    businesses = []
    for roadmap in roadmaps[:RECENT_LIMIT]:
        percent, _ = _roadmap_progress(roadmap)
        businesses.append({"roadmap": roadmap, "percent": percent})

    latest = roadmaps.first()
    readiness, steps = _roadmap_progress(latest) if latest else (0, [])

    return {
        "counts": {
            "ideas": ideas.count(),
            "validations": validations.count(),
            "roadmaps": roadmaps.count(),
            "active_businesses": BusinessExecution.objects.filter(
                owner=user, status=BusinessExecution.Status.ACTIVE).count(),
            "pending_tasks": Task.objects.filter(
                execution__owner=user, archived=False,
                status__in=[Task.Status.PENDING, Task.Status.IN_PROGRESS, Task.Status.BLOCKED]).count(),
        },
        "businesses": businesses,
        "latest_roadmap": latest,
        "roadmap_steps": steps,
        "readiness": readiness,
        "ideas": ideas[:RECENT_LIMIT],
        "validations": validations[:RECENT_LIMIT],
        "roadmaps": roadmaps[:RECENT_LIMIT],
        "generations": [
            {
                "feature": job.get_feature_identifier_display(),
                "status": job.get_status_display(),
                "status_key": job.status,
                "reason": (job.error_message or "The AI service did not return a usable answer. Try again.")
                if job.status == "failed" else "",
                "created_at": job.created_at,
                "link": _generation_link(job),
            }
            for job in generations
        ],
    }
