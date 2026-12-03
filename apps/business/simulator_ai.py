"""AI recommendations for a saved financial scenario.

Python calculates every figure. The AI reads the calculated summary and suggests what to change. Results are
stored on the scenario; nothing changes the business's own money records.
"""
from django.utils import timezone

from apps.ai_engine import features as F
from apps.ai_engine.models import AIGenerationJob
from apps.ai_engine.services.generation import FeatureUnavailable, run_feature
from apps.ai_engine.services.limits import GenerationBlocked
from apps.ai_engine.services.subjects import user_subject

from .simulator import project

MAX_RECOMMENDATIONS = 6


def _clean(value, limit):
    return " ".join(str(value or "").split())[:limit]


def describe(label, a, summary):
    """Plain-text figures for the prompt. Every number here comes from Python."""
    lines = [
        f"Scenario: {label}, {a.horizon_months} months.",
        f"Investment {a.investment}, selling price {a.price}, customers in month 1 {a.customers}, "
        f"monthly customer growth {a.monthly_growth_pct}%, variable cost {a.variable_cost} per unit, "
        f"fixed expenses {a.fixed_expenses} per month.",
        f"Total revenue {summary['total_revenue']}, total expenses {summary['total_expenses']}, "
        f"net profit {summary['net_profit']}, lowest cash position {summary['lowest_cash']}.",
        f"Break-even month: {summary['break_even_month'] or 'not reached'}. "
        f"Payback month: {summary['payback_month'] or 'not reached'}. "
        f"Break-even customers per month: {summary['break_even_customers'] or 'not available'}. "
        f"ROI: {summary['roi_pct'] if summary['roi_pct'] is not None else 'not available'}%.",
    ]
    if summary["warnings"]:
        lines.append("Warnings: " + " ".join(summary["warnings"]))
    return "\n".join(lines)


def clean_recommendations(raw):
    if not isinstance(raw, list):
        return []
    cleaned = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        title = _clean(item.get("title"), 200)
        if not title:
            continue
        cleaned.append({"title": title, "detail": _clean(item.get("detail"), 1500),
                        "area": _clean(item.get("area"), 40)})
        if len(cleaned) == MAX_RECOMMENDATIONS:
            break
    return cleaned


def recommend(scenario, label, assumptions):
    """Ask the AI about one scenario and store the answer. Returns (recommendations, error_message)."""
    execution = scenario.execution
    summary = project(assumptions).summary
    variables = {
        "business_name": execution.name,
        "business_description": str((execution.roadmap.inputs or {}).get("business_description", ""))[:1500],
        "financial_summary": describe(label, assumptions, summary),
    }
    try:
        job = run_feature(F.FINANCIAL_RECOMMENDATION, variables, user_subject(execution.owner),
                          owner=execution.owner, enforce_limits=True)
    except (FeatureUnavailable, GenerationBlocked) as exc:
        return [], str(exc)
    if job.status != AIGenerationJob.Status.SUCCEEDED:
        return [], job.error_message or "Recommendations could not be created."
    recommendations = clean_recommendations((job.result or {}).get("recommendations"))
    scenario.recommendations = recommendations
    scenario.recommendations_at = timezone.now()
    scenario.save(update_fields=["recommendations", "recommendations_at", "updated_at"])
    return recommendations, ""
