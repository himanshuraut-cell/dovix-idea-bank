"""Seed content for the daily action plan (Phase 2, Step 6).

The AI only chooses among tasks that Django has already judged eligible. The prompt says so, and the
response is checked: any task reference outside the supplied list is rejected.
"""
from .seed_data import SYSTEM_BASE

DAILY_PROMPT = (
    "Generate today's action plan for {{business_name}}.\n\n"
    "Current date: {{current_date}}\n\n"
    "Business readiness: {{business_readiness}}\n\n"
    "Pending tasks: {{pending_tasks}}\n\n"
    "Blocked tasks: {{blocked_tasks}}\n\n"
    "Overdue tasks: {{overdue_tasks}}\n\n"
    "Business gaps: {{existing_business_gaps}}\n\n"
    "Department progress: {{department_progress}}\n\n"
    "Available working hours: {{available_working_hours}}\n\n"
    "Target launch date: {{target_launch_date}}\n\n"
    "Recommend the most important executable actions for today. Explain why each action matters and "
    "estimate the required time. Reference existing task identifiers wherever possible.\n\n"
    "Rules:\n"
    "- Choose only from the candidate tasks listed under pending tasks. Use their ids exactly, for example task-12.\n"
    "- Do not recommend blocked tasks. Blocked tasks are shown only so you understand what is waiting.\n"
    "- Order items by what should happen first. Keep the total time within the available working hours.\n"
    "- Give each item a reason in one or two sentences. Give estimated_minutes as a number.\n"
    "- If a new task is clearly needed and missing, put it under suggested_tasks. These need the user's approval.\n"
    "- At most 3 suggested_tasks. Return one JSON object with focus, items, suggested_tasks and alerts."
)


def daily_schema():
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "required": ["focus", "items"],
        "properties": {
            "focus": {"type": "string", "maxLength": 400},
            "items": {
                "type": "array",
                "maxItems": 15,
                "items": {
                    "type": "object",
                    "required": ["task_id"],
                    "properties": {
                        "task_id": {"type": "string", "maxLength": 40},
                        "reason": {"type": "string", "maxLength": 600},
                        "priority": {"type": "string", "maxLength": 20},
                        "estimated_minutes": {"type": ["number", "string"]},
                        "expected_impact": {"type": "string", "maxLength": 300},
                    },
                },
            },
            "suggested_tasks": {
                "type": "array",
                "maxItems": 3,
                "items": {
                    "type": "object",
                    "required": ["title"],
                    "properties": {
                        "title": {"type": "string", "maxLength": 200},
                        "description": {"type": "string", "maxLength": 1000},
                        "reason": {"type": "string", "maxLength": 600},
                        "priority": {"type": "string", "maxLength": 20},
                        "estimated_minutes": {"type": ["number", "string"]},
                    },
                },
            },
            "alerts": {"type": ["array", "string"]},
        },
    }


DAILY_RESPONSE_SCHEMAS = [
    ("DAILY_ACTION_PLAN", "Daily action plan: focus, ordered actions with reasons, and optional new-task suggestions.",
     daily_schema),
]

DAILY_PROMPTS = [
    {
        "identifier": "DAILY_ACTION_PLAN_V1",
        "name": "Daily action plan",
        "feature_category": "tasks",
        "feature": "DAILY_ACTION_PLAN",
        "system_prompt": (
            "You are a business execution assistant. Recommend practical and prioritised daily actions based on "
            "the supplied business progress. Respect task dependencies, deadlines, available working hours and "
            "existing business priorities. Return the response in the specified JSON format."
        ),
        "user_prompt_template": DAILY_PROMPT,
    }
]
