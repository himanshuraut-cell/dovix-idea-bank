"""Carries a chosen idea from Discovery into Validation and Roadmap without asking the user to retype it.

The handoff is stored in the session. Steps 4 and 5 read it with read_handoff() to pre-fill their forms.
"""

HANDOFF_SESSION_KEY = "business_handoff"
HANDOFF_TARGETS = {"validate", "roadmap"}


def build_handoff(idea, inputs, source_job_id=None, source_index=None):
    """idea: the AI idea dict. inputs: the discovery inputs it was generated from."""
    inputs = inputs or {}
    return {
        "source": "discovery",
        "job_id": source_job_id,
        "idea_index": source_index,
        "business_name": idea.get("business_name", ""),
        "business_description": idea.get("business_concept", ""),
        "proposed_solution": idea.get("proposed_solution", ""),
        "problem_statement": idea.get("problem_being_solved", ""),
        "target_audience": idea.get("target_audience", "") or inputs.get("target_audience", ""),
        "revenue_model": idea.get("revenue_model", ""),
        "estimated_investment": idea.get("estimated_initial_investment", ""),
        "launch_timeline": idea.get("estimated_launch_timeline", ""),
        "industry": inputs.get("industry", ""),
        "country": inputs.get("country", ""),
        "state": inputs.get("state", ""),
        "city": inputs.get("city", ""),
        "budget": inputs.get("budget", ""),
        "business_type": inputs.get("business_type", ""),
        "team_size": inputs.get("team_size", ""),
        "skills": inputs.get("skills", ""),
        "experience_level": inputs.get("experience_level", ""),
        "additional_requirements": inputs.get("additional_requirements", ""),
    }


def store_handoff(request, handoff):
    request.session[HANDOFF_SESSION_KEY] = handoff


def read_handoff(request):
    return request.session.get(HANDOFF_SESSION_KEY)


ROADMAP_FIELDS = [
    "business_name", "business_description", "industry", "country", "state", "city", "budget",
    "business_type", "team_size", "target_audience", "additional_requirements",
]


def roadmap_handoff(inputs, summary, source="validation", source_job_id=None):
    """Handoff for the roadmap. `summary` is the validation summary, so the roadmap stays consistent with it."""
    inputs = inputs or {}
    handoff = {key: inputs.get(key, "") for key in ROADMAP_FIELDS}
    handoff.update({
        "source": source,
        "job_id": source_job_id,
        "idea_index": None,
        "validation_summary": summary,
    })
    return handoff
