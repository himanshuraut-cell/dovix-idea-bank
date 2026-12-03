"""Seeds the admin-managed choice lists used by the discovery form. Idempotent: existing items are kept."""
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction

from apps.business.models import BudgetRange, BusinessSector, BusinessType, Country, ExperienceLevel

SECTORS = [
    "Information Technology", "AI & Automation", "Digital Marketing", "E-commerce", "Healthcare",
    "Education", "Agriculture", "Real Estate", "Food & Hospitality", "Manufacturing",
    "Financial Services", "Pet Care", "Retail", "Logistics", "Professional Services", "Other",
]
BUSINESS_TYPES = ["Online", "Offline", "Hybrid"]
COUNTRIES = ["India", "United States", "United Kingdom", "United Arab Emirates", "Canada", "Australia",
             "Singapore", "Other"]
EXPERIENCE = [
    "No prior business experience",
    "Some work or side-business experience",
    "Experienced professional in a related field",
    "Experienced entrepreneur",
]
# (label, min, max, currency). Max None means open-ended.
BUDGETS = [
    ("Under INR 50,000", Decimal("0"), Decimal("50000"), "INR"),
    ("INR 50,000 to INR 2,00,000", Decimal("50000"), Decimal("200000"), "INR"),
    ("INR 2,00,000 to INR 5,00,000", Decimal("200000"), Decimal("500000"), "INR"),
    ("INR 5,00,000 to INR 15,00,000", Decimal("500000"), Decimal("1500000"), "INR"),
    ("Above INR 15,00,000", Decimal("1500000"), None, "INR"),
]


class Command(BaseCommand):
    help = "Seed sectors, business types, countries, experience levels and budget ranges."

    @transaction.atomic
    def handle(self, *args, **options):
        created = 0
        for model, names in [(BusinessSector, SECTORS), (BusinessType, BUSINESS_TYPES),
                             (Country, COUNTRIES), (ExperienceLevel, EXPERIENCE)]:
            for order, name in enumerate(names, start=1):
                _, was_created = model.objects.get_or_create(name=name, defaults={"display_order": order * 10})
                created += int(was_created)
        for order, (label, low, high, currency) in enumerate(BUDGETS, start=1):
            _, was_created = BudgetRange.objects.get_or_create(
                name=label,
                defaults={"min_amount": low, "max_amount": high, "currency_code": currency,
                          "display_order": order * 10},
            )
            created += int(was_created)
        self.stdout.write(self.style.SUCCESS(f"Lookup items created: {created}."))
