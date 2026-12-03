from decimal import Decimal as D
from io import StringIO
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from apps.ai_engine.services.generation import FeatureUnavailable
from apps.core.models import FeatureFlag

from .execution_logic import start_execution
from .models import FinancialScenario, Roadmap, RoadmapPhase, ScenarioPreset
from .simulator import Assumptions, Multipliers, SimulationError, project, scenario_projections

User = get_user_model()
PASSWORD = "Sturdy-Pass-2026"
RECOMMEND_PATCH = "apps.business.simulator_ai.run_feature"


def base(**changes):
    values = dict(investment=D("1000"), price=D("10"), customers=D("100"), monthly_growth_pct=D("0"),
                  variable_cost=D("4"), fixed_expenses=D("300"), horizon_months=12)
    values.update(changes)
    return Assumptions(**values)


class SimulatorMathTests(SimpleTestCase):
    def test_monthly_profit_and_totals(self):
        projection = project(base())
        self.assertEqual(projection.months[0]["profit"], D("300.00"))
        self.assertEqual(projection.summary["total_revenue"], D("12000.00"))
        self.assertEqual(projection.summary["total_expenses"], D("8400.00"))
        self.assertEqual(projection.summary["net_profit"], D("3600.00"))

    def test_break_even_payback_and_roi(self):
        summary = project(base()).summary
        self.assertEqual(summary["break_even_month"], 1)
        # Cumulative cash: -1000 + 300 per month, so it reaches zero in month 4.
        self.assertEqual(summary["payback_month"], 4)
        # Fixed 300 / (price 10 - variable 4) = 50 customers a month.
        self.assertEqual(summary["break_even_customers"], D("50.0"))
        # Net profit 3600 / investment 1000 = 360%.
        self.assertEqual(summary["roi_pct"], D("360.0"))

    def test_growth_compounds_each_month(self):
        projection = project(base(monthly_growth_pct=D("10")))
        self.assertEqual(projection.months[1]["customers"], D("110.0"))
        self.assertEqual(projection.months[2]["customers"], D("121.0"))

    def test_price_below_variable_cost_warns_and_never_breaks_even(self):
        summary = project(base(price=D("3"))).summary
        self.assertIsNone(summary["break_even_customers"])
        self.assertIsNone(summary["break_even_month"])
        self.assertIsNone(summary["payback_month"])
        self.assertLess(summary["net_profit"], 0)
        self.assertTrue(any("does not cover" in warning for warning in summary["warnings"]))

    def test_no_investment_means_no_roi(self):
        self.assertIsNone(project(base(investment=D("0"))).summary["roi_pct"])

    def test_invalid_assumptions_are_rejected(self):
        for changes in ({"price": D("0")}, {"horizon_months": 13}, {"monthly_growth_pct": D("200")},
                        {"investment": D("-1")}, {"fixed_expenses": D("-5")}):
            with self.subTest(changes=changes), self.assertRaises(SimulationError):
                project(base(**changes))

    def test_scenarios_order_conservative_expected_optimistic(self):
        presets = {
            "conservative": Multipliers(D("0.7"), D("0.5"), D("0.95"), D("1.1")),
            "expected": Multipliers(D("1"), D("1"), D("1"), D("1")),
            "optimistic": Multipliers(D("1.3"), D("1.5"), D("1.05"), D("0.95")),
        }
        results = scenario_projections(base(monthly_growth_pct=D("5")), presets)
        conservative, expected, optimistic = (results[k].summary["net_profit"]
                                              for k in ("conservative", "expected", "optimistic"))
        self.assertLess(conservative, expected)
        self.assertLess(expected, optimistic)


class SimulatorPageTests(TestCase):
    def setUp(self):
        call_command("seed_phase3_defaults", stdout=StringIO())
        call_command("seed_business_lookups", stdout=StringIO())
        call_command("seed_phase2_defaults", stdout=StringIO())
        self.user = User.objects.create_user(email="sim@example.com", password=PASSWORD)
        self.other = User.objects.create_user(email="sim2@example.com", password=PASSWORD)
        self.client.force_login(self.user)
        self.execution = self.make_business(self.user)

    def make_business(self, owner):
        roadmap = Roadmap.objects.create(owner=owner, subject_key=f"user:{owner.pk}", title="Tutor Connect",
                                         inputs={"industry": "Education", "business_description": "Tutors."},
                                         status=Roadmap.Status.COMPLETED)
        for n in range(1, 6):
            RoadmapPhase.objects.create(roadmap=roadmap, phase_number=n, status="pending")
        execution, _ = start_execution(roadmap, owner)
        return execution

    def assumptions_query(self, **changes):
        query = {"investment": "1000", "price": "10", "customers": "100", "monthly_growth_pct": "0",
                 "variable_cost": "4", "fixed_expenses": "300", "horizon_months": "12"}
        query.update(changes)
        return query

    def save(self, name, **changes):
        data = self.assumptions_query(**changes)
        data.update({"name": name, "kind": "expected"})
        return self.client.post(reverse("business:scenario_save", args=[self.execution.pk]), data)

    def test_presets_are_seeded(self):
        self.assertEqual(ScenarioPreset.objects.count(), 3)

    def test_requires_login(self):
        self.client.logout()
        response = self.client.get(reverse("business:simulator", args=[self.execution.pk]))
        self.assertEqual(response.status_code, 302)

    def test_other_users_business_is_not_found(self):
        self.client.force_login(self.other)
        response = self.client.get(reverse("business:simulator", args=[self.execution.pk]))
        self.assertEqual(response.status_code, 404)

    def test_disabled_flag_hides_the_simulator(self):
        FeatureFlag.objects.filter(key="FINANCIAL_SIMULATOR").update(is_enabled=False)
        response = self.client.get(reverse("business:simulator", args=[self.execution.pk]))
        self.assertEqual(response.status_code, 404)

    def test_calculate_shows_three_scenarios(self):
        response = self.client.get(reverse("business:simulator", args=[self.execution.pk]),
                                   self.assumptions_query())
        self.assertEqual(response.status_code, 200)
        for label in ("Conservative", "Expected", "Optimistic"):
            self.assertContains(response, label)
        self.assertContains(response, "Break-even month")

    def test_selling_price_of_zero_shows_a_clear_message(self):
        response = self.client.get(reverse("business:simulator", args=[self.execution.pk]),
                                   self.assumptions_query(price="0"))
        self.assertContains(response, "The selling price must be more than zero.")

    def test_save_then_open_detail(self):
        response = self.save("Base plan")
        scenario = FinancialScenario.objects.get()
        self.assertRedirects(response, reverse("business:scenario_detail",
                                               args=[self.execution.pk, scenario.pk]))
        detail = self.client.get(reverse("business:scenario_detail", args=[self.execution.pk, scenario.pk]))
        self.assertContains(detail, "Base plan")
        self.assertContains(detail, "Cumulative cash")

    def test_compare_needs_two_scenarios(self):
        self.save("Only one")
        scenario = FinancialScenario.objects.get()
        response = self.client.get(reverse("business:scenario_compare", args=[self.execution.pk]),
                                   {"scenario": [scenario.pk]})
        self.assertContains(response, "Choose at least two saved scenarios")

    def test_compare_two_scenarios_side_by_side(self):
        self.save("Plan A")
        self.save("Plan B", price="12")
        ids = list(FinancialScenario.objects.values_list("pk", flat=True))
        response = self.client.get(reverse("business:scenario_compare", args=[self.execution.pk]),
                                   {"scenario": ids})
        self.assertContains(response, "Plan A")
        self.assertContains(response, "Plan B")

    def test_recommendations_are_stored_from_the_ai_result(self):
        self.save("Base plan")
        scenario = FinancialScenario.objects.get()
        job = SimpleNamespace(status="succeeded", error_message="", result={"recommendations": [
            {"title": "Raise the price", "detail": "Net profit is thin at 10.", "area": "pricing"}]})
        with patch(RECOMMEND_PATCH, return_value=job):
            self.client.post(reverse("business:scenario_recommend", args=[self.execution.pk, scenario.pk]))
        scenario.refresh_from_db()
        self.assertEqual(scenario.recommendations[0]["title"], "Raise the price")
        self.assertIsNotNone(scenario.recommendations_at)

    def test_ai_unavailable_shows_the_reason(self):
        self.save("Base plan")
        scenario = FinancialScenario.objects.get()
        with patch(RECOMMEND_PATCH, side_effect=FeatureUnavailable("Financial recommendations are turned off.")):
            response = self.client.post(reverse("business:scenario_recommend",
                                                args=[self.execution.pk, scenario.pk]), follow=True)
        self.assertContains(response, "Financial recommendations are turned off.")

    def test_other_user_cannot_open_or_delete_a_scenario(self):
        self.save("Private plan")
        scenario = FinancialScenario.objects.get()
        self.client.force_login(self.other)
        opened = self.client.get(reverse("business:scenario_detail", args=[self.execution.pk, scenario.pk]))
        self.assertEqual(opened.status_code, 404)
        self.client.post(reverse("business:scenario_delete", args=[self.execution.pk, scenario.pk]))
        self.assertTrue(FinancialScenario.objects.filter(pk=scenario.pk).exists())

    def test_delete_removes_the_scenario(self):
        self.save("Temporary")
        scenario = FinancialScenario.objects.get()
        self.client.post(reverse("business:scenario_delete", args=[self.execution.pk, scenario.pk]))
        self.assertFalse(FinancialScenario.objects.exists())
