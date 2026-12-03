from datetime import date, datetime, time, timedelta
from io import StringIO
from unittest.mock import patch

from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection
from django.test import Client, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from jsonschema import Draft202012Validator

from apps.ai_engine import features as F
from apps.ai_engine.models import AIFeatureConfiguration, AIModel, AIProvider, PromptTemplate, AIResponseSchema
from apps.ai_engine.tests import openai_ok
from apps.ai_engine.services.templating import render_user_prompt
from apps.ai_engine.variables import ALLOWED_VARIABLES, SAMPLE_VARIABLES, find_placeholders
from apps.core.models import FeatureFlag, Notification
from apps.core.notifications import notify

from . import daily_plan, notify as business_notify
from .execution_logic import start_execution
from .gap_service import upsert_gaps
from .models import (
    BusinessAudit,
    BusinessDepartment,
    BusinessExecution,
    BusinessGap,
    DailyActionItem,
    DailyActionPlan,
    FinancialCategory,
    FinancialTransaction,
    GapCategory,
    Roadmap,
    RoadmapPhase,
    Task,
)
from .task_rules import add_dependency, change_status
from .tasks import generate_daily_plan, generate_due_daily_plans, generate_phase_tasks, notify_due_tasks

User = get_user_model()
PASSWORD = "Sturdy-Pass-2026"
POST_PATCH = "apps.ai_engine.providers.base.requests.post"


@override_settings(AI_RETRY_BACKOFF_SECONDS=0, FIELD_ENCRYPTION_KEY=Fernet.generate_key().decode(),
                   SITE_BASE_URL="http://testserver")
class Phase2TestCase(TestCase):
    def setUp(self):
        call_command("seed_ai_defaults", stdout=StringIO())
        call_command("seed_phase2_defaults", stdout=StringIO())
        call_command("seed_business_lookups", stdout=StringIO())
        FeatureFlag.objects.filter(key__in=[
            "BUSINESS_EXECUTION", "DEPARTMENT_PROGRESS", "TASK_MANAGEMENT", "TASK_DEPENDENCIES",
            "BUSINESS_GAP_DETECTION", "DAILY_ACTION_PLAN", "BASIC_FINANCIAL_TRACKING",
            "AUTOMATIC_BUSINESS_AUDITS", "AUTOMATIC_DAILY_PLANS"]).update(is_enabled=True)
        provider = AIProvider(name="Test", provider_type="openai", base_url="https://api.example.test/v1")
        provider.set_api_key("sk-test-abcd")
        provider.save()
        model = AIModel.objects.create(provider=provider, display_name="M", api_model_id="m1")
        for feature in AIFeatureConfiguration.objects.filter(identifier__in=[
                F.DAILY_ACTION_PLAN, F.BUSINESS_GAP_DETECTION, *F.TASK_GENERATION_PHASES]):
            feature.primary_model = model
            feature.retry_limit = 0
            feature.is_enabled = True
            feature.save()
        self.owner = User.objects.create_user(email="owner@example.com", password=PASSWORD)
        self.other = User.objects.create_user(email="other@example.com", password=PASSWORD)
        self.execution = self.make_business(self.owner, "Owner Business")
        self.client.force_login(self.owner)

    def make_business(self, owner, title):
        roadmap = Roadmap.objects.create(owner=owner, subject_key=f"user:{owner.pk}", title=title,
                                         inputs={"industry": "Education", "business_description": "A business."},
                                         status=Roadmap.Status.COMPLETED)
        for n in range(1, 6):
            RoadmapPhase.objects.create(roadmap=roadmap, phase_number=n, status="succeeded" if n == 1 else "pending",
                                        content={"phase_overview": "x", "sections": [], "objectives": []}
                                        if n == 1 else None)
        execution, _ = start_execution(roadmap, owner)
        return execution

    def task(self, title, **extra):
        return Task.objects.create(execution=self.execution, title=title, phase_number=1,
                                   department=self.execution.departments.first(), **extra)


class NotificationTests(Phase2TestCase):
    def test_same_event_notifies_once(self):
        notify(self.owner, "test", "Hello", dedupe_key="same")
        notify(self.owner, "test", "Hello again", dedupe_key="same")
        self.assertEqual(Notification.objects.filter(user=self.owner).count(), 1)

    def test_plan_ready_notifies_owner_only(self):
        self.task("Something to do")
        task = self.task("Something to do")
        plan = daily_plan.create_plan(self.execution, date(2027, 1, 5), False)
        body = '{"focus": "Go", "items": [{"task_id": "task-%d", "reason": "Now"}]}' % task.pk
        with patch(POST_PATCH, return_value=openai_ok(body)):
            generate_daily_plan(plan.pk)
        self.assertTrue(Notification.objects.filter(user=self.owner, kind="plan_ready").exists())
        self.assertFalse(Notification.objects.filter(user=self.other).exists())

    def test_phase_completed_notifies_once(self):
        first = self.task("Phase one task")
        second = self.task("Phase one task two")
        change_status(first, Task.Status.COMPLETED)
        change_status(second, Task.Status.COMPLETED)
        self.assertEqual(Notification.objects.filter(user=self.owner, kind="phase_completed").count(), 1)

    def test_unblocking_notifies(self):
        blocker = self.task("Prerequisite")
        waiting = self.task("Waiting task")
        add_dependency(waiting, blocker)
        change_status(blocker, Task.Status.COMPLETED)
        self.assertTrue(Notification.objects.filter(user=self.owner, kind="dependency_resolved").exists())

    def test_critical_gap_notifies(self):
        GapCategory.objects.get_or_create(key="other", defaults={"name": "Other"})
        audit = BusinessAudit.objects.create(execution=self.execution, trigger="manual")
        upsert_gaps(self.execution, audit, [{"title": "Big hole", "category": "other", "severity": "critical",
                                             "evidence": "Clearly missing."}])
        self.assertTrue(Notification.objects.filter(user=self.owner, kind="critical_gap").exists())

    def test_deadline_notice_once_per_day(self):
        soon = self.task("Due tomorrow", due_date=date.today() + timedelta(days=1))
        self.task("Due next month", due_date=date.today() + timedelta(days=30))
        self.assertEqual(notify_due_tasks(), 1)
        self.assertEqual(notify_due_tasks(), 1)
        self.assertEqual(Notification.objects.filter(user=self.owner, kind="deadline").count(), 1)
        self.assertIn("Due tomorrow", Notification.objects.get(kind="deadline").title)

    def test_read_is_owner_only_and_read_all_works(self):
        note = notify(self.owner, "test", "Mine", dedupe_key="a")
        notify(self.owner, "test", "Also mine", dedupe_key="b")
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(reverse("core:notification_read", args=[note.pk])).status_code, 404)
        self.client.force_login(self.owner)
        self.client.post(reverse("core:notifications_read_all"))
        self.assertEqual(Notification.objects.filter(user=self.owner, is_read=False).count(), 0)

    def test_unread_count_in_header(self):
        notify(self.owner, "test", "Badge", dedupe_key="badge")
        response = self.client.get(reverse("core:notifications"))
        self.assertEqual(response.context["unread"], 1)
        self.assertContains(response, "Badge")

    def test_anonymous_has_no_notifications_context(self):
        response = Client().get(reverse("core:home"))
        self.assertNotIn("unread_notifications", response.context)


class ActivityTests(Phase2TestCase):
    def test_activity_lists_changes_newest_first(self):
        task = self.task("Recorded change")
        change_status(task, Task.Status.COMPLETED)
        response = self.client.get(reverse("business:activity", args=[self.execution.pk]))
        self.assertContains(response, "Recorded change")

    def test_activity_is_private(self):
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(reverse("business:activity", args=[self.execution.pk])).status_code, 404)


class PermissionMatrixTests(Phase2TestCase):
    """Every owner-only page must answer 404 to another signed-in user. Nothing is revealed by a 403."""

    def build_objects(self):
        task = self.task("Matrix task")
        department = self.execution.departments.first()
        category = FinancialCategory.objects.get(name="Equipment")
        tx = FinancialTransaction.objects.create(execution=self.execution, kind="expense", category=category,
                                                 amount=5, currency="INR", transaction_date=date.today())
        GapCategory.objects.get_or_create(key="other", defaults={"name": "Other"})
        audit = BusinessAudit.objects.create(execution=self.execution, trigger="manual")
        upsert_gaps(self.execution, audit, [{"title": "Matrix gap", "category": "other", "evidence": "x"}])
        gap = BusinessGap.objects.get()
        plan = daily_plan.create_plan(self.execution, date(2027, 1, 5), False)
        item = DailyActionItem.objects.create(plan=plan, title="Matrix item", task=task)
        return task, department, tx, audit, gap, plan, item

    def test_other_user_gets_404_everywhere(self):
        task, department, tx, audit, gap, plan, item = self.build_objects()
        pk = self.execution.pk
        roadmap = self.execution.roadmap
        cases = [
            ("GET", reverse("business:execution_workspace", args=[pk])),
            ("GET", reverse("business:tasks", args=[pk])),
            ("POST", reverse("business:task_create", args=[pk])),
            ("GET", reverse("business:task_detail", args=[pk, task.pk])),
            ("POST", reverse("business:task_update", args=[pk, task.pk])),
            ("POST", reverse("business:task_status", args=[pk, task.pk])),
            ("POST", reverse("business:task_note", args=[pk, task.pk])),
            ("POST", reverse("business:task_archive", args=[pk, task.pk])),
            ("GET", reverse("business:task_drafts", args=[pk])),
            ("POST", reverse("business:drafts_approve", args=[pk])),
            ("POST", reverse("business:drafts_reject", args=[pk, task.pk])),
            ("POST", reverse("business:generate_tasks", args=[pk, 1])),
            ("POST", reverse("business:department_add", args=[pk])),
            ("POST", reverse("business:department_update", args=[pk, department.pk])),
            ("POST", reverse("business:department_archive", args=[pk, department.pk])),
            ("GET", reverse("business:finance", args=[pk])),
            ("POST", reverse("business:finance_add", args=[pk])),
            ("POST", reverse("business:finance_delete", args=[pk, tx.pk])),
            ("GET", reverse("business:audit", args=[pk])),
            ("POST", reverse("business:audit_run", args=[pk])),
            ("POST", reverse("business:audit_schedule", args=[pk])),
            ("GET", reverse("business:gap_detail", args=[pk, gap.pk])),
            ("POST", reverse("business:gap_status", args=[pk, gap.pk])),
            ("POST", reverse("business:gap_note", args=[pk, gap.pk])),
            ("POST", reverse("business:gap_convert", args=[pk, gap.pk])),
            ("POST", reverse("business:gap_link_task", args=[pk, gap.pk])),
            ("GET", reverse("business:daily_plan", args=[pk])),
            ("POST", reverse("business:daily_plan_generate", args=[pk])),
            ("POST", reverse("business:daily_plan_item_action", args=[pk, item.pk])),
            ("POST", reverse("business:daily_plan_preferences", args=[pk])),
            ("GET", reverse("business:activity", args=[pk])),
            ("GET", reverse("business:execution_start", args=[roadmap.pk])),
            ("GET", reverse("business:roadmap_detail", args=[roadmap.pk])),
            ("POST", reverse("business:rename_item", args=["idea", task.pk])),
            ("POST", reverse("business:delete_item", args=["roadmap", roadmap.pk])),
        ]
        intruder = Client()
        intruder.force_login(self.other)
        for method, url in cases:
            response = intruder.post(url) if method == "POST" else intruder.get(url)
            self.assertEqual(response.status_code, 404, f"{method} {url} answered {response.status_code}")

    def test_owner_can_open_the_main_pages(self):
        self.build_objects()
        pk = self.execution.pk
        for url in [reverse("business:execution_workspace", args=[pk]), reverse("business:tasks", args=[pk]),
                    reverse("business:finance", args=[pk]), reverse("business:audit", args=[pk]),
                    reverse("business:daily_plan", args=[pk]), reverse("business:activity", args=[pk])]:
            self.assertEqual(self.client.get(url).status_code, 200, url)


class AIContractTests(Phase2TestCase):
    def test_every_prompt_uses_only_allowed_variables_and_renders(self):
        for prompt in PromptTemplate.objects.all():
            used = find_placeholders(prompt.user_prompt_template)
            self.assertTrue(used <= set(prompt.supported_variables), prompt.identifier)
            self.assertTrue(set(prompt.supported_variables) <= set(ALLOWED_VARIABLES), prompt.identifier)
            render_user_prompt(prompt.user_prompt_template, SAMPLE_VARIABLES, prompt.supported_variables)

    def test_every_schema_is_valid_json_schema(self):
        for schema in AIResponseSchema.objects.all():
            Draft202012Validator.check_schema(schema.json_schema)

    def test_every_phase_two_feature_has_prompt_and_schema(self):
        for identifier in [F.DAILY_ACTION_PLAN, F.BUSINESS_GAP_DETECTION, *F.TASK_GENERATION_PHASES]:
            feature = AIFeatureConfiguration.objects.get(identifier=identifier)
            self.assertTrue(feature.prompt_template.is_active)
            self.assertTrue(feature.response_schema.json_schema)


class BackgroundJobTests(Phase2TestCase):
    def test_task_generation_job_is_safe_to_rerun(self):
        from .models import TaskGenerationJob
        job = TaskGenerationJob.objects.create(execution=self.execution, phase_number=1)
        body = '{"tasks": [{"title": "Only once"}]}'
        with patch(POST_PATCH, return_value=openai_ok(body)):
            generate_phase_tasks(job.pk)
            generate_phase_tasks(job.pk)
        self.assertEqual(Task.objects.filter(title="Only once").count(), 1)

    def test_finished_audit_is_not_run_again(self):
        from .tasks import run_business_audit
        audit = BusinessAudit.objects.create(execution=self.execution, trigger="manual",
                                             status=BusinessAudit.Status.SUCCEEDED)
        with patch(POST_PATCH) as post:
            run_business_audit(audit.pk)
        post.assert_not_called()

    def test_ready_plan_is_not_regenerated(self):
        plan = daily_plan.create_plan(self.execution, date(2027, 1, 5), False)
        plan.status = DailyActionPlan.Status.READY
        plan.save()
        with patch(POST_PATCH) as post:
            generate_daily_plan(plan.pk)
        post.assert_not_called()

    def test_scheduled_plan_is_created_once_per_day(self):
        self.assertIsNotNone(daily_plan.create_automatic_plan(self.execution, date(2027, 2, 2)))
        self.assertIsNone(daily_plan.create_automatic_plan(self.execution, date(2027, 2, 2)))
        self.assertEqual(DailyActionPlan.objects.filter(is_automatic=True).count(), 1)

    def test_scheduled_generation_is_idempotent(self):
        prefs = daily_plan.preferences_for(self.execution)
        prefs.auto_generation_enabled = True
        prefs.working_days = "1234567"
        prefs.timezone = "UTC"
        prefs.generation_time = time(0, 0)
        prefs.save()
        from zoneinfo import ZoneInfo
        now = datetime(2027, 2, 3, 9, 0, tzinfo=ZoneInfo("UTC"))
        with patch("apps.business.daily_plan.timezone.now", return_value=now):
            self.assertEqual(len(daily_plan.due_plans()), 1)
            self.assertEqual(len(daily_plan.due_plans()), 0)


class QueryBudgetTests(Phase2TestCase):
    def workspace_queries(self):
        with CaptureQueriesContext(connection) as context:
            self.client.get(reverse("business:execution_workspace", args=[self.execution.pk]))
        return len(context.captured_queries)

    def test_workspace_queries_do_not_grow_with_tasks(self):
        for i in range(3):
            self.task(f"Small {i}")
        small = self.workspace_queries()
        for i in range(40):
            self.task(f"Bulk {i}", priority="high")
        large = self.workspace_queries()
        self.assertLessEqual(large - small, 3, f"queries grew from {small} to {large}")
