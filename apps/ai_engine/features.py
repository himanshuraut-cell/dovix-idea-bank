"""Identifiers of every AI feature and roadmap phase. Seeded by seed_ai_defaults."""

IDEA_DISCOVERY = "IDEA_DISCOVERY"
IDEA_VALIDATION = "IDEA_VALIDATION"
ROADMAP_PHASE_1 = "ROADMAP_PHASE_1"
ROADMAP_PHASE_2 = "ROADMAP_PHASE_2"
ROADMAP_PHASE_3 = "ROADMAP_PHASE_3"
ROADMAP_PHASE_4 = "ROADMAP_PHASE_4"
ROADMAP_PHASE_5 = "ROADMAP_PHASE_5"

ROADMAP_PHASES = [ROADMAP_PHASE_1, ROADMAP_PHASE_2, ROADMAP_PHASE_3, ROADMAP_PHASE_4, ROADMAP_PHASE_5]

BUSINESS_GAP_DETECTION = "BUSINESS_GAP_DETECTION"
DAILY_ACTION_PLAN = "DAILY_ACTION_PLAN"
DEPARTMENT_SUGGESTION = "DEPARTMENT_SUGGESTION"
FINANCIAL_RECOMMENDATION = "FINANCIAL_RECOMMENDATION"
COMPETITOR_DISCOVERY = "COMPETITOR_DISCOVERY"
COMPETITOR_ANALYSIS = "COMPETITOR_ANALYSIS"
VIRTUAL_DEPARTMENT_CHAT = "VIRTUAL_DEPARTMENT_CHAT"
VIRTUAL_DEPARTMENT_TASK = "VIRTUAL_DEPARTMENT_TASK"

TASK_GENERATION_PHASES = [
    "TASK_GENERATION_PHASE_1",
    "TASK_GENERATION_PHASE_2",
    "TASK_GENERATION_PHASE_3",
    "TASK_GENERATION_PHASE_4",
    "TASK_GENERATION_PHASE_5",
]

FEATURE_CHOICES = [
    (IDEA_DISCOVERY, "Idea Discovery"),
    (IDEA_VALIDATION, "Idea Validation"),
    (ROADMAP_PHASE_1, "Roadmap Phase 1: Idea & Market Validation"),
    (ROADMAP_PHASE_2, "Roadmap Phase 2: Business Plan & Finances"),
    (ROADMAP_PHASE_3, "Roadmap Phase 3: Legal, Tax & Banking Setup"),
    (ROADMAP_PHASE_4, "Roadmap Phase 4: Build & Launch"),
    (ROADMAP_PHASE_5, "Roadmap Phase 5: Operations, Growth & Scaling"),
    ("TASK_GENERATION_PHASE_1", "Task generation: Phase 1 (Idea & Market Validation)"),
    ("TASK_GENERATION_PHASE_2", "Task generation: Phase 2 (Business Plan & Finances)"),
    ("TASK_GENERATION_PHASE_3", "Task generation: Phase 3 (Legal, Tax & Banking)"),
    ("TASK_GENERATION_PHASE_4", "Task generation: Phase 4 (Build & Launch)"),
    ("TASK_GENERATION_PHASE_5", "Task generation: Phase 5 (Operations, Growth & Scaling)"),
    ("BUSINESS_GAP_DETECTION", "Business gap detection (audit)"),
    ("DAILY_ACTION_PLAN", "Daily action plan"),
    ("DEPARTMENT_SUGGESTION", "Department suggestions (AI)"),
    ("FINANCIAL_RECOMMENDATION", "Financial simulator recommendations (AI)"),
    ("COMPETITOR_DISCOVERY", "Competitor discovery (AI)"),
    ("COMPETITOR_ANALYSIS", "Competitor review (AI)"),
    ("VIRTUAL_DEPARTMENT_CHAT", "AI department chat"),
    ("VIRTUAL_DEPARTMENT_TASK", "AI department task report"),
]
