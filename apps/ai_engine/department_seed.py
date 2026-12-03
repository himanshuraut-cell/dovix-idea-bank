"""Seed content for AI department suggestions.

The AI proposes departments the business does not have yet. Django drops names that already exist, trims
lengths, and shows the rest for the user to choose from. Nothing is saved until the user confirms.
"""

DEPARTMENT_PROMPT = (
    "Suggest departments that {{business_name}} should set up to run its operations.\n\n"
    "Business description: {{business_description}}\n\n"
    "Business roadmap: {{roadmap}}\n\n"
    "Departments the business already has, with progress: {{department_progress}}\n\n"
    "Pending tasks: {{pending_tasks}}\n\n"
    "Rules:\n"
    "- Suggest between 1 and 8 departments. Do not suggest any department already listed above, or a "
    "renamed version of one.\n"
    "- Each department needs a short name, a one-sentence description and 2 to 5 concrete objectives.\n"
    "- Base suggestions on the business description, roadmap and pending tasks. Do not invent facts about the business.\n"
    "- Return one JSON object: {\"departments\": [ ... ]}."
)


def department_schema():
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "required": ["departments"],
        "properties": {
            "departments": {
                "type": "array",
                "maxItems": 8,
                "items": {
                    "type": "object",
                    "required": ["name"],
                    "properties": {
                        "name": {"type": "string", "maxLength": 120},
                        "description": {"type": "string", "maxLength": 600},
                        "objectives": {"type": ["array", "string"]},
                    },
                },
            }
        },
    }


DEPARTMENT_RESPONSE_SCHEMAS = [
    ("DEPARTMENT_SUGGESTION", "Department suggestions: names, descriptions and objectives.", department_schema),
]

DEPARTMENT_PROMPTS = [
    {
        "identifier": "DEPARTMENT_SUGGESTION_V1",
        "name": "Department suggestions",
        "feature_category": "tasks",
        "feature": "DEPARTMENT_SUGGESTION",
        "system_prompt": (
            "You are an experienced operations consultant who sets up small businesses. Suggest departments "
            "that are genuinely useful for the business described. Return the response in the specified JSON format."
        ),
        "user_prompt_template": DEPARTMENT_PROMPT,
    }
]
