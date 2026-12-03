import json
from io import StringIO
from unittest.mock import patch

from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from apps.ai_engine import features as F
from apps.ai_engine.models import AIFeatureConfiguration, AIModel, AIProvider
from apps.ai_engine.services.validation import coerce_types
from apps.ai_engine.seed_data import phase_schema
from apps.ai_engine.tests import FakeResponse, openai_ok
from apps.business.finance import project
from apps.business.handoff import HANDOFF_SESSION_KEY
from apps.business.models import BudgetRange, BusinessSector, BusinessType, Country, Roadmap, RoadmapPhase
from apps.business.roadmap_logic import PHASE_TITLES
from apps.business.tasks import generate_roadmap

User = get_user_model()
PASSWORD = "Sturdy-Pass-2026"
POST_PATCH = "apps.ai_engine.providers.base.requests.post"
DELAY_PATCH = "apps.business.roadmap_views.generate_roadmap.delay"


def phase_json(number):
    lst = ["Point one", "Point two"]
    data = {
        "phase_title": PHASE_TITLES[number],
        "phase_overview": f"Overview of phase {number} for the business.",
        "objectives": lst,
        "sections": [{"heading": "Section A", "content": "Details for section A.", "basis": "estimate"}],
        "actionable_recommendations": lst,
        "required_resources": lst,
        "required_tools": lst,
        "estimated_costs": [{"item": "Laptop", "estimate": "INR 50,000", "basis": "estimate"}],
        "estimated_timeline": "4 weeks",
        "priority": "high",
        "prerequisites": lst,
        "expected_outcomes": lst,
        "action_checklist": lst,
        "risks": lst,
        "sources": [],
    }
    if number == 2:
        data["financial_scenarios"] = {"conservative": "Low", "expected": "Mid", "optimistic": "High",
                                       "assumptions": lst}
        data["financial_model"] = {"price_per_unit": 500, "variable_cost_per_unit": 200,
                                   "fixed_monthly_costs": 30000, "initial_investment": 150000,
                                   "units_per_month": {"conservative": 50, "expected": 120, "optimistic": 200}}
    if number == 3:
        data["requirements"] = [{"name": "Business registration", "classification": "conditional",
                                 "why_it_applies": "If you hire staff", "verification_note": "Check official site"}]
    if number == 4:
        data["build_or_operations_setup"] = {"track": "service_business", "requirements": lst}
    if number == 5:
        data["key_performance_indicators"] = [{"metric": "Monthly active tutors", "target_note": "Grow monthly"}]
    return json.dumps(data)


def fake_post_factory(fail_phases=()):
    def fake(url, **kwargs):
        content = kwargs["json"]["messages"][1]["content"]
        for number, title in PHASE_TITLES.items():
            if f"'{title}' phase" in content:
                if number in fail_phases:
                    return FakeResponse(500, {})
                return openai_ok(phase_json(number))
        return FakeResponse(500, {})
    return fake


@override_settings(AI_RETRY_BACKOFF_SECONDS=0, FIELD_ENCRYPTION_KEY=Fernet.generate_key().decode(),
                   SITE_BASE_URL="http://testserver")
class RoadmapTestCase(TestCase):
    def setUp(self):
        call_command("seed_ai_defaults", stdout=StringIO())
        call_command("seed_business_lookups", stdout=StringIO())
        provider = AIProvider(name="Test", provider_type="openai", base_url="https://api.example.test/v1")
        provider.set_api_key("sk-test-abcd")
        provider.save()
        model = AIModel.objects.create(provider=provider, display_name="M", api_model_id="m1")
        for feature in AIFeatureConfiguration.objects.filter(identifier__in=F.ROADMAP_PHASES):
            feature.primary_model = model
            feature.retry_limit = 0
            feature.is_enabled = True
            feature.save()
        self.sector = BusinessSector.objects.get(name="Education")
        self.country = Country.objects.get(name="India")
        self.budget = BudgetRange.objects.first()
        self.business_type = BusinessType.objects.get(name="Online")

    def form_data(self, **overrides):
        data = {
            "business_name": "Tutor Connect",
            "business_description": "An online marketplace matching students with local tutors in maths.",
            "industry": self.sector.pk,
            "country": self.country.pk,
            "budget": self.budget.pk,
            "target_audience": "Parents of students in grades 6 to 10",
            "business_type": self.business_type.pk,
            "launch_timeline": "6 months",
            "skills": "Teaching, web development",
        }
        data.update(overrides)
        return data

    def create_roadmap(self, client=None, fail_phases=(), data=None):
        client = client or self.client
        with patch(POST_PATCH, side_effect=fake_post_factory(fail_phases)) as post:
            with patch(DELAY_PATCH, side_effect=lambda *a, **k: generate_roadmap(*a, **k)):
                response = client.post(reverse("business:roadmap_form"), data or self.form_data())
        return response, post

    def make_user(self, email="user@example.com"):
        return User.objects.create_user(email=email, password=PASSWORD)


class FinanceTests(TestCase):
    def model(self, **overrides):
        data = {"price_per_unit": 500, "variable_cost_per_unit": 200, "fixed_monthly_costs": 30000,
                "initial_investment": 150000,
                "units_per_month": {"conservative": 50, "expected": 120, "optimistic": 200}}
        data.update(overrides)
        return data

    def test_break_even_and_scenarios(self):
        result = project(self.model())
        self.assertEqual(result["break_even_units_per_month"], 100)
        self.assertEqual(result["scenarios"]["expected"]["monthly_profit"], 6000.0)
        self.assertEqual(result["scenarios"]["conservative"]["monthly_profit"], -15000.0)
        self.assertIsNone(result["scenarios"]["conservative"]["payback_months"])
        self.assertEqual(result["scenarios"]["expected"]["payback_months"], 25.0)

    def test_price_must_cover_variable_cost(self):
        result = project(self.model(price_per_unit=100, variable_cost_per_unit=150))
        self.assertIn("error", result)

    def test_bad_numbers_are_reported(self):
        self.assertIn("error", project(self.model(price_per_unit="abc")))
        self.assertIn("error", project({"price_per_unit": 1}))
        self.assertIn("error", project(None))

    def test_numeric_text_is_accepted_by_schema(self):
        schema = phase_schema(["financial_model"], {"financial_model": {
            "type": "object", "properties": {"price_per_unit": {"type": "number"}}}})
        data = coerce_types({"financial_model": {"price_per_unit": "5,000"}}, schema)
        self.assertEqual(data["financial_model"]["price_per_unit"], 5000)


class GenerationTests(RoadmapTestCase):
    def test_full_roadmap_generates_all_phases_and_calculates_finance(self):
        response, post = self.create_roadmap()
        roadmap = Roadmap.objects.get()
        self.assertRedirects(response, reverse("business:roadmap_detail", args=[roadmap.pk]))
        self.assertEqual(roadmap.status, Roadmap.Status.COMPLETED)
        self.assertEqual(roadmap.phases.filter(status=RoadmapPhase.Status.SUCCEEDED).count(), 5)
        self.assertEqual(post.call_count, 5)
        phase2 = roadmap.phases.get(phase_number=2).content
        self.assertEqual(phase2["financial_calculations"]["break_even_units_per_month"], 100)

    def test_detail_page_shows_phases_and_calculations(self):
        response, _ = self.create_roadmap()
        page = self.client.get(response["Location"])
        self.assertContains(page, "Phase 5: Operations, Growth &amp; Scaling")
        self.assertContains(page, "break even at")
        self.assertContains(page, "Print or save as PDF")

    def test_later_phases_receive_earlier_context(self):
        _, post = self.create_roadmap()
        phase2_call = [c for c in post.call_args_list if "'Business Plan & Finances' phase" in
                       c.kwargs["json"]["messages"][1]["content"]][0]
        self.assertIn("Overview of phase 1", phase2_call.kwargs["json"]["messages"][1]["content"])

    def test_one_failed_phase_does_not_stop_others(self):
        self.create_roadmap(fail_phases=(3,))
        roadmap = Roadmap.objects.get()
        self.assertEqual(roadmap.status, Roadmap.Status.PARTIAL)
        self.assertEqual(roadmap.phases.get(phase_number=3).status, RoadmapPhase.Status.FAILED)
        self.assertEqual(roadmap.phases.get(phase_number=5).status, RoadmapPhase.Status.SUCCEEDED)

    def test_failed_phase_can_be_retried_alone(self):
        self.create_roadmap(fail_phases=(3,))
        roadmap = Roadmap.objects.get()
        phase1_job = roadmap.phases.get(phase_number=1).job_id
        with patch(POST_PATCH, side_effect=fake_post_factory()) as post:
            with patch(DELAY_PATCH, side_effect=lambda *a, **k: generate_roadmap(*a, **k)):
                self.client.post(reverse("business:roadmap_phase_generate", args=[roadmap.pk, 3]))
        roadmap.refresh_from_db()
        self.assertEqual(post.call_count, 1)
        self.assertEqual(roadmap.status, Roadmap.Status.COMPLETED)
        self.assertEqual(roadmap.phases.get(phase_number=1).job_id, phase1_job)

    def test_regenerating_a_phase_is_limited(self):
        self.create_roadmap()
        roadmap = Roadmap.objects.get()
        feature = AIFeatureConfiguration.objects.get(identifier=F.ROADMAP_PHASE_4)
        feature.guest_usage_limit = 0
        feature.save()
        with patch(POST_PATCH) as post:
            response = self.client.post(reverse("business:roadmap_phase_generate", args=[roadmap.pk, 4]), follow=True)
        post.assert_not_called()
        self.assertContains(response, "limit of 0")

    def test_status_endpoint_reports_phases(self):
        self.create_roadmap()
        roadmap = Roadmap.objects.get()
        data = self.client.get(reverse("business:roadmap_status", args=[roadmap.pk])).json()
        self.assertFalse(data["is_running"])
        self.assertEqual(data["stage"], "Completed")
        self.assertEqual(len(data["phases"]), 5)

    def test_disabled_phase_blocks_creation_with_clear_message(self):
        AIFeatureConfiguration.objects.filter(identifier=F.ROADMAP_PHASE_3).update(is_enabled=False)
        response, post = self.create_roadmap()
        self.assertContains(response, "not fully configured")
        self.assertFalse(Roadmap.objects.exists())
        post.assert_not_called()

    def test_guest_roadmap_limit(self):
        feature = AIFeatureConfiguration.objects.get(identifier=F.ROADMAP_PHASE_1)
        feature.guest_usage_limit = 1
        feature.save()
        self.create_roadmap()
        response, _ = self.create_roadmap(data=self.form_data(business_name="Second"))
        self.assertContains(response, "limit of 1")
        self.assertEqual(Roadmap.objects.count(), 1)

    def test_waiting_phases_of_unstarted_roadmap_can_be_started(self):
        with patch(POST_PATCH):
            with patch(DELAY_PATCH, side_effect=ConnectionError("no broker")):
                self.client.post(reverse("business:roadmap_form"), self.form_data())
        roadmap = Roadmap.objects.get()
        self.assertEqual(roadmap.phases.get(phase_number=1).status, RoadmapPhase.Status.PENDING)
        with patch(POST_PATCH, side_effect=fake_post_factory()):
            with patch(DELAY_PATCH, side_effect=lambda *a, **k: generate_roadmap(*a, **k)):
                self.client.post(reverse("business:roadmap_phase_generate", args=[roadmap.pk, 1]))
        self.assertEqual(roadmap.phases.get(phase_number=1).status, RoadmapPhase.Status.SUCCEEDED)

    def test_worker_unavailable_marks_roadmap_failed(self):
        with patch(POST_PATCH) as post:
            with patch(DELAY_PATCH, side_effect=ConnectionError("no broker")):
                response = self.client.post(reverse("business:roadmap_form"), self.form_data(), follow=True)
        post.assert_not_called()
        roadmap = Roadmap.objects.get()
        self.assertEqual(roadmap.status, Roadmap.Status.FAILED)
        self.assertContains(response, "background generator is not running")


class OwnershipAndClaimTests(RoadmapTestCase):
    def test_other_visitor_cannot_open_roadmap(self):
        response, _ = self.create_roadmap()
        roadmap = Roadmap.objects.get()
        other = Client()
        self.assertEqual(other.get(response["Location"]).status_code, 404)
        self.assertEqual(other.get(reverse("business:roadmap_status", args=[roadmap.pk])).status_code, 404)

    def test_login_claims_guest_roadmap(self):
        user = self.make_user()
        self.create_roadmap()
        roadmap = Roadmap.objects.get()
        with patch(POST_PATCH) as post:
            self.client.post(reverse("accounts:login"), {"username": user.email, "password": PASSWORD})
            post.assert_not_called()
        roadmap.refresh_from_db()
        self.assertEqual(roadmap.owner, user)
        self.assertIsNone(roadmap.expires_at)

    def test_saved_roadmaps_list_is_private(self):
        user = self.make_user()
        self.client.force_login(user)
        self.create_roadmap()
        self.assertContains(self.client.get(reverse("business:saved_roadmaps")), "Tutor Connect")
        self.client.force_login(self.make_user("other@example.com"))
        self.assertNotContains(self.client.get(reverse("business:saved_roadmaps")), "Tutor Connect")


class HandoffTests(RoadmapTestCase):
    def test_validation_handoff_prefills_form_and_feeds_summary_to_phase_one(self):
        session = self.client.session
        session[HANDOFF_SESSION_KEY] = {
            "source": "validation", "business_name": "Tutor Connect",
            "business_description": "An online marketplace matching students with local tutors.",
            "industry": "Education", "country": "India", "budget": self.budget.name,
            "business_type": "Online", "target_audience": "Parents", "launch_timeline": "6 months",
            "skills": "Teaching", "team_size": "", "additional_requirements": "", "state": "", "city": "",
            "validation_summary": {"recommendation": "Refine the idea", "reasoning": "Demand looks plausible.",
                                   "next_steps": ["Interview 10 parents"], "improvements": [],
                                   "assumptions": []},
        }
        session.save()
        page = self.client.get(reverse("business:roadmap_form"))
        self.assertContains(page, 'value="Tutor Connect"')
        self.assertContains(page, 'value="6 months"')

        _, post = self.create_roadmap()
        phase1_call = post.call_args_list[0].kwargs["json"]["messages"][1]["content"]
        self.assertIn("Recommendation: Refine the idea", phase1_call)
        self.assertEqual(Roadmap.objects.get().validation_summary["recommendation"], "Refine the idea")


class LenientPhaseShapeTests(TestCase):
    def test_phase_two_shape_from_logs_is_accepted_and_headed(self):
        from apps.ai_engine.services.validation import parse_and_validate
        from apps.ai_engine.seed_data import roadmap_schema
        from apps.business.roadmap_logic import normalize_content

        data = json.loads(phase_json(2))
        data["financial_scenarios"] = {"conservative": "Low", "expected": "Mid", "optimistic": "High"}
        data["sections"] = [{"section_title": "Pricing", "content": "Price per tutor-hour."}]
        result = parse_and_validate(json.dumps(data), roadmap_schema("ROADMAP_PHASE_2"))
        content = normalize_content(result)
        self.assertEqual(content["sections"][0]["heading"], "Pricing")

    def test_section_without_any_name_gets_a_number(self):
        from apps.business.roadmap_logic import normalize_content
        content = normalize_content({"sections": [{"content": "x"}]})
        self.assertEqual(content["sections"][0]["heading"], "Section 1")


class ReportedShapeTests(TestCase):
    def phase(self, number, **extra):
        import json as _json
        data = _json.loads(phase_json(number))
        data.update(extra)
        return _json.dumps(data)

    def test_phase_two_source_names_from_logs(self):
        from apps.ai_engine.services.validation import parse_and_validate
        from apps.ai_engine.seed_data import roadmap_schema
        from apps.business.roadmap_logic import normalize_content
        text = self.phase(2, sources=[{"source_name": "Ministry of MSME", "reliability": "high"}])
        content = normalize_content(parse_and_validate(text, roadmap_schema("ROADMAP_PHASE_2")))
        self.assertEqual(content["sources"], [{"title": "Ministry of MSME", "url": ""}])

    def test_phase_three_cost_and_requirement_shapes_from_logs(self):
        from apps.ai_engine.services.validation import parse_and_validate
        from apps.ai_engine.seed_data import roadmap_schema
        from apps.business.roadmap_logic import normalize_content
        text = self.phase(3, estimated_costs=[{"cost": "INR 500", "item": "GST registration", "type": "one-time"}],
                          requirements=[{"name": "Pvt Ltd registration", "type": "Conditional",
                                         "why_it_applies": "Hiring staff"}])
        content = normalize_content(parse_and_validate(text, roadmap_schema("ROADMAP_PHASE_3")))
        self.assertEqual(content["estimated_costs"][0], {"item": "GST registration", "estimate": "INR 500",
                                                         "basis": "estimate"})
        self.assertEqual(content["requirements"][0]["classification"], "conditional")

    def test_plain_sentences_where_objects_expected_are_accepted(self):
        from apps.ai_engine.services.validation import parse_and_validate
        from apps.ai_engine.seed_data import roadmap_schema
        text = self.phase(5, key_performance_indicators=["Monthly active tutors"])
        data = parse_and_validate(text, roadmap_schema("ROADMAP_PHASE_5"))
        self.assertEqual(data["key_performance_indicators"][0]["metric"], "Monthly active tutors")
