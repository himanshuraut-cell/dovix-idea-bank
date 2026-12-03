import json
from datetime import datetime, time
from io import StringIO
from unittest.mock import patch
from zoneinfo import ZoneInfo

from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from apps.ai_engine import features as F
from apps.ai_engine.models import AIFeatureConfiguration, AIModel, AIProvider
from apps.ai_engine.tests import FakeResponse, openai_ok
from apps.core.models import FeatureFlag, PlatformSettings

from . import daily_plan
from .execution_logic import start_execution
from .models import (
    BusinessExecutionPreferences,
    DailyActionItem,
    DailyActionPlan,
    Roadmap,
    RoadmapPhase,
    Task,
    TaskDependency,
)
from .task_rules import add_dependency, change_status
from .tasks import generate_daily_plan, generate_due_daily_plans

User = get_user_model()
PASSWORD = "Sturdy-Pass-2026"
POST_PATCH = "apps.ai_engine.providers.base.requests.post"


def plan_json(*items, suggestions=(), focus="Start with the overdue work."):
    return json.dumps({"focus": focus, "items": list(items), "suggested_tasks": list(suggestions),
                       "alerts": ["Keep the momentum."]})


@override_settings(AI_RETRY_BACKOFF_SECONDS=0, FIELD_ENCRYPTION_KEY=Fernet.generate_key().decode(),
                   SITE_BASE_URL="http://testserver")
class DailyTestCase(TestCase):
    def setUp(self):
        call_command("seed_ai_defaults", stdout=StringIO())
        call_command("seed_phase2_defaults", stdout=StringIO())
        FeatureFlag.objects.filter(key__in=["DAILY_ACTION_PLAN", "AUTOMATIC_DAILY_PLANS", "TASK_MANAGEMENT"]).update(
            is_enabled=True)
        provider = AIProvider(name="Test", provider_type="openai", base_url="https://api.example.test/v1")
        provider.set_api_key("sk-test-abcd")
        provider.save()
        model = AIModel.objects.create(provider=provider, display_name="M", api_model_id="m1")
        feature = AIFeatureConfiguration.objects.get(identifier=F.DAILY_ACTION_PLAN)
        feature.primary_model = model
        feature.retry_limit = 0
        feature.is_enabled = True
        feature.save()
        self.user = User.objects.create_user(email="daily@example.com", password=PASSWORD)
        self.other = User.objects.create_user(email="daily2@example.com", password=PASSWORD)
        self.client.force_login(self.user)
        self.execution = self.make_business(self.user, "Tutor Connect")
        self.prefs = daily_plan.preferences_for(self.execution)
        self.prefs.working_days = "1234567"
        self.prefs.timezone = "UTC"
        self.prefs.working_hours_per_day = 2
        self.prefs.save()

    def make_business(self, owner, title):
        roadmap = Roadmap.objects.create(owner=owner, subject_key=f"user:{owner.pk}", title=title,
                                         inputs={"industry": "Education"}, status=Roadmap.Status.COMPLETED)
        for n in range(1, 6):
            RoadmapPhase.objects.create(roadmap=roadmap, phase_number=n, status="pending")
        execution, _ = start_execution(roadmap, owner)
        return execution

    def task(self, title, status=Task.Status.PENDING, **extra):
        return Task.objects.create(execution=self.execution, title=title, status=status,
                                   department=self.execution.departments.first(), **extra)

    def generate(self, body, plan_date=None, automatic=False):
        plan = daily_plan.create_plan(self.execution, plan_date or datetime(2027, 1, 5).date(), automatic)
        with patch(POST_PATCH, return_value=openai_ok(body)) as post:
            generate_daily_plan(plan.pk)
        plan.refresh_from_db()
        return plan, post


class CandidateTests(DailyTestCase):
    def test_blocked_tasks_are_never_candidates(self):
        first = self.task("Verify identity")
        blocked = self.task("Activate payments")
        add_dependency(blocked, first)
        titles = [t.title for t, _ in daily_plan.candidates(self.execution, datetime(2027, 1, 5).date())]
        self.assertIn("Verify identity", titles)
        self.assertNotIn("Activate payments", titles)

    def test_prerequisite_of_blocked_task_is_offered_with_reason(self):
        first = self.task("Verify identity")
        blocked = self.task("Activate payments")
        add_dependency(blocked, first)
        reasons = {t.title: r for t, r in daily_plan.candidates(self.execution, datetime(2027, 1, 5).date())}
        self.assertIn("Unblocks", reasons["Verify identity"])

    def test_completed_draft_and_archived_are_excluded(self):
        self.task("Done", status=Task.Status.COMPLETED)
        self.task("Draft", status=Task.Status.DRAFT)
        self.task("Archived", archived=True)
        self.task("Open")
        titles = [t.title for t, _ in daily_plan.candidates(self.execution, datetime(2027, 1, 5).date())]
        self.assertEqual(titles, ["Open"])

    def test_overdue_first(self):
        self.task("Later", priority="critical", due_date=datetime(2027, 3, 1).date())
        self.task("Overdue low", priority="low", due_date=datetime(2026, 12, 1).date())
        titles = [t.title for t, _ in daily_plan.candidates(self.execution, datetime(2027, 1, 5).date())]
        self.assertEqual(titles[0], "Overdue low")


class GenerationTests(DailyTestCase):
    def test_plan_items_come_from_candidates_only(self):
        a = self.task("Pick me", priority="high")
        plan, _ = self.generate(plan_json({"task_id": f"task-{a.pk}", "reason": "High priority.",
                                           "estimated_minutes": 45}, {"task_id": "task-99999", "reason": "bogus"}))
        self.assertEqual(plan.status, DailyActionPlan.Status.READY)
        self.assertEqual(list(plan.items.values_list("title", flat=True)), ["Pick me"])
        self.assertEqual(plan.total_minutes, 45)

    def test_blocked_task_suggested_by_ai_is_rejected(self):
        first = self.task("First")
        blocked = self.task("Blocked one")
        add_dependency(blocked, first)
        plan, _ = self.generate(plan_json({"task_id": f"task-{blocked.pk}", "reason": "Do it now"}))
        self.assertFalse(plan.items.filter(title="Blocked one").exists())

    def test_minutes_are_capped_to_available_time(self):
        a = self.task("Long one")
        b = self.task("Second")
        plan, _ = self.generate(plan_json({"task_id": f"task-{a.pk}", "estimated_minutes": 100},
                                          {"task_id": f"task-{b.pk}", "estimated_minutes": 60}))
        self.assertLessEqual(plan.total_minutes, 120)
        self.assertEqual(plan.items.count(), 1)

    def test_non_working_day_makes_no_ai_call(self):
        self.prefs.working_days = "1"
        self.prefs.save()
        self.task("Anything")
        plan, post = self.generate(plan_json(), plan_date=datetime(2027, 1, 6).date())
        post.assert_not_called()
        self.assertIn("not one of your working days", plan.focus)

    def test_no_open_tasks_makes_no_ai_call(self):
        plan, post = self.generate(plan_json())
        post.assert_not_called()
        self.assertEqual(plan.status, DailyActionPlan.Status.READY)

    def test_ai_choosing_nothing_valid_fails_plan(self):
        self.task("Only task")
        plan, _ = self.generate(plan_json({"task_id": "task-424242"}))
        self.assertEqual(plan.status, DailyActionPlan.Status.FAILED)

    def test_ai_error_is_recorded_on_plan(self):
        self.task("Anything")
        plan = daily_plan.create_plan(self.execution, datetime(2027, 1, 5).date(), False)
        with patch(POST_PATCH, return_value=FakeResponse(500, {})):
            generate_daily_plan(plan.pk)
        plan.refresh_from_db()
        self.assertEqual(plan.status, DailyActionPlan.Status.FAILED)
        self.assertTrue(plan.error_message)

    def test_ready_plan_is_not_regenerated_by_task_retry(self):
        self.task("Anything")
        plan, _ = self.generate(plan_json({"task_id": f"task-{Task.objects.get().pk}"}))
        with patch(POST_PATCH) as post:
            generate_daily_plan(plan.pk)
        post.assert_not_called()

    def test_suggestions_are_saved_for_approval_not_as_tasks(self):
        a = self.task("Existing")
        before = Task.objects.count()
        plan, _ = self.generate(plan_json({"task_id": f"task-{a.pk}"},
                                          suggestions=[{"title": "Write refund policy", "priority": "high",
                                                        "reason": "Legal gap", "estimated_minutes": 40}]))
        self.assertEqual(Task.objects.count(), before)
        suggestion = plan.items.get(status=DailyActionItem.Status.SUGGESTION)
        self.assertEqual(suggestion.title, "Write refund policy")


class ItemActionTests(DailyTestCase):
    def setUp(self):
        super().setUp()
        self.item_task = self.task("Work item", priority="high")
        self.plan, _ = self.generate(plan_json({"task_id": f"task-{self.item_task.pk}", "reason": "Do it"}))
        self.item = self.plan.items.get(task=self.item_task)

    def act(self, item, action):
        return self.client.post(reverse("business:daily_plan_item_action", args=[self.execution.pk, item.pk]),
                                {"action": action}, follow=True)

    def test_done_completes_the_linked_task(self):
        self.act(self.item, "complete")
        self.item_task.refresh_from_db()
        self.item.refresh_from_db()
        self.assertEqual(self.item_task.status, Task.Status.COMPLETED)
        self.assertEqual(self.item.status, DailyActionItem.Status.COMPLETED)

    def test_done_is_refused_when_task_became_blocked(self):
        blocker = self.task("New blocker")
        add_dependency(self.item_task, blocker)
        response = self.act(self.item, "complete")
        self.item_task.refresh_from_db()
        self.assertNotEqual(self.item_task.status, Task.Status.COMPLETED)
        self.assertContains(response, "Finish the prerequisites first")

    def test_skip_and_move_leave_task_open(self):
        self.act(self.item, "skip")
        self.item.refresh_from_db()
        self.assertEqual(self.item.status, DailyActionItem.Status.SKIPPED)
        self.item_task.refresh_from_db()
        self.assertEqual(self.item_task.status, Task.Status.PENDING)

    def test_task_completed_elsewhere_counts_as_done(self):
        today = daily_plan.local_now(self.prefs).date()
        self.generate(plan_json({"task_id": f"task-{self.item_task.pk}", "reason": "Today"}), plan_date=today)
        change_status(self.item_task, Task.Status.COMPLETED)
        response = self.client.get(reverse("business:daily_plan", args=[self.execution.pk]))
        self.assertIn("Work item", [i.title for i in response.context["done_items"]])

    def test_accept_suggestion_creates_task_only_on_accept(self):
        plan, _ = self.generate(plan_json({"task_id": f"task-{self.item_task.pk}"},
                                          suggestions=[{"title": "Ask a lawyer", "priority": "medium"}]),
                                plan_date=datetime(2027, 1, 7).date())
        suggestion = plan.items.get(status=DailyActionItem.Status.SUGGESTION)
        self.assertFalse(Task.objects.filter(title="Ask a lawyer").exists())
        self.act(suggestion, "accept")
        created = Task.objects.get(title="Ask a lawyer")
        self.assertEqual(created.status, Task.Status.PENDING)
        self.assertTrue(created.ai_generated)

    def test_decline_suggestion(self):
        plan, _ = self.generate(plan_json({"task_id": f"task-{self.item_task.pk}"},
                                          suggestions=[{"title": "Unwanted"}]),
                                plan_date=datetime(2027, 1, 8).date())
        suggestion = plan.items.get(status=DailyActionItem.Status.SUGGESTION)
        self.act(suggestion, "decline")
        suggestion.refresh_from_db()
        self.assertEqual(suggestion.status, DailyActionItem.Status.DECLINED)
        self.assertFalse(Task.objects.filter(title="Unwanted").exists())

    def test_other_user_cannot_act_on_items(self):
        self.client.force_login(self.other)
        response = self.client.post(reverse("business:daily_plan_item_action", args=[self.execution.pk, self.item.pk]),
                                    {"action": "complete"})
        self.assertEqual(response.status_code, 404)
        self.item_task.refresh_from_db()
        self.assertEqual(self.item_task.status, Task.Status.PENDING)


class RefreshAndPreferenceTests(DailyTestCase):
    def test_refresh_limit_is_enforced(self):
        self.task("Something")
        settings_obj = PlatformSettings.load()
        settings_obj.daily_plan_refreshes_per_day = 1
        settings_obj.save()
        today = daily_plan.local_now(self.prefs).date()
        daily_plan.create_plan(self.execution, today, automatic=False)
        with patch("apps.business.tasks.generate_daily_plan.delay") as delay:
            response = self.client.post(reverse("business:daily_plan_generate", args=[self.execution.pk]), follow=True)
        delay.assert_not_called()
        self.assertContains(response, "used today")

    def test_scheduled_plans_do_not_use_up_refreshes(self):
        today = daily_plan.local_now(self.prefs).date()
        daily_plan.create_plan(self.execution, today, automatic=True)
        self.assertEqual(daily_plan.refreshes_today(self.execution, today), 0)

    def test_preferences_save(self):
        self.client.post(reverse("business:daily_plan_preferences", args=[self.execution.pk]), {
            "working_hours_per_day": "3.5", "working_days": ["1", "3", "5"], "timezone": "Europe/London",
            "generation_time": "07:30", "auto_generation_enabled": "on"})
        self.prefs.refresh_from_db()
        self.assertEqual(str(self.prefs.working_hours_per_day), "3.50")
        self.assertEqual(self.prefs.working_days, "135")
        self.assertEqual(self.prefs.timezone, "Europe/London")
        self.assertTrue(self.prefs.auto_generation_enabled)

    def test_invalid_timezone_is_refused(self):
        self.client.post(reverse("business:daily_plan_preferences", args=[self.execution.pk]), {
            "working_hours_per_day": "2", "working_days": ["1"], "timezone": "Mars/Olympus",
            "generation_time": "08:00"})
        self.prefs.refresh_from_db()
        self.assertEqual(self.prefs.timezone, "UTC")


class ScheduleTests(DailyTestCase):
    def enable_schedule(self, when=time(8, 0)):
        self.prefs.auto_generation_enabled = True
        self.prefs.generation_time = when
        self.prefs.save()

    def test_creates_one_automatic_plan_per_day(self):
        self.enable_schedule(time(0, 0))
        self.task("Something")
        now = datetime(2027, 1, 5, 9, 0, tzinfo=ZoneInfo("UTC"))
        self.assertEqual(len(daily_plan.due_plans(now)), 1)
        self.assertEqual(len(daily_plan.due_plans(now)), 0)

    def test_waits_for_generation_time(self):
        self.enable_schedule(time(10, 0))
        self.assertEqual(daily_plan.due_plans(datetime(2027, 1, 5, 9, 0, tzinfo=ZoneInfo("UTC"))), [])

    def test_flags_off_means_nothing_is_created(self):
        self.enable_schedule(time(0, 0))
        FeatureFlag.objects.filter(key="AUTOMATIC_DAILY_PLANS").update(is_enabled=False)
        self.assertEqual(daily_plan.due_plans(datetime(2027, 1, 5, 9, tzinfo=ZoneInfo("UTC"))), [])

    def test_non_working_day_is_skipped(self):
        self.enable_schedule(time(0, 0))
        self.prefs.working_days = "1"
        self.prefs.save()
        self.assertEqual(daily_plan.due_plans(datetime(2027, 1, 6, 9, tzinfo=ZoneInfo("UTC"))), [])

    def test_beat_task_generates_due_plans(self):
        self.enable_schedule(time(0, 0))
        self.task("Scheduled work")
        with patch(POST_PATCH, return_value=openai_ok(plan_json({"task_id": f"task-{Task.objects.get().pk}"}))), \
                patch("apps.business.tasks.generate_daily_plan.delay", side_effect=lambda pk: generate_daily_plan(pk)):
            with patch("apps.business.daily_plan.timezone.now",
                       return_value=datetime(2027, 1, 5, 9, tzinfo=ZoneInfo("UTC"))):
                self.assertEqual(generate_due_daily_plans(), 1)
        self.assertTrue(DailyActionPlan.objects.filter(is_automatic=True, status="ready").exists())


class PageAndAccessTests(DailyTestCase):
    def test_plan_page_shows_focus_and_items(self):
        a = self.task("Visible action")
        self.generate(plan_json({"task_id": f"task-{a.pk}", "reason": "Matters today."}),
                      plan_date=daily_plan.local_now(self.prefs).date())
        response = self.client.get(reverse("business:daily_plan", args=[self.execution.pk]))
        self.assertContains(response, "Visible action")
        self.assertContains(response, "Start with the overdue work.")

    def test_other_user_cannot_see_plan(self):
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(reverse("business:daily_plan", args=[self.execution.pk])).status_code, 404)

    def test_disabled_feature_is_404(self):
        FeatureFlag.objects.filter(key="DAILY_ACTION_PLAN").update(is_enabled=False)
        self.assertEqual(self.client.get(reverse("business:daily_plan", args=[self.execution.pk])).status_code, 404)

    def test_dashboard_links_to_plan(self):
        response = self.client.get(reverse("business:execution_workspace", args=[self.execution.pk]))
        self.assertContains(response, reverse("business:daily_plan", args=[self.execution.pk]))
