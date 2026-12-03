"""Seeds Phase 2 defaults: feature flags, task priority weights and department templates.

Idempotent. Existing records are matched by their stable key and left unchanged, so edits made in
Django Admin are kept. No AI prompts are seeded here; each AI feature is seeded in the step that uses it.
"""
from django.core.management.base import BaseCommand
from django.db import transaction

from apps.business.models import BusinessSector, DepartmentTemplate, FinancialCategory, GapCategory, TaskPriorityWeight
from apps.core.models import FeatureFlag

FLAGS = [
    ("BUSINESS_EXECUTION", "Business execution", "Start and open business execution workspaces.", True),
    ("DEPARTMENT_PROGRESS", "Department progress", "Manage departments and see department progress.", True),
    ("TASK_MANAGEMENT", "Task management", "Create, edit and complete tasks.", True),
    ("TASK_DEPENDENCIES", "Task dependencies", "Link tasks so that later tasks wait for earlier ones.", True),
    ("BUSINESS_GAP_DETECTION", "Business gap detection", "AI audits that find missing requirements.", False),
    ("DAILY_ACTION_PLAN", "Daily action plan", "AI plans of what to do today.", True),
    ("AUTOMATIC_BUSINESS_AUDITS", "Automatic audits", "Scheduled business audits.", False),
    ("AUTOMATIC_DAILY_PLANS", "Automatic daily plans", "Scheduled daily action plans.", False),
    ("BASIC_FINANCIAL_TRACKING", "Basic financial tracking", "Record investment, expenses and revenue.", True),
]

FINANCIAL_CATEGORIES = [
    ("Owner capital", FinancialCategory.Kind.INVESTMENT),
    ("Loan or credit", FinancialCategory.Kind.INVESTMENT),
    ("Grant or subsidy", FinancialCategory.Kind.INVESTMENT),
    ("Equipment", FinancialCategory.Kind.EXPENSE),
    ("Software and tools", FinancialCategory.Kind.EXPENSE),
    ("Marketing and advertising", FinancialCategory.Kind.EXPENSE),
    ("Legal and registration", FinancialCategory.Kind.EXPENSE),
    ("Salaries and contractors", FinancialCategory.Kind.EXPENSE),
    ("Office and premises", FinancialCategory.Kind.EXPENSE),
    ("Other expense", FinancialCategory.Kind.EXPENSE),
    ("Sales", FinancialCategory.Kind.REVENUE),
    ("Other income", FinancialCategory.Kind.REVENUE),
]

GAP_CATEGORIES = [
    ("market_validation", "Market validation"),
    ("financial_planning", "Financial planning"),
    ("legal_compliance", "Legal and compliance"),
    ("product_development", "Product development"),
    ("marketing_sales", "Marketing and sales"),
    ("operations", "Operations"),
    ("growth", "Growth"),
    ("other", "Other"),
]

PRIORITY_WEIGHTS = [
    (TaskPriorityWeight.Priority.LOW, 1),
    (TaskPriorityWeight.Priority.MEDIUM, 2),
    (TaskPriorityWeight.Priority.HIGH, 3),
    (TaskPriorityWeight.Priority.CRITICAL, 4),
]

# (name, category, icon, description, objectives, sector names; empty means every sector)
DEPARTMENTS = [
    ("Market Research", "Strategy", "fa-solid fa-magnifying-glass-chart",
     "Understand customers, demand and competitors.",
     "Interview target customers\nSize the market\nReview competitors", []),
    ("Business Strategy", "Strategy", "fa-solid fa-chess",
     "Set goals, pricing direction and the overall plan.",
     "Confirm the business model\nSet launch and growth targets", []),
    ("Product Development", "Product", "fa-solid fa-cubes",
     "Define, build and refine what the customer buys.",
     "Define the minimum product\nTest it with real users", []),
    ("Technology", "Product", "fa-solid fa-microchip",
     "Systems, integrations, hosting and security.",
     "Choose the technology stack\nSecure customer data", []),
    ("Finance", "Operations", "fa-solid fa-coins",
     "Budget, pricing, invoicing and cash flow.",
     "Keep a budget\nTrack expenses and revenue", []),
    ("Legal & Compliance", "Operations", "fa-solid fa-scale-balanced",
     "Registrations, licences, policies and contracts.",
     "Complete required registrations\nPublish privacy and terms", []),
    ("Branding", "Marketing", "fa-solid fa-palette",
     "Name, identity, look and tone of the business.",
     "Finalise name and logo\nWrite brand guidelines", []),
    ("Marketing", "Marketing", "fa-solid fa-bullhorn",
     "Find and reach the customers you need.",
     "Set up acquisition channels\nMeasure cost per customer", []),
    ("Sales", "Marketing", "fa-solid fa-handshake",
     "Turn interest into paying customers.",
     "Define the sales process\nTrack conversions", []),
    ("Operations", "Operations", "fa-solid fa-gears",
     "Day-to-day running of the business.",
     "Document core processes\nSet up suppliers and tools", []),
    ("Human Resources", "Operations", "fa-solid fa-users",
     "Hiring, roles and working arrangements.",
     "Plan roles and hiring\nSet up working policies", []),
    ("Customer Support", "Operations", "fa-solid fa-headset",
     "Helping customers before and after purchase.",
     "Set response targets\nWrite support guidelines", []),
]


class Command(BaseCommand):
    help = "Seed feature flags, task priority weights and department templates. Idempotent."

    @transaction.atomic
    def handle(self, *args, **options):
        created = {"flags": 0, "weights": 0, "departments": 0}

        for key, name, description, enabled in FLAGS:
            _, was_created = FeatureFlag.objects.get_or_create(
                key=key, defaults={"name": name, "description": description, "is_enabled": enabled})
            created["flags"] += int(was_created)

        for order, (name, kind) in enumerate(FINANCIAL_CATEGORIES, start=1):
            _, was_created = FinancialCategory.objects.get_or_create(
                name=name, defaults={"kind": kind, "display_order": order * 10})
            created.setdefault("categories", 0)
            created["categories"] += int(was_created)

        for order, (key, name) in enumerate(GAP_CATEGORIES, start=1):
            _, was_created = GapCategory.objects.get_or_create(key=key, defaults={"name": name, "display_order": order * 10})
            created["gap_categories"] = created.get("gap_categories", 0) + int(was_created)

        for priority, weight in PRIORITY_WEIGHTS:
            _, was_created = TaskPriorityWeight.objects.get_or_create(priority=priority, defaults={"weight": weight})
            created["weights"] += int(was_created)

        for order, (name, category, icon, description, objectives, sector_names) in enumerate(DEPARTMENTS, start=1):
            template, was_created = DepartmentTemplate.objects.get_or_create(
                name=name,
                defaults={
                    "category": category,
                    "icon_class": icon,
                    "description": description,
                    "default_objectives": objectives,
                    "display_order": order * 10,
                },
            )
            created["departments"] += int(was_created)
            if was_created and sector_names:
                template.sectors.set(BusinessSector.objects.filter(name__in=sector_names))

        self.stdout.write(self.style.SUCCESS(
            f"Created: {created['flags']} feature flags, {created['weights']} priority weights, "
            f"{created['departments']} department templates, {created.get('categories', 0)} financial categories, {created.get('gap_categories', 0)} gap categories."
        ))
