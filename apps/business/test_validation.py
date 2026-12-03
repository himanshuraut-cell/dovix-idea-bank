import json
from io import StringIO
from unittest.mock import patch

from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from apps.ai_engine import features as F
from apps.ai_engine.models import AIFeatureConfiguration, AIGenerationJob, AIModel, AIProvider
from apps.ai_engine.tests import FakeResponse, openai_ok
from apps.business.handoff import HANDOFF_SESSION_KEY
from apps.business.models import BudgetRange, BusinessSector, BusinessType, BusinessValidation, Country
from apps.business.report import build_sections, final_assessment
from apps.business.signals import GUEST_SUBJECT_SESSION_KEY
from apps.business.validation_forms import ValidationForm, initial_from_names

User = get_user_model()
PASSWORD = "Sturdy-Pass-2026"
POST_PATCH = "apps.ai_engine.providers.base.requests.post"


def valid_validation_json(recommendation="refine"):
    lst = ["Point one", "Point two"]
    report = {
        "business_overview": {"business_concept": "Tutor matching", "problem_statement": "Hard to find tutors",
                              "proposed_solution": "Verified tutor marketplace", "business_objectives": lst},
        "market_analysis": {"market_demand": "Steady demand", "market_opportunity": "Growing",
                            "industry_trends": lst, "market_size_estimate": "Estimate: not verified",
                            "potential_customer_segments": lst},
        "target_audience": {"ideal_customer_profile": "Parents", "customer_pain_points": lst,
                            "customer_requirements": lst, "purchasing_behaviour": "Monthly plans",
                            "willingness_to_pay": "Assumption: moderate"},
        "competitor_analysis": {"existing_competitors": lst, "direct_and_indirect_competition": "Many tutors",
                                "competitor_strengths_weaknesses": lst, "market_gaps": lst,
                                "differentiation_opportunities": lst},
        "business_feasibility": {"technical_feasibility": "High", "financial_feasibility": "Moderate",
                                 "operational_feasibility": "Moderate", "resource_requirements": lst,
                                 "estimated_investment": "Estimate", "implementation_complexity": "Medium"},
        "swot_analysis": {"strengths": lst, "weaknesses": lst, "opportunities": lst, "threats": lst},
        "risk_analysis": {"financial_risks": lst, "technical_risks": lst, "legal_risks": lst,
                          "market_risks": lst, "operational_risks": lst, "risk_mitigations": lst},
        "validation_strategy": {"customer_interview_questions": lst, "market_survey_questions": lst,
                                "mvp_testing_strategy": "Landing page test",
                                "customer_acquisition_experiments": lst, "demand_validation_steps": lst},
        "final_assessment": {"recommendation": recommendation, "reasoning": "Demand looks plausible.",
                             "assumptions": lst, "overall_risk_assessment": "Moderate",
                             "recommended_next_steps": lst, "suggested_improvements": lst,
                             "verification_status": "preliminary_ai_assessment"},
        "sources": [{"title": "Example source", "url": "https://example.org/report"}],
    }
    return json.dumps(report)


@override_settings(AI_RETRY_BACKOFF_SECONDS=0, FIELD_ENCRYPTION_KEY=Fernet.generate_key().decode(),
                   SITE_BASE_URL="http://testserver")
class ValidationTestCase(TestCase):
    def setUp(self):
        call_command("seed_ai_defaults", stdout=StringIO())
        call_command("seed_business_lookups", stdout=StringIO())
        provider = AIProvider(name="Test", provider_type="openai", base_url="https://api.example.test/v1")
        provider.set_api_key("sk-test-abcd")
        provider.save()
        model = AIModel.objects.create(provider=provider, display_name="M", api_model_id="m1")
        feature = AIFeatureConfiguration.objects.get(identifier=F.IDEA_VALIDATION)
        feature.primary_model = model
        feature.retry_limit = 0
        feature.is_enabled = True
        feature.save()
        self.feature = feature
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
            "target_customers": "Parents of students in grades 6 to 10",
            "business_type": self.business_type.pk,
        }
        data.update(overrides)
        return data

    def validate_as(self, client, responses=None, data=None):
        responses = responses or [openai_ok(valid_validation_json())]
        with patch(POST_PATCH, side_effect=responses) as post:
            response = client.post(reverse("business:validate"), data or self.form_data())
        return response, post

    def make_user(self, email="user@example.com"):
        return User.objects.create_user(email=email, password=PASSWORD)


class FormTests(ValidationTestCase):
    def test_description_must_be_detailed(self):
        form = ValidationForm(data=self.form_data(business_description="Too short"))
        self.assertFalse(form.is_valid())
        self.assertIn("business_description", form.errors)

    def test_form_maps_to_validation_variables(self):
        form = ValidationForm(data=self.form_data(team_size="2 founders"))
        self.assertTrue(form.is_valid(), form.errors)
        variables = form.to_variables()
        self.assertEqual(variables["business_name"], "Tutor Connect")
        self.assertEqual(variables["target_audience"], "Parents of students in grades 6 to 10")
        self.assertEqual(variables["business_type"], "Online")
        self.assertEqual(variables["team_size"], "2 founders")

    def test_initial_from_names_matches_lookups_back_to_records(self):
        initial = initial_from_names({"industry": "Education", "country": "India", "budget": self.budget.name,
                                      "business_type": "Online", "target_audience": "Parents"})
        self.assertEqual(initial["industry"], self.sector.pk)
        self.assertEqual(initial["country"], self.country.pk)
        self.assertEqual(initial["target_customers"], "Parents")

    def test_renamed_sub_fields_still_produce_a_report(self):
        from apps.ai_engine.services.validation import parse_and_validate
        from apps.ai_engine.seed_data import validation_schema
        report = json.loads(valid_validation_json())
        report["business_feasibility"] = {"budget_assessment": "Moderate", "type": "Feasibility"}
        data = parse_and_validate(json.dumps(report), validation_schema())
        sections = build_sections(data)
        feasibility = next(s for s in sections if s["key"] == "business_feasibility")
        self.assertEqual(feasibility["items"][0]["label"], "Budget assessment")

    def test_object_values_are_shown_as_text(self):
        report = json.loads(valid_validation_json())
        report["market_analysis"]["market_size_estimate"] = {"low": "INR 1 Cr", "high": "INR 5 Cr"}
        market = next(s for s in build_sections(report) if s["key"] == "market_analysis")
        size = next(i for i in market["items"] if i["label"] == "Market size estimate")
        self.assertIn("Low: INR 1 Cr", size["value"])
        self.assertFalse(size["is_list"])

    def test_report_sections_flag_lists(self):
        report = json.loads(valid_validation_json())
        sections = build_sections(report)
        swot = next(s for s in sections if s["key"] == "swot_analysis")
        strengths = next(i for i in swot["items"] if i["label"] == "Strengths")
        self.assertTrue(strengths["is_list"])
        self.assertEqual(final_assessment(report)["recommendation_label"], "Refine the idea")


class GenerationFlowTests(ValidationTestCase):
    def test_generate_redirects_to_report_and_shows_preliminary_banner(self):
        response, post = self.validate_as(self.client)
        job = AIGenerationJob.objects.get(feature_identifier=F.IDEA_VALIDATION)
        self.assertRedirects(response, reverse("business:validation_report", args=[job.pk]))
        report = self.client.get(response["Location"])
        self.assertContains(report, "Preliminary AI assessment")
        self.assertContains(report, "SWOT analysis")
        self.assertContains(report, "Refine the idea")
        self.assertContains(report, "https://example.org/report")
        self.assertEqual(post.call_count, 1)

    def test_report_is_private_to_its_visitor(self):
        response, _ = self.validate_as(self.client)
        self.assertEqual(Client().get(response["Location"]).status_code, 404)

    def test_disabled_feature_shows_message(self):
        self.feature.is_enabled = False
        self.feature.save()
        response, post = self.validate_as(self.client)
        self.assertContains(response, "currently unavailable")
        post.assert_not_called()

    def test_failed_generation_shows_safe_message(self):
        response, _ = self.validate_as(self.client, responses=[FakeResponse(500, {})])
        self.assertContains(response, "temporarily unavailable")

    def test_regenerate_creates_new_report(self):
        response, _ = self.validate_as(self.client)
        old = AIGenerationJob.objects.get(feature_identifier=F.IDEA_VALIDATION)
        with patch(POST_PATCH, return_value=openai_ok(valid_validation_json("proceed"))) as post:
            again = self.client.post(reverse("business:regenerate_validation", args=[old.pk]))
        post.assert_called_once()
        new = AIGenerationJob.objects.exclude(pk=old.pk).get()
        self.assertRedirects(again, reverse("business:validation_report", args=[new.pk]))
        self.assertEqual(new.input_snapshot["business_name"], "Tutor Connect")

    def test_refine_prefills_form_from_report_inputs(self):
        response, _ = self.validate_as(self.client)
        job = AIGenerationJob.objects.get(feature_identifier=F.IDEA_VALIDATION)
        page = self.client.get(reverse("business:validate") + f"?refine={job.pk}")
        self.assertContains(page, 'value="Tutor Connect"')
        self.assertContains(page, "Editing the inputs")


class HandoffTests(ValidationTestCase):
    def test_discovery_handoff_prefills_validation_form(self):
        session = self.client.session
        session[HANDOFF_SESSION_KEY] = {
            "business_name": "Farm Juice Co", "business_description": "Fresh juice from local farms.",
            "industry": "Education", "country": "India", "budget": self.budget.name,
            "business_type": "Online", "target_audience": "Juice bars", "team_size": "",
            "additional_requirements": "", "state": "", "city": "",
        }
        session.save()
        page = self.client.get(reverse("business:validate"))
        self.assertContains(page, 'value="Farm Juice Co"')
        self.assertContains(page, "Pre-filled from your idea")

    def test_blank_parameter_clears_handoff(self):
        session = self.client.session
        session[HANDOFF_SESSION_KEY] = {"business_name": "X"}
        session.save()
        self.client.get(reverse("business:validate") + "?blank=1")
        self.assertNotIn(HANDOFF_SESSION_KEY, self.client.session)

    def test_roadmap_handoff_carries_validation_summary(self):
        response, _ = self.validate_as(self.client)
        job = AIGenerationJob.objects.get(feature_identifier=F.IDEA_VALIDATION)
        redirect = self.client.get(reverse("business:validation_roadmap", args=[job.pk]))
        self.assertRedirects(redirect, reverse("business:roadmap_form"), fetch_redirect_response=False)
        handoff = self.client.session[HANDOFF_SESSION_KEY]
        self.assertEqual(handoff["source"], "validation")
        self.assertEqual(handoff["validation_summary"]["recommendation"], "Refine the idea")
        self.assertEqual(handoff["business_name"], "Tutor Connect")
        self.assertIn("Point one", handoff["validation_summary"]["next_steps"])


class SaveAndClaimTests(ValidationTestCase):
    def test_guest_save_asks_login_then_claims_without_new_request(self):
        self.validate_as(self.client)
        job = AIGenerationJob.objects.get(feature_identifier=F.IDEA_VALIDATION)
        save = self.client.post(reverse("business:save_validation", args=[job.pk]))
        self.assertIn(reverse("accounts:login"), save["Location"])
        self.assertFalse(BusinessValidation.objects.exists())

        user = self.make_user()
        with patch(POST_PATCH) as post:
            self.client.post(reverse("accounts:login"), {"username": user.email, "password": PASSWORD})
            post.assert_not_called()
        job.refresh_from_db()
        self.assertEqual(job.owner, user)
        self.assertNotIn(GUEST_SUBJECT_SESSION_KEY, self.client.session)

        self.client.post(reverse("business:save_validation", args=[job.pk]))
        self.client.post(reverse("business:save_validation", args=[job.pk]))
        self.assertEqual(BusinessValidation.objects.filter(owner=user).count(), 1)

    def test_saved_reports_list_and_detail_are_private(self):
        user = self.make_user()
        self.client.force_login(user)
        self.validate_as(self.client)
        job = AIGenerationJob.objects.get(feature_identifier=F.IDEA_VALIDATION)
        self.client.post(reverse("business:save_validation", args=[job.pk]))
        saved = BusinessValidation.objects.get()
        self.assertContains(self.client.get(reverse("business:saved_validations")), "Validation: Tutor Connect")
        self.assertContains(self.client.get(reverse("business:saved_validation_detail", args=[saved.pk])),
                            "Preliminary AI assessment")

        other = self.make_user("other@example.com")
        self.client.force_login(other)
        self.assertEqual(self.client.get(reverse("business:saved_validation_detail", args=[saved.pk])).status_code,
                         404)

    def test_saved_report_roadmap_handoff(self):
        user = self.make_user()
        self.client.force_login(user)
        self.validate_as(self.client)
        job = AIGenerationJob.objects.get(feature_identifier=F.IDEA_VALIDATION)
        self.client.post(reverse("business:save_validation", args=[job.pk]))
        saved = BusinessValidation.objects.get()
        response = self.client.get(reverse("business:saved_validation_roadmap", args=[saved.pk]))
        self.assertRedirects(response, reverse("business:roadmap_form"), fetch_redirect_response=False)
        self.assertEqual(self.client.session[HANDOFF_SESSION_KEY]["validation_summary"]["recommendation"],
                         "Refine the idea")
