"""Seed content for AI task generation (Phase 2, Step 3): one schema and one prompt per roadmap phase.

Schemas are deliberately tolerant of nested detail. Django checks the references, dependencies and
dates after the response arrives, so a model naming a field slightly differently does not fail the run.
"""
from .features import TASK_GENERATION_PHASES
from .seed_data import SYSTEM_BASE

FOCUS = {
    1: "Idea and market validation: customer interviews, demand tests, competitor checks, offer definition.",
    2: "Business plan and finances: pricing, budget, funding, financial records, break-even tracking.",
    3: "Legal, tax and banking: registrations, licences, tax registration, bank account, policies. Mark anything "
       "that needs verification as such. Do not assume every business needs every registration.",
    4: "Build and launch: product or premises, suppliers or systems, website, launch preparation and first sales.",
    5: "Operations, growth and scaling: operating procedures, support, marketing channels, hiring, reporting.",
}

TASK_PROMPT_BODY = """Create the execution tasks for {{business_name}} for roadmap phase {{roadmap_phase}}.

Focus of this phase: __FOCUS__

Business description: {{business_description}}
Industry: {{industry}}
Location: {{city}}, {{state}}, {{country}}
Budget: {{budget}}
Business model: {{business_model}}
Target customers: {{target_audience}}
Team: {{team_size}}
Available working hours: {{available_working_hours}}
Current date: {{current_date}}
Target launch date: {{target_launch_date}}
Additional requirements: {{additional_requirements}}

Roadmap content for this phase (the source of the tasks):
{{roadmap_phase_content}}

Departments available (use these names exactly): {{business_departments}}

Tasks that already exist (do not repeat them; refer to an existing task only by its ref in prerequisites):
{{existing_tasks}}

Completed tasks: {{completed_tasks}}
Pending tasks: {{pending_tasks}}
Blocked tasks: {{blocked_tasks}}
Overdue tasks: {{overdue_tasks}}
Existing dependencies: {{task_dependencies}}
Business gaps already recorded: {{existing_business_gaps}}
Previous daily action plan: {{previous_action_plan}}

Rules:
- Produce between 5 and 15 tasks. Each must be specific to this business and executable by one person.
- Avoid vague tasks ("do marketing") and tiny steps ("open a browser").
- Give each task a ref: a lower-case slug unique in this response, for example p__PHASE__-register-business.
- department must be one of the names listed above, exactly.
- priority must be one of: low, medium, high, critical.
- estimated_duration_days is a number of days. estimated_cost is a number in the local currency, or 0 if none.
- completion_criteria are verifiable checks, one per item. recommended_steps are ordered actions.
- prerequisites lists refs of tasks that must finish first: refs from this response or existing refs.
- references: only official sources you are certain of. Otherwise return an empty list.
- Do not state legal or tax requirements as confirmed facts unless they are well established. Mark them for verification.

Return one JSON object: {"tasks": [ ... ]}. No text outside the JSON."""


def _task_item_schema():
    return {
        "type": "object",
        "required": ["title"],
        "properties": {
            "ref": {"type": "string", "maxLength": 80},
            "title": {"type": "string", "maxLength": 200},
            "description": {"type": "string", "maxLength": 2000},
            "department": {"type": "string", "maxLength": 120},
            "priority": {"type": "string", "maxLength": 20},
            "estimated_duration_days": {"type": ["number", "string"]},
            "estimated_cost": {"type": ["number", "string"]},
            "required_resources": {"type": ["array", "string"]},
            "completion_criteria": {"type": ["array", "string"]},
            "expected_outcome": {"type": "string", "maxLength": 1000},
            "recommended_steps": {"type": ["array", "string"]},
            "prerequisites": {"type": ["array", "string"]},
            "references": {"type": ["array", "string"]},
        },
    }


def task_schema():
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "required": ["tasks"],
        "properties": {
            "tasks": {"type": "array", "minItems": 1, "maxItems": 40, "items": _task_item_schema()},
        },
    }


def _prompt_for(number):
    body = TASK_PROMPT_BODY.replace("__FOCUS__", FOCUS[number]).replace("__PHASE__", str(number))
    return body


TASK_RESPONSE_SCHEMAS = [
    (feature, f"Execution tasks for roadmap phase {number}.", task_schema)
    for number, feature in enumerate(TASK_GENERATION_PHASES, start=1)
]

TASK_PROMPTS = [
    {
        "identifier": f"{feature}_V1",
        "name": f"Task generation: phase {number}",
        "feature_category": "tasks",
        "feature": feature,
        "system_prompt": SYSTEM_BASE,
        "user_prompt_template": _prompt_for(number),
    }
    for number, feature in enumerate(TASK_GENERATION_PHASES, start=1)
]
