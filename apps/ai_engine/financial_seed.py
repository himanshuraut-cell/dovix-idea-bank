"""Seed content for AI financial recommendations (Phase 3, Step 1).

The AI reads figures that Python has already calculated. It is told not to recalculate them or invent any.
"""

FINANCIAL_PROMPT = (
    "Review the financial scenario for {{business_name}} and recommend what to do.\n\n"
    "Business description: {{business_description}}\n\n"
    "Scenario figures: {{financial_summary}}\n\n"
    "Rules:\n"
    "- Base every recommendation on the figures above, and quote the figure you rely on in the detail.\n"
    "- Do not recalculate the numbers and do not invent figures that are not given.\n"
    "- Give 3 to 6 recommendations. Each needs a short title, a detail and an area: pricing, costs, growth, "
    "funding or risk.\n"
    "- Return one JSON object: {\"recommendations\": [ ... ]}."
)


def financial_schema():
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "required": ["recommendations"],
        "properties": {
            "recommendations": {
                "type": "array",
                "maxItems": 6,
                "items": {
                    "type": "object",
                    "required": ["title"],
                    "properties": {
                        "title": {"type": "string", "maxLength": 200},
                        "detail": {"type": "string", "maxLength": 1500},
                        "area": {"type": "string", "maxLength": 40},
                    },
                },
            }
        },
    }


FINANCIAL_RESPONSE_SCHEMAS = [
    ("FINANCIAL_RECOMMENDATION", "Financial recommendations for a simulated scenario.", financial_schema),
]

FINANCIAL_PROMPTS = [
    {
        "identifier": "FINANCIAL_RECOMMENDATION_V1",
        "name": "Financial scenario recommendations",
        "feature_category": "tasks",
        "feature": "FINANCIAL_RECOMMENDATION",
        "system_prompt": (
            "You are a practical financial advisor for small businesses. Explain what the supplied figures mean "
            "and what to change. Be specific and honest about risk. Return the response in the specified JSON format."
        ),
        "user_prompt_template": FINANCIAL_PROMPT,
    }
]
