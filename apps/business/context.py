"""Context for the sidebar on signed-in pages.

The sidebar lists every business tool for one business: the one open now, or the newest one. A business selector
lets the user switch. Each tool appears only when its feature flag is on.
"""
from django.urls import reverse

from apps.core.flags import is_enabled

# url name, label, icon, feature flag, url names that count as "this tool is open"
BUSINESS_TOOLS = [
    ("execution_workspace", "Workspace", "fa-solid fa-gauge-high", "BUSINESS_EXECUTION", ("execution_workspace",)),
    ("tasks", "Tasks", "fa-solid fa-list-check", "TASK_MANAGEMENT", ("tasks", "task_detail")),
    ("task_drafts", "AI task drafts", "fa-solid fa-wand-magic-sparkles", "TASK_MANAGEMENT", ("task_drafts",)),
    ("daily_plan", "Today's plan", "fa-solid fa-calendar-day", "DAILY_ACTION_PLAN", ("daily_plan",)),
    ("audit", "Risk check", "fa-solid fa-magnifying-glass-chart", "BUSINESS_GAP_DETECTION",
     ("audit", "gap_detail")),
    ("finance", "Finances", "fa-solid fa-chart-column", "BASIC_FINANCIAL_TRACKING", ("finance",)),
    ("simulator", "Profit forecast", "fa-solid fa-chart-line", "FINANCIAL_SIMULATOR",
     ("simulator", "scenario_detail", "scenario_compare")),
    ("competitors", "Competitors", "fa-solid fa-trophy", "COMPETITOR_MONITORING",
     ("competitors", "competitor_detail")),
    ("ai_departments", "AI departments", "fa-solid fa-users-gear", "VIRTUAL_DEPARTMENTS",
     ("ai_departments", "ai_department_chat")),
    ("department_reports", "Department reports", "fa-solid fa-file-lines", "VIRTUAL_DEPARTMENTS",
     ("department_reports",)),
    ("activity", "Activity", "fa-solid fa-clock-rotate-left", "BUSINESS_EXECUTION", ("activity",)),
]


# Which sidebar group each business tool sits in.
GROUP_BY_TOOL = {
    "execution_workspace": "Execution",
    "tasks": "Execution",
    "task_drafts": "Execution",
    "daily_plan": "Execution",
    "audit": "Execution",
    "finance": "Intelligence",
    "simulator": "Intelligence",
    "competitors": "Intelligence",
    "ai_departments": "Intelligence",
    "department_reports": "Intelligence",
    "activity": "Account",
}


def _current_business_pk(request):
    match = getattr(request, "resolver_match", None)
    if match is None or match.namespace != "business":
        return None
    value = match.kwargs.get("pk")
    return int(value) if value is not None and str(value).isdigit() else None


def sidebar(request):
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {}
    from .models import BusinessExecution

    # Newest first: by when its roadmap was created, not the execution that was started last.
    businesses = list(BusinessExecution.objects.filter(owner=user).select_related("roadmap")
                      .order_by("-roadmap__created_at", "-pk"))
    current = None
    pk = _current_business_pk(request)
    if pk is not None:
        current = next((b for b in businesses if b.pk == pk), None)
    if current is None and businesses:
        current = businesses[0]

    tools = []
    open_name = request.resolver_match.url_name if getattr(request, "resolver_match", None) else ""
    if current is not None:
        for url_name, label, icon, flag, open_names in BUSINESS_TOOLS:
            if not is_enabled(flag):
                continue
            tools.append({
                "label": label,
                "group": GROUP_BY_TOOL.get(url_name, "Execution"),
                "icon": icon,
                "url": reverse(f"business:{url_name}", args=[current.pk]),
                "active": open_name in open_names,
            })
    return {
        "sidebar_execution": current,
        "business_switcher": businesses,
        "business_tools": tools,
    }
