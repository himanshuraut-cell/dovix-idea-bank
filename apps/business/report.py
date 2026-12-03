"""Turns a validation report (JSON from the AI) into ordered, labelled sections for the templates."""

REPORT_SECTIONS = [
    ("business_overview", "Business overview"),
    ("market_analysis", "Market analysis"),
    ("target_audience", "Target audience"),
    ("competitor_analysis", "Competitor analysis"),
    ("business_feasibility", "Business feasibility"),
    ("swot_analysis", "SWOT analysis"),
    ("risk_analysis", "Risk analysis"),
    ("validation_strategy", "Validation strategy"),
]

RECOMMENDATION_LABELS = {
    "proceed": "Proceed",
    "refine": "Refine the idea",
    "validate_further": "Validate further before investing",
}

RECOMMENDATION_STYLE = {
    "proceed": "badge-success",
    "refine": "badge",
    "validate_further": "badge-warning",
}


def humanize(key):
    text = key.replace("_", " ").strip()
    return text[:1].upper() + text[1:]


def _as_text(value):
    """Models sometimes return objects inside a section. Show them as readable text instead."""
    if isinstance(value, dict):
        return "; ".join(f"{humanize(k)}: {_as_text(v)}" for k, v in value.items() if v not in (None, ""))
    if isinstance(value, list):
        return "; ".join(_as_text(v) for v in value if v not in (None, ""))
    return "" if value is None else str(value)


def _items(body):
    rows = []
    if not isinstance(body, dict):
        body = {"details": body} if body else {}
    for key, value in body.items():
        if isinstance(value, list):
            entries = [_as_text(entry) for entry in value if entry not in (None, "")]
            rows.append({"label": humanize(key), "value": entries, "is_list": True})
        else:
            rows.append({"label": humanize(key), "value": _as_text(value), "is_list": False})
    return rows


def build_sections(report):
    sections = []
    for key, title in REPORT_SECTIONS:
        if key in report:
            sections.append({"key": key, "title": title, "items": _items(report.get(key))})
    return sections


def final_assessment(report):
    final = report.get("final_assessment") or {}
    recommendation = final.get("recommendation", "")
    return {
        "recommendation": recommendation,
        "recommendation_label": RECOMMENDATION_LABELS.get(recommendation, recommendation or "Not stated"),
        "recommendation_style": RECOMMENDATION_STYLE.get(recommendation, "badge"),
        "items": _items({k: v for k, v in final.items() if k != "recommendation"}),
        "reasoning": final.get("reasoning", ""),
        "assumptions": final.get("assumptions", []),
        "next_steps": final.get("recommended_next_steps", []),
        "improvements": final.get("suggested_improvements", []),
    }


def sources(report):
    return report.get("sources") or []


def summary_for_roadmap(report):
    """Short summary passed to the roadmap so it stays consistent with the validation."""
    final = final_assessment(report)
    return {
        "recommendation": final["recommendation_label"],
        "reasoning": final["reasoning"],
        "next_steps": final["next_steps"],
        "improvements": final["improvements"],
        "assumptions": final["assumptions"],
    }
