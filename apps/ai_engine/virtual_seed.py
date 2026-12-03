"""Seed content for the six AI virtual departments (Phase 3, Step 3).

Each department is the same two AI features with a different role: a chat reply, and a report on one task.
Business information reaches the model only through the sections the department is allowed to read.
"""

# Starting definitions. Django Admin can change every field after seeding.
VIRTUAL_DEPARTMENTS = [
    {
        "key": "ceo", "name": "AI CEO", "icon_class": "fa-solid fa-chess-king", "display_order": 10,
        "responsibilities": "Business strategy, decision-making and growth planning. Sets priorities across departments.",
        "context_sections": ["roadmap", "tasks", "department_progress", "financials", "competitors"],
        "suggested_questions": ["What should we focus on this month?", "Which risk could stop us most?",
                                "Are we on track for the launch date?"],
    },
    {
        "key": "cto", "name": "AI CTO", "icon_class": "fa-solid fa-microchip", "display_order": 20,
        "responsibilities": "Technology stack, architecture, development and infrastructure. Chooses tools that fit the budget.",
        "context_sections": ["roadmap", "tasks", "department_progress"],
        "suggested_questions": ["Which technology stack fits a small team?", "What should the MVP not include?",
                                "How do we host this affordably?"],
    },
    {
        "key": "cfo", "name": "AI CFO", "icon_class": "fa-solid fa-coins", "display_order": 30,
        "responsibilities": "Financial planning, budgeting, profitability and cost optimisation.",
        "context_sections": ["financials", "roadmap", "tasks"],
        "suggested_questions": ["Where can we cut costs first?", "How much cash do we need before revenue?",
                                "Is our pricing covering costs?"],
    },
    {
        "key": "cmo", "name": "AI CMO", "icon_class": "fa-solid fa-bullhorn", "display_order": 40,
        "responsibilities": "Marketing, branding, SEO and customer acquisition.",
        "context_sections": ["roadmap", "tasks", "competitors"],
        "suggested_questions": ["How do we get our first 50 customers?", "What should our brand message say?",
                                "Which SEO topics should we target?"],
    },
    {
        "key": "legal", "name": "AI Legal", "icon_class": "fa-solid fa-scale-balanced", "display_order": 50,
        "responsibilities": ("Business registration, taxation, licences and compliance guidance. This is general "
                             "information, not legal or tax advice; a qualified professional should confirm it."),
        "context_sections": ["roadmap", "tasks"],
        "suggested_questions": ["Which registration do we need first?", "What licences apply to this business?",
                                "What should our terms and privacy page cover?"],
    },
    {
        "key": "sales", "name": "AI Sales", "icon_class": "fa-solid fa-handshake-angle", "display_order": 60,
        "responsibilities": "Sales strategy, lead generation and customer conversion.",
        "context_sections": ["roadmap", "tasks", "financials", "competitors"],
        "suggested_questions": ["How should we price our first offer?", "Where will our first leads come from?",
                                "How do we turn a lead into a paying customer?"],
    },
]

CHAT_PROMPT = (
    "You are the {{department_name}} of {{business_name}}.\n\n"
    "Your responsibilities: {{department_responsibilities}}\n\n"
    "Business information you may use:\n{{business_context}}\n\n"
    "Conversation so far:\n{{conversation_history}}\n\n"
    "Rules:\n"
    "- Answer the latest user message for this business. Use only the information above, and say when it is missing.\n"
    "- Do not invent figures, competitors, legal requirements or deadlines.\n"
    "- Where advice depends on law or tax, say it is general information and that a qualified professional should confirm it.\n"
    "- If concrete work is needed, add up to 5 recommended tasks. Each has a short title, a description of the work "
    "and a priority: low, medium, high or critical. Recommend nothing if nothing is needed.\n"
    "- Return one JSON object: {\"reply\": \"...\", \"recommended_tasks\": [ ... ]}."
)

TASK_PROMPT = (
    "You are the {{department_name}} of {{business_name}}.\n\n"
    "Your responsibilities: {{department_responsibilities}}\n\n"
    "Business information you may use:\n{{business_context}}\n\n"
    "Task: {{task_title}}\n"
    "Task details: {{task_details}}\n\n"
    "Do the work this task needs as drafts the owner can use: write the deliverables, check each completion "
    "criterion honestly, and say what the owner still has to do or provide.\n\n"
    "Rules:\n"
    "- These are drafts. Do not claim that anything has been done in the real world, sent, filed or registered.\n"
    "- Do not invent figures, facts, names or legal requirements. Put missing information under open questions.\n"
    "- For each completion criterion, give status met, not_met or unknown, and the evidence from the information above.\n"
    "- If the work needs legal or tax confirmation, say so.\n"
    "- Return one JSON object with the keys summary, deliverables (title and content), criteria_check (criterion, "
    "status, evidence), open_questions, next_actions and confidence (low, medium or high)."
)


def chat_schema():
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "required": ["reply"],
        "properties": {
            "reply": {"type": "string", "maxLength": 4000},
            "recommended_tasks": {
                "type": "array", "maxItems": 5,
                "items": {"type": "object", "required": ["title"], "properties": {
                    "title": {"type": "string", "maxLength": 200},
                    "description": {"type": "string", "maxLength": 1000},
                    "priority": {"type": "string", "maxLength": 12},
                }},
            },
        },
    }


def task_schema():
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "required": ["summary"],
        "properties": {
            "summary": {"type": "string", "maxLength": 1500},
            "deliverables": {
                "type": "array", "maxItems": 6,
                "items": {"type": "object", "required": ["title"], "properties": {
                    "title": {"type": "string", "maxLength": 200},
                    "content": {"type": "string", "maxLength": 3000},
                }},
            },
            "criteria_check": {
                "type": "array", "maxItems": 12,
                "items": {"type": "object", "required": ["criterion"], "properties": {
                    "criterion": {"type": "string", "maxLength": 300},
                    "status": {"type": "string", "maxLength": 12},
                    "evidence": {"type": "string", "maxLength": 600},
                }},
            },
            "open_questions": {"type": "array", "maxItems": 8, "items": {"type": "string", "maxLength": 300}},
            "next_actions": {"type": "array", "maxItems": 8, "items": {"type": "string", "maxLength": 300}},
            "confidence": {"type": "string", "maxLength": 10},
        },
    }


VIRTUAL_RESPONSE_SCHEMAS = [
    ("VIRTUAL_DEPARTMENT_CHAT", "Department chat reply with optional recommended tasks.", chat_schema),
    ("VIRTUAL_DEPARTMENT_TASK", "Department report on one task: drafts, criteria check and next steps.", task_schema),
]

VIRTUAL_PROMPTS = [
    {
        "identifier": "VIRTUAL_DEPARTMENT_CHAT_V1",
        "name": "Virtual department chat",
        "feature_category": "tasks",
        "feature": "VIRTUAL_DEPARTMENT_CHAT",
        "system_prompt": (
            "You are an experienced executive advisor who works inside one department of a small business. "
            "Be specific, honest and brief. Return the response in the specified JSON format."
        ),
        "user_prompt_template": CHAT_PROMPT,
    },
    {
        "identifier": "VIRTUAL_DEPARTMENT_TASK_V1",
        "name": "Virtual department task report",
        "feature_category": "tasks",
        "feature": "VIRTUAL_DEPARTMENT_TASK",
        "system_prompt": (
            "You are an experienced professional who does the work of one department of a small business. "
            "You produce drafts, never claim real-world actions, and check completion criteria honestly. "
            "Return the response in the specified JSON format."
        ),
        "user_prompt_template": TASK_PROMPT,
    },
]
