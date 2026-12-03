"""Roadmap rules shared by the views and the background task."""
from datetime import timedelta

from django.utils import timezone

from apps.ai_engine import features as F
from apps.ai_engine.models import AIFeatureConfiguration
from apps.core.models import PlatformSettings

from .finance import project
from .models import Roadmap, RoadmapPhase

PHASE_TITLES = {
    1: "Idea & Market Validation",
    2: "Business Plan & Finances",
    3: "Legal, Tax & Banking Setup",
    4: "Build & Launch",
    5: "Operations, Growth & Scaling",
}
PHASE_NUMBERS = [1, 2, 3, 4, 5]
MAX_CONTEXT_CHARS = 2500


def phase_feature(number):
    return F.ROADMAP_PHASES[number - 1]


def readiness_problem():
    """Return a user-safe message if any of the five phases cannot run, otherwise None."""
    if not PlatformSettings.load().ai_enabled:
        return "AI generation is paused right now. Please try again later."
    configs = {c.identifier: c for c in AIFeatureConfiguration.objects.select_related("primary_model")
               .filter(identifier__in=F.ROADMAP_PHASES)}
    for number in PHASE_NUMBERS:
        config = configs.get(phase_feature(number))
        if config is None or not config.is_enabled or config.primary_model is None:
            return "The business roadmap is not fully configured yet. Ask an administrator to enable all five phases."
    return None


def create_roadmap(inputs, subject, owner=None, validation_summary=None, guest_ttl_hours=None):
    roadmap = Roadmap.objects.create(
        owner=owner or getattr(subject, "user", None),
        subject_key=subject.key,
        title=(inputs.get("business_name") or "Business roadmap")[:200],
        inputs=inputs,
        validation_summary=validation_summary,
        status=Roadmap.Status.QUEUED,
        current_stage="Waiting to start",
        expires_at=(timezone.now() + timedelta(hours=guest_ttl_hours)) if subject.is_guest and guest_ttl_hours else None,
    )
    for number in PHASE_NUMBERS:
        RoadmapPhase.objects.create(roadmap=roadmap, phase_number=number)
    return roadmap


def validation_text(summary):
    if not summary:
        return ""
    parts = [f"Recommendation: {summary.get('recommendation', '')}."]
    if summary.get("reasoning"):
        parts.append(f"Reasoning: {summary['reasoning']}")
    next_steps = summary.get("next_steps") or []
    if next_steps:
        parts.append("Next steps: " + "; ".join(next_steps[:5]))
    return " ".join(parts)[:3000]


def previous_context(roadmap, number):
    """Short summaries of earlier phases that finished successfully, to keep the plan consistent."""
    lines = []
    for phase in roadmap.phases.filter(phase_number__lt=number, status=RoadmapPhase.Status.SUCCEEDED):
        content = phase.content or {}
        recs = "; ".join((content.get("actionable_recommendations") or [])[:3])
        lines.append(f"Phase {phase.phase_number} ({PHASE_TITLES[phase.phase_number]}): "
                     f"{content.get('phase_overview', '')[:500]} Key recommendations: {recs}")
        calc = content.get("financial_calculations")
        if calc and "scenarios" in calc:
            expected = calc["scenarios"]["expected"]
            lines.append(f"Calculated: break-even at {calc['break_even_units_per_month']} units per month; "
                         f"expected case profit {expected['monthly_profit']} per month.")
    return "\n".join(lines)[:MAX_CONTEXT_CHARS]


def phase_variables(roadmap, number):
    variables = dict(roadmap.inputs or {})
    variables["validation_report"] = validation_text(roadmap.validation_summary)
    variables["previous_phase_context"] = previous_context(roadmap, number)
    return variables


def finance_block(content):
    """Adds deterministic calculations to Phase 2 content. Other phases are returned unchanged."""
    result = dict(content)
    result["financial_calculations"] = project(content.get("financial_model"))
    return result


def finalize_status(roadmap):
    phases = list(roadmap.phases.all())
    succeeded = sum(1 for p in phases if p.status == RoadmapPhase.Status.SUCCEEDED)
    if succeeded == len(phases):
        roadmap.status = Roadmap.Status.COMPLETED
        roadmap.current_stage = "Completed"
    elif succeeded:
        roadmap.status = Roadmap.Status.PARTIAL
        roadmap.current_stage = "Some phases need attention"
    else:
        roadmap.status = Roadmap.Status.FAILED
        roadmap.current_stage = "Generation failed"
    roadmap.finished_at = timezone.now()
    roadmap.save(update_fields=["status", "current_stage", "finished_at", "updated_at"])


def status_payload(roadmap):
    phases = roadmap.phases.all()
    return {
        "status": roadmap.status,
        "is_running": roadmap.is_running or any(p.status == RoadmapPhase.Status.RUNNING for p in phases),
        "stage": roadmap.current_stage,
        "phases": [
            {
                "number": p.phase_number,
                "title": PHASE_TITLES[p.phase_number],
                "status": p.status,
                "status_label": p.get_status_display(),
                "error": p.error_message,
            }
            for p in phases
        ],
    }


SECTION_HEADING_KEYS = ("heading", "section_title", "title", "section", "name")


def _pick(entry, keys, default=""):
    for key in keys:
        value = entry.get(key)
        if value not in (None, "", [], {}):
            return value if isinstance(value, str) else _text(value)
    return default


def _text(value):
    if isinstance(value, dict):
        return "; ".join(f"{k.replace('_', ' ')}: {_text(v)}" for k, v in value.items())
    if isinstance(value, list):
        return "; ".join(_text(v) for v in value)
    return str(value)


def _as_dict(entry, first_key):
    return entry if isinstance(entry, dict) else {first_key: str(entry)}


def _classification(value):
    return str(value or "requires_verification").strip().lower().replace(" ", "_").replace("-", "_")


def normalize_content(content):
    """Tidy a saved phase so the page can show it, whatever field names the model used."""
    result = dict(content)

    sections = []
    for index, section in enumerate(content.get("sections") or [], start=1):
        section = _as_dict(section, "content")
        heading = _pick(section, SECTION_HEADING_KEYS, f"Section {index}")
        sections.append({**section, "heading": heading, "content": _pick(section, ("content", "details", "text")),
                         "basis": _pick(section, ("basis", "label"), "estimate")})
    result["sections"] = sections

    costs = []
    for entry in content.get("estimated_costs") or []:
        entry = _as_dict(entry, "item")
        costs.append({"item": _pick(entry, ("item", "name", "type", "category", "description"), "Cost"),
                      "estimate": _pick(entry, ("estimate", "cost", "amount", "value", "range", "total_estimate")),
                      "basis": _pick(entry, ("basis", "classification"), "estimate")})
    if costs or "estimated_costs" in content:
        result["estimated_costs"] = costs

    sources = []
    for entry in content.get("sources") or []:
        entry = _as_dict(entry, "title")
        title = _pick(entry, ("title", "source_name", "name", "publisher", "source", "url"))
        if title:
            sources.append({"title": title, "url": _pick(entry, ("url", "link"))})
    result["sources"] = sources

    requirements = []
    for entry in content.get("requirements") or []:
        entry = _as_dict(entry, "name")
        requirements.append({
            "name": _pick(entry, ("name", "requirement", "item", "title"), "Requirement"),
            "classification": _classification(_pick(entry, ("classification", "type", "status"))),
            "why_it_applies": _pick(entry, ("why_it_applies", "why", "reason", "applies_because", "description")),
            "verification_note": _pick(entry, ("verification_note", "verification", "note", "source")),
        })
    if requirements or "requirements" in content:
        result["requirements"] = requirements

    kpis = []
    for entry in content.get("key_performance_indicators") or []:
        entry = _as_dict(entry, "metric")
        kpis.append({"metric": _pick(entry, ("metric", "name", "kpi", "indicator"), "Metric"),
                     "target_note": _pick(entry, ("target_note", "target", "target_value", "description"))})
    if kpis or "key_performance_indicators" in content:
        result["key_performance_indicators"] = kpis

    return result
