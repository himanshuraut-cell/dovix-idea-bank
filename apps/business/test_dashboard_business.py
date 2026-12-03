from datetime import date, timedelta
from decimal import Decimal
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from apps.core.models import FeatureFlag

from .execution_dashboard import estimated_investment, money
from .execution_logic import start_execution
from .models import FinancialCategory, FinancialTransaction, Roadmap, RoadmapPhase, Task
from .task_rules import change_status

User = get_user_model()
PASSWORD = "Sturdy-Pass-2026"
PHASE2 = {"financial_model": {"initial_investment": 150000, "price_per_unit": 500,
                              "variable_cost_per_unit": 200, "fixed_monthly_costs": 30000,
                              "units_per_month": {"conservative": 50, "expected": 120, "optimistic": 200}}}


class DashboardTestCase(TestCase):
    def setUp(self):
        call_command("seed_phase2_defaults", stdout=StringIO())
        FeatureFlag.objects.filter(key__in=["BASIC_FINANCIAL_TRACKING", "TASK_MANAGEMENT",
                                            "DEPARTMENT_PROGRESS", "BUSINESS_EXECUTION"]).update(is_enabled=True)
        self.user = User.objects.create_user(email="dash@example.com", password=PASSWORD)
        self.other = User.objects.create_user(email="dash2@example.com", password=PASSWORD)
        self.client.force_login(self.user)
        self.execution = self.make_business(self.user, "Tutor Connect")
        self.expense = FinancialCategory.objects.get(name="Equipment")
        self.revenue = FinancialCategory.objects.get(name="Sales")
        self.capital = FinancialCategory.objects.get(name="Owner capital")

    def make_business(self, owner, title, phase2=True):
        roadmap = Roadmap.objects.create(owner=owner, subject_key=f"user:{owner.pk}", title=title,
                                         inputs={"industry": "Education", "business_description": "Tutors."},
                                         status=Roadmap.Status.COMPLETED)
        RoadmapPhase.objects.create(roadmap=roadmap, phase_number=2, status="succeeded",
                                    content=PHASE2 if phase2 else {"phase_overview": "x"})
        for n in (1, 3, 4, 5):
            RoadmapPhase.objects.create(roadmap=roadmap, phase_number=n, status="pending")
        execution, _ = start_execution(roadmap, owner)
        return execution

    def record(self, execution, kind, category, amount, when=None, description=""):
        return FinancialTransaction.objects.create(
            execution=execution, kind=kind, category=category, amount=Decimal(amount),
            currency="INR", transaction_date=when or date.today(), description=description,
        )


class SummaryTests(DashboardTestCase):
    def test_estimated_investment_comes_from_roadmap_phase_two(self):
        self.assertEqual(estimated_investment(self.execution), Decimal("150000"))

    def test_estimated_investment_absent_when_roadmap_lacks_it(self):
        other = self.make_business(self.user, "No numbers", phase2=False)
        self.assertIsNone(estimated_investment(other))

    def test_estimated_and_actual_investment_are_separate(self):
        self.record(self.execution, FinancialTransaction.Kind.INITIAL_INVESTMENT, self.capital, "50000")
        figures = money(self.execution, date.today())
        self.assertEqual(figures["estimated_investment"], Decimal("150000"))
        self.assertEqual(figures["actual_investment"], Decimal("50000"))

    def test_money_totals_by_kind(self):
        self.record(self.execution, FinancialTransaction.Kind.INITIAL_INVESTMENT, self.capital, "10000")
        self.record(self.execution, FinancialTransaction.Kind.ADDITIONAL_INVESTMENT, self.capital, "5000")
        self.record(self.execution, FinancialTransaction.Kind.EXPENSE, self.expense, "2000")
        self.record(self.execution, FinancialTransaction.Kind.REVENUE, self.revenue, "8000")
        figures = money(self.execution, date.today())
        self.assertEqual(figures["actual_investment"], Decimal("15000"))
        self.assertEqual(figures["expenses"], Decimal("2000"))
        self.assertEqual(figures["revenue"], Decimal("8000"))
        self.assertEqual(figures["net"], Decimal("6000"))

    def test_monthly_revenue_counts_only_this_month(self):
        today = date.today()
        last_month = today.replace(day=1) - timedelta(days=1)
        self.record(self.execution, FinancialTransaction.Kind.REVENUE, self.revenue, "300", when=today)
        self.record(self.execution, FinancialTransaction.Kind.REVENUE, self.revenue, "900", when=last_month)
        self.assertEqual(money(self.execution, today)["monthly_revenue"], Decimal("300"))

    def test_decimal_amounts_are_exact(self):
        self.record(self.execution, FinancialTransaction.Kind.EXPENSE, self.expense, "0.10")
        self.record(self.execution, FinancialTransaction.Kind.EXPENSE, self.expense, "0.20")
        self.assertEqual(money(self.execution, date.today())["expenses"], Decimal("0.30"))

    def test_task_counts_match_database(self):
        a = Task.objects.create(execution=self.execution, title="A", status=Task.Status.PENDING,
                                due_date=date.today() - timedelta(days=2))
        b = Task.objects.create(execution=self.execution, title="B", status=Task.Status.PENDING)
        Task.objects.create(execution=self.execution, title="C", status=Task.Status.DRAFT)
        change_status(b, Task.Status.COMPLETED)
        response = self.client.get(reverse("business:execution_workspace", args=[self.execution.pk]))
        tasks = response.context["tasks"]
        self.assertEqual(tasks["total"], 2)
        self.assertEqual(tasks["completed"], 1)
        self.assertEqual(tasks["overdue"], 1)
        self.assertEqual(response.context["readiness"], 50)

    def test_readiness_not_started_without_tasks(self):
        response = self.client.get(reverse("business:execution_workspace", args=[self.execution.pk]))
        self.assertEqual(response.context["readiness_label"], "Not started")


class DeadlineAndFocusTests(DashboardTestCase):
    def test_deadlines_show_upcoming_and_overdue_only(self):
        soon = Task.objects.create(execution=self.execution, title="Soon", status=Task.Status.PENDING,
                                   due_date=date.today() + timedelta(days=3))
        late = Task.objects.create(execution=self.execution, title="Late", status=Task.Status.PENDING,
                                   due_date=date.today() - timedelta(days=1))
        Task.objects.create(execution=self.execution, title="Far away", status=Task.Status.PENDING,
                            due_date=date.today() + timedelta(days=60))
        Task.objects.create(execution=self.execution, title="Finished", status=Task.Status.COMPLETED,
                            due_date=date.today())
        response = self.client.get(reverse("business:execution_workspace", args=[self.execution.pk]))
        titles = [item["task"].title for item in response.context["deadlines"]]
        self.assertEqual(titles, ["Late", "Soon"])
        self.assertTrue(response.context["deadlines"][0]["overdue"])

    def test_suggested_list_skips_blocked_and_orders_by_priority(self):
        Task.objects.create(execution=self.execution, title="Low one", priority="low", status=Task.Status.PENDING)
        Task.objects.create(execution=self.execution, title="Critical one", priority="critical",
                            status=Task.Status.PENDING)
        Task.objects.create(execution=self.execution, title="Blocked", priority="critical",
                            status=Task.Status.BLOCKED)
        response = self.client.get(reverse("business:execution_workspace", args=[self.execution.pk]))
        titles = [t.title for t in response.context["focus"]]
        self.assertEqual(titles, ["Critical one", "Low one"])


class PhaseAndPageTests(DashboardTestCase):
    def test_phase_rows_have_status_label_and_view_link(self):
        Task.objects.create(execution=self.execution, title="Phase two work", phase_number=2,
                            status=Task.Status.COMPLETED)
        response = self.client.get(reverse("business:execution_workspace", args=[self.execution.pk]))
        rows = {r["number"]: r for r in response.context["phases"]}
        self.assertEqual(rows[2]["label"], "Completed")
        self.assertEqual(rows[1]["label"], "Not started")
        self.assertContains(response, "?phase=2")

    def test_chart_data_is_embedded(self):
        response = self.client.get(reverse("business:execution_workspace", args=[self.execution.pk]))
        self.assertContains(response, 'id="dash-chart-data"')
        self.assertIn("phase_labels", response.context["chart"])

    def test_business_switcher_lists_own_businesses_only(self):
        second = self.make_business(self.user, "Second business")
        self.make_business(self.other, "Not mine")
        response = self.client.get(reverse("business:execution_workspace", args=[self.execution.pk]))
        self.assertContains(response, "Second business")
        self.assertNotContains(response, "Not mine")
        self.assertContains(response, reverse("business:execution_workspace", args=[second.pk]))

    def test_other_user_cannot_view_business_dashboard(self):
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(reverse("business:execution_workspace", args=[self.execution.pk])).status_code,
                         404)

    def test_recent_activity_is_shown(self):
        Task.objects.create(execution=self.execution, title="Activity source", status=Task.Status.PENDING)
        self.record(self.execution, FinancialTransaction.Kind.REVENUE, self.revenue, "100")
        self.client.post(reverse("business:finance_add", args=[self.execution.pk]), {
            "kind": "revenue", "category": self.revenue.pk, "amount": "250",
            "transaction_date": date.today().isoformat(), "description": "First sale"})
        response = self.client.get(reverse("business:execution_workspace", args=[self.execution.pk]))
        self.assertTrue(response.context["activity"])


class FinanceRecordingTests(DashboardTestCase):
    def post_record(self, **overrides):
        data = {"kind": "expense", "category": self.expense.pk, "amount": "1200",
                "transaction_date": date.today().isoformat(), "description": "Laptop"}
        data.update(overrides)
        return self.client.post(reverse("business:finance_add", args=[self.execution.pk]), data, follow=True)

    def test_valid_record_is_saved(self):
        self.post_record()
        record = FinancialTransaction.objects.get()
        self.assertEqual(record.amount, Decimal("1200.00"))
        self.assertEqual(record.recorded_by, self.user)
        self.assertEqual(record.currency, self.execution.currency)

    def test_category_must_match_type(self):
        response = self.post_record(kind="revenue")
        self.assertContains(response, "Choose a category that matches the type")
        self.assertFalse(FinancialTransaction.objects.exists())

    def test_zero_or_negative_amount_refused(self):
        self.post_record(amount="0")
        self.post_record(amount="-5")
        self.assertFalse(FinancialTransaction.objects.exists())

    def test_future_date_refused(self):
        response = self.post_record(transaction_date=(date.today() + timedelta(days=2)).isoformat())
        self.assertContains(response, "cannot be in the future")
        self.assertFalse(FinancialTransaction.objects.exists())

    def test_delete_is_owner_only(self):
        record = self.record(self.execution, FinancialTransaction.Kind.EXPENSE, self.expense, "100")
        self.client.force_login(self.other)
        response = self.client.post(reverse("business:finance_delete", args=[self.execution.pk, record.pk]))
        self.assertEqual(response.status_code, 404)
        self.assertTrue(FinancialTransaction.objects.filter(pk=record.pk).exists())

    def test_owner_can_delete_and_totals_update(self):
        record = self.record(self.execution, FinancialTransaction.Kind.EXPENSE, self.expense, "100")
        self.client.post(reverse("business:finance_delete", args=[self.execution.pk, record.pk]))
        self.assertEqual(money(self.execution, date.today())["expenses"], Decimal("0"))

    def test_finance_page_disabled_by_flag(self):
        FeatureFlag.objects.filter(key="BASIC_FINANCIAL_TRACKING").update(is_enabled=False)
        self.assertEqual(self.client.get(reverse("business:finance", args=[self.execution.pk])).status_code, 404)

    def test_finance_page_lists_records(self):
        self.record(self.execution, FinancialTransaction.Kind.REVENUE, self.revenue, "4321", description="Big sale")
        response = self.client.get(reverse("business:finance", args=[self.execution.pk]))
        self.assertContains(response, "Big sale")
        self.assertContains(response, "4321.00")

    def test_sidebar_finances_links_when_enabled(self):
        response = self.client.get(reverse("accounts:dashboard"))
        self.assertContains(response, reverse("business:finance", args=[self.execution.pk]))
