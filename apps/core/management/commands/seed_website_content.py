"""Seeds default website content. Safe to run repeatedly (idempotent).

Existing records are matched by their stable key (section_key, slug, label)
and are NOT overwritten, so content edited in Django Admin is preserved.
Use --force-update to reset matched records to the defaults.
"""
from django.core.management.base import BaseCommand
from django.db import transaction

from apps.core.models import FAQ, NavigationItem, StaticPage, WebsiteSection, WebsiteSettings

NAVIGATION = [
    ("Home", "/", "header", 10),
    ("Discover Ideas", "/discover-business-ideas/", "header", 20),
    ("Validate Idea", "/validate-business-idea/", "header", 30),
    ("Business Roadmap", "/generate-business-roadmap/", "header", 40),
    ("About Us", "/about/", "header", 50),
    ("Contact", "/contact/", "footer", 10),
    ("About Us", "/about/", "footer", 20),
    ("Privacy Policy", "/privacy-policy/", "footer", 30),
    ("Terms and Conditions", "/terms/", "footer", 40),
    ("AI Disclaimer", "/ai-disclaimer/", "footer", 50),
]

SECTIONS = [
    {
        "section_key": "hero",
        "title": "Turn Your Business Idea Into Reality.",
        "subtitle": "Discover business opportunities, validate your ideas and create a complete roadmap "
                    "to start and grow your business with AI.",
        "icon_class": "",
        "display_order": 10,
    },
    {
        "section_key": "option_discover",
        "title": "Discover Business Ideas",
        "subtitle": "For people who want to start a business but do not have a specific idea yet.",
        "icon_class": "fa-solid fa-lightbulb",
        "button_label": "Discover Ideas",
        "button_url": "/discover-business-ideas/",
        "display_order": 20,
    },
    {
        "section_key": "option_validate",
        "title": "Validate My Business Idea",
        "subtitle": "For people who already have an idea and want to understand its feasibility.",
        "icon_class": "fa-solid fa-clipboard-check",
        "button_label": "Validate Idea",
        "button_url": "/validate-business-idea/",
        "display_order": 30,
    },
    {
        "section_key": "option_roadmap",
        "title": "Generate Business Roadmap",
        "subtitle": "For people who have chosen an idea and need a complete execution plan.",
        "icon_class": "fa-solid fa-route",
        "button_label": "Generate Roadmap",
        "button_url": "/generate-business-roadmap/",
        "display_order": 40,
    },
    {
        "section_key": "sectors",
        "title": "Explore business sectors",
        "subtitle": "Start from the sector you know best.",
        "body": "Information Technology\nAI & Automation\nDigital Marketing\nE-commerce\nHealthcare\n"
                "Education\nAgriculture\nReal Estate\nFood & Hospitality\nManufacturing\nFinancial Services\n"
                "Pet Care\nRetail\nLogistics\nProfessional Services\nOther",
        "display_order": 50,
    },
    {
        "section_key": "how_it_works",
        "title": "How Dovix Idea Bank works",
        "subtitle": "Three steps from an early thought to a plan you can act on.",
        "body": "Describe your interests, budget and skills.\n"
                "Compare AI-generated ideas or test an idea you already have.\n"
                "Turn your chosen idea into a five-phase roadmap with checklists you can export.",
        "display_order": 60,
    },
    {
        "section_key": "roadmap_overview",
        "title": "Five-phase business roadmap",
        "subtitle": "Every roadmap covers the same five stages, tailored to your business.",
        "body": "Idea & Market Validation\nBusiness Plan & Finances\nLegal, Tax & Banking Setup\n"
                "Build & Launch\nOperations, Growth & Scaling",
        "display_order": 70,
    },
    {
        "section_key": "benefits",
        "title": "Why plan with Dovix Idea Bank",
        "subtitle": "",
        "body": "Business-specific guidance instead of generic advice\n"
                "Clear separation of facts, assumptions and AI estimates\n"
                "Country and industry aware legal checklists with official sources to verify\n"
                "Save, revisit and regenerate your plans",
        "display_order": 80,
    },
    {
        "section_key": "example_ideas",
        "title": "Example business ideas",
        "subtitle": "Illustrations of the kind of ideas you can explore.",
        "body": "Local tuition marketplace for school subjects\n"
                "Subscription meal planning for working families\n"
                "Bookkeeping support for small home-based shops\n"
                "Online training for field technicians",
        "display_order": 90,
    },
    {
        "section_key": "cta",
        "title": "Ready to take the first step?",
        "subtitle": "Start with an idea, a validation check or a full roadmap. No registration is needed to try it.",
        "button_label": "Discover Ideas",
        "button_url": "/discover-business-ideas/",
        "display_order": 100,
    },
]

FAQS = [
    ("Do I need an account to use Dovix Idea Bank?",
     "No. You can discover ideas, validate an idea and generate a roadmap as a guest. Create an account "
     "to save your results and come back to them later."),
    ("How accurate is the AI output?",
     "AI output is a planning aid, not a verified forecast. Market figures, costs and legal requirements "
     "are marked as assumptions or estimates and should be checked against current, official sources."),
    ("Is my business information private?",
     "Saved ideas, reports and roadmaps are visible only to your account. They are not indexed by search engines."),
    ("Does this replace professional advice?",
     "No. Legal, tax and financial decisions should be reviewed with a qualified professional."),
]

STATIC_PAGES = [
    {
        "slug": "about",
        "title": "About Us",
        "meta_description": "Learn about Dovix Idea Bank and how it helps entrepreneurs plan their businesses.",
        "body": "Dovix Idea Bank helps aspiring entrepreneurs find business ideas, test them and turn the best "
                "ones into a practical plan.\n\nOur AI tools give structured, business-specific guidance. We "
                "label assumptions and estimates clearly so you can decide what to verify before you invest.",
    },
    {
        "slug": "privacy-policy",
        "title": "Privacy Policy",
        "meta_description": "How Dovix Idea Bank collects, uses and protects personal information.",
        "body": "DRAFT - to be reviewed by qualified counsel before publication.\n\n"
                "We collect the account details you provide, such as name and email address, and the business "
                "information you enter to generate results.\n\n"
                "We use this information to provide the service, keep your saved results available and "
                "communicate with you about your account.\n\n"
                "Your saved ideas, reports and roadmaps are private to your account. Guest results are stored "
                "for a limited time in your browser session.\n\n"
                "To request access, correction or deletion of your data, contact us using the details on the "
                "Contact page.",
    },
    {
        "slug": "terms-and-conditions",
        "title": "Terms and Conditions",
        "meta_description": "Terms that govern use of Dovix Idea Bank.",
        "body": "DRAFT - to be reviewed by qualified counsel before publication.\n\n"
                "Dovix Idea Bank provides AI-generated business planning content for information purposes only. "
                "It is not legal, tax, financial or investment advice.\n\n"
                "You are responsible for verifying any legal, tax, licensing or financial information before "
                "acting on it.\n\n"
                "Usage limits may apply to guest and registered users to manage service costs.",
    },
    {
        "slug": "ai-disclaimer",
        "title": "AI Disclaimer",
        "meta_description": "How AI-generated content on Dovix Idea Bank should be read and used.",
        "body": "Content on this site is generated by artificial intelligence models and may contain errors, "
                "outdated information or invented details.\n\n"
                "Scores and ratings are AI estimates with stated assumptions. They are not scientifically "
                "verified success probabilities.\n\n"
                "Government requirements, registration costs and official links must be confirmed with the "
                "relevant authority or a qualified professional before you rely on them.",
    },
]


class Command(BaseCommand):
    help = "Seed default website navigation, homepage sections, FAQs, static pages and settings."

    def add_arguments(self, parser):
        parser.add_argument(
            "--force-update",
            action="store_true",
            help="Overwrite existing records with the seed defaults (discards admin edits).",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        force = options["force_update"]

        WebsiteSettings.load()
        self.stdout.write("Website settings: ok")

        created = updated = skipped = 0

        for label, url, location, order in NAVIGATION:
            obj, was_created = NavigationItem.objects.get_or_create(
                label=label, location=location, url=url,
                defaults={"display_order": order, "is_active": True},
            )
            created, updated, skipped = self._tally(obj, was_created, force, {"display_order": order},
                                                    created, updated, skipped)

        for data in SECTIONS:
            key = data["section_key"]
            values = {k: v for k, v in data.items() if k != "section_key"}
            obj, was_created = WebsiteSection.objects.get_or_create(section_key=key, defaults=values)
            created, updated, skipped = self._tally(obj, was_created, force, values, created, updated, skipped)

        for question, answer in FAQS:
            obj, was_created = FAQ.objects.get_or_create(
                question=question,
                defaults={"answer": answer, "display_order": FAQS.index((question, answer)) * 10 + 10},
            )
            created, updated, skipped = self._tally(obj, was_created, force, {"answer": answer},
                                                    created, updated, skipped)

        for data in STATIC_PAGES:
            values = {k: v for k, v in data.items() if k != "slug"}
            obj, was_created = StaticPage.objects.get_or_create(slug=data["slug"], defaults=values)
            created, updated, skipped = self._tally(obj, was_created, force, values, created, updated, skipped)

        self.stdout.write(self.style.SUCCESS(
            f"Seeding complete: {created} created, {updated} updated, {skipped} kept as edited in admin."
        ))

    def _tally(self, obj, was_created, force, values, created, updated, skipped):
        if was_created:
            return created + 1, updated, skipped
        if force:
            for field, value in values.items():
                setattr(obj, field, value)
            obj.save()
            return created, updated + 1, skipped
        return created, updated, skipped + 1
