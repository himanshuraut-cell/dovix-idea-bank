"""Seeds Phase 3 defaults: the financial simulator flag and its three scenario presets.

Idempotent. Existing records are matched by key and left unchanged, so edits made in Django Admin are kept.
AI prompts for each feature are seeded by seed_ai_defaults.
"""
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction

from apps.ai_engine.virtual_seed import VIRTUAL_DEPARTMENTS
from apps.business.models import MonitoringSettings, ScenarioKind, ScenarioPreset, VirtualDepartment
from apps.core.models import FeatureFlag

FLAGS = [
    ("FINANCIAL_SIMULATOR", "Financial simulator", "Model investment, pricing, costs and growth scenarios.", True),
    ("COMPETITOR_MONITORING", "Competitor monitoring",
     "Read public competitor websites and report changes. Off until you choose to turn it on.", False),
    ("VIRTUAL_DEPARTMENTS", "AI virtual departments", "Six AI assistants that chat, recommend tasks and write task reports.", True),
]

# kind, label, customers, growth, price, cost, display order
PRESETS = [
    (ScenarioKind.CONSERVATIVE, "Conservative", "0.70", "0.50", "0.95", "1.10", 10),
    (ScenarioKind.EXPECTED, "Expected", "1", "1", "1", "1", 20),
    (ScenarioKind.OPTIMISTIC, "Optimistic", "1.30", "1.50", "1.05", "0.95", 30),
]


class Command(BaseCommand):
    help = "Seed Phase 3 feature flags and financial scenario presets."

    @transaction.atomic
    def handle(self, *args, **options):
        flags = 0
        for key, name, description, enabled in FLAGS:
            _, created = FeatureFlag.objects.get_or_create(
                key=key, defaults={"name": name, "description": description, "is_enabled": enabled})
            flags += int(created)

        presets = 0
        for kind, label, customers, growth, price, cost, order in PRESETS:
            _, created = ScenarioPreset.objects.get_or_create(
                kind=kind,
                defaults={
                    "label": label,
                    "customers_multiplier": Decimal(customers),
                    "growth_multiplier": Decimal(growth),
                    "price_multiplier": Decimal(price),
                    "cost_multiplier": Decimal(cost),
                    "display_order": order,
                },
            )
            presets += int(created)

        departments = 0
        for data in VIRTUAL_DEPARTMENTS:
            _, created = VirtualDepartment.objects.get_or_create(
                key=data["key"],
                defaults={
                    "name": data["name"], "icon_class": data["icon_class"],
                    "responsibilities": data["responsibilities"],
                    "context_sections": data["context_sections"],
                    "suggested_questions": data["suggested_questions"],
                    "display_order": data["display_order"],
                },
            )
            departments += int(created)
        MonitoringSettings.load()
        self.stdout.write(self.style.SUCCESS(f"Created: {flags} feature flags, {presets} scenario presets."))
