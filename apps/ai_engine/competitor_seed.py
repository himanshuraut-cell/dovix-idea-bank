"""Seed content for competitor monitoring (Phase 3, Step 2).

Discovery suggests candidates. Django reads each website before it is treated as checked, and drops entries
without a valid address. Analysis reviews facts that Django has already read.
"""

DISCOVERY_PROMPT = (
    "Suggest real competitors for {{business_name}}.\n\n"
    "Business description: {{business_description}}\n"
    "Industry: {{industry}}\n"
    "Country: {{country}}\n"
    "State: {{state}}\n"
    "Target audience: {{target_audience}}\n\n"
    "Rules:\n"
    "- Suggest between 3 and 8 companies that sell to the same audience in the same market.\n"
    "- Only include companies you are confident exist, and give each company's official website address.\n"
    "- If you are not sure of a website, leave that company out. Never invent a company or a web address.\n"
    "- Give a short reason why each one is relevant.\n"
    "- Return one JSON object: {\"competitors\": [ ... ]}."
)

ANALYSIS_PROMPT = (
    "Review the competitors of {{business_name}}.\n\n"
    "Business description: {{business_description}}\n\n"
    "Competitors, as read from their websites:\n{{competitor_summary}}\n\n"
    "Changes detected recently:\n{{competitor_changes}}\n\n"
    "Rules:\n"
    "- Base every point on the information above. Do not add facts about competitors that are not given.\n"
    "- Say which competitor each threat relates to. Competitors marked not read yet can only be mentioned as unknown.\n"
    "- Give up to 6 threats, up to 6 market opportunities and up to 6 recommendations.\n"
    "- Each item needs a short title and a detail that cites the fact it relies on.\n"
    "- Return one JSON object: {\"threats\": [...], \"opportunities\": [...], \"recommendations\": [...]}."
)


def _items_schema(extra=None):
    properties = {
        "title": {"type": "string", "maxLength": 200},
        "detail": {"type": "string", "maxLength": 1000},
    }
    properties.update(extra or {})
    return {"type": "array", "maxItems": 6,
            "items": {"type": "object", "required": ["title"], "properties": properties}}


def discovery_schema():
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "required": ["competitors"],
        "properties": {
            "competitors": {
                "type": "array",
                "maxItems": 8,
                "items": {
                    "type": "object",
                    "required": ["name", "website"],
                    "properties": {
                        "name": {"type": "string", "maxLength": 120},
                        "website": {"type": "string", "maxLength": 300},
                        "location": {"type": "string", "maxLength": 120},
                        "why_relevant": {"type": "string", "maxLength": 250},
                    },
                },
            }
        },
    }


def analysis_schema():
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "properties": {
            "threats": _items_schema({"competitor": {"type": "string", "maxLength": 120}}),
            "opportunities": _items_schema(),
            "recommendations": _items_schema(),
        },
    }


COMPETITOR_RESPONSE_SCHEMAS = [
    ("COMPETITOR_DISCOVERY", "Competitor discovery: company names, websites and reasons.", discovery_schema),
    ("COMPETITOR_ANALYSIS", "Competitor review: threats, opportunities and recommendations.", analysis_schema),
]

COMPETITOR_PROMPTS = [
    {
        "identifier": "COMPETITOR_DISCOVERY_V1",
        "name": "Competitor discovery",
        "feature_category": "tasks",
        "feature": "COMPETITOR_DISCOVERY",
        "system_prompt": (
            "You are a market researcher. Name only real companies you are confident about, with their official "
            "websites. Return the response in the specified JSON format."
        ),
        "user_prompt_template": DISCOVERY_PROMPT,
    },
    {
        "identifier": "COMPETITOR_ANALYSIS_V1",
        "name": "Competitor review",
        "feature_category": "tasks",
        "feature": "COMPETITOR_ANALYSIS",
        "system_prompt": (
            "You are a competitive analyst. Stay strictly within the facts supplied and say when information is "
            "missing. Return the response in the specified JSON format."
        ),
        "user_prompt_template": ANALYSIS_PROMPT,
    },
]
