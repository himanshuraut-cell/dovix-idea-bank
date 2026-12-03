"""Seed content for the business gap detection audit (Phase 2, Step 5).

The prompt follows the brief's example. The schema is tolerant of nested detail; Django checks the
phase numbers, departments, task references and category keys after the response arrives.
"""
from .seed_data import SYSTEM_BASE

GAP_PROMPT = (
    "Analyse the current business execution status of {{business_name}}.\n\n"
    "Business description: {{business_description}}\n\n"
    "Business roadmap: {{roadmap}}\n\n"
    "Completed tasks: {{completed_tasks}}\n\n"
    "Pending tasks: {{pending_tasks}}\n\n"
    "Blocked tasks: {{blocked_tasks}}\n\n"
    "Department progress: {{department_progress}}\n\n"
    "Financial summary: {{financial_summary}}\n\n"
    "Existing business gaps: {{existing_business_gaps}}\n\n"
    "Identify missing requirements, operational weaknesses and potential risks. Provide severity, supporting "
    "evidence, recommended solutions and actionable task suggestions. Avoid duplicate gaps.\n\n"
    "Rules:\n"
    "- Use one of these category keys exactly: market_validation, financial_planning, legal_compliance, "
    "product_development, marketing_sales, operations, growth, other.\n"
    "- severity must be one of: critical, high, medium, low.\n"
    "- confidence must be confirmed or requires_verification. If the supplied information does not show the "
    "gap clearly, use requires_verification. Missing information is not proof that work was not done.\n"
    "- evidence must quote or summarise what in the supplied information shows the gap. Leave it empty if there is none.\n"
    "- Do not repeat any gap already listed under existing business gaps; only add genuinely new ones.\n"
    "- Refer to tasks only by their reference in related_task_refs.\n"
    "- Give 0 to 12 gaps. Return one JSON object: {\"gaps\": [ ... ]}."
)


def gap_schema():
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "required": ["gaps"],
        "properties": {
            "gaps": {
                "type": "array",
                "maxItems": 12,
                "items": {
                    "type": "object",
                    "required": ["title"],
                    "properties": {
                        "title": {"type": "string", "maxLength": 200},
                        "description": {"type": "string", "maxLength": 2000},
                        "category": {"type": "string", "maxLength": 60},
                        "severity": {"type": "string", "maxLength": 20},
                        "related_phase": {"type": ["number", "string"]},
                        "related_department": {"type": "string", "maxLength": 120},
                        "evidence": {"type": ["array", "string"]},
                        "potential_impact": {"type": "string", "maxLength": 1500},
                        "recommended_solution": {"type": "string", "maxLength": 1500},
                        "suggested_action": {"type": "string", "maxLength": 1000},
                        "estimated_effort": {"type": "string", "maxLength": 120},
                        "related_task_refs": {"type": ["array", "string"]},
                        "suggested_task_title": {"type": "string", "maxLength": 200},
                        "confidence": {"type": "string", "maxLength": 40},
                        "confidence_note": {"type": "string", "maxLength": 800},
                    },
                },
            }
        },
    }


GAP_RESPONSE_SCHEMAS = [
    ("BUSINESS_GAP_DETECTION", "Business gap detection audit: gaps with severity and evidence.", gap_schema),
]

GAP_PROMPTS = [
    {
        "identifier": "BUSINESS_GAP_DETECTION_V1",
        "name": "Business gap detection",
        "feature_category": "tasks",
        "feature": "BUSINESS_GAP_DETECTION",
        "system_prompt": (
            "You are an experienced business operations and risk assessment specialist. Analyse the supplied "
            "business information and identify actionable gaps supported by available evidence. Distinguish "
            "confirmed issues from missing information. Do not invent business facts, financial records or "
            "legal requirements. Return the response in the specified JSON format."
        ),
        "user_prompt_template": GAP_PROMPT,
    }
]
