import json
from datetime import date, timedelta
from io import StringIO
from unittest.mock import patch

from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.ai_engine import features as F
from apps.ai_engine.models import AIFeatureConfiguration, AIModel, AIProvider
from apps.ai_engine.tests import FakeResponse, openai_ok
from apps.core.models import FeatureFlag

from . import progress
from .execution_logic import start_execution
from .models import (
    BusinessDepartment,
    Roadmap,
    RoadmapPhase,
    Task,
    TaskActivity,
    TaskDependency,
    TaskGenerationJob,
)
from .task_generation import store_tasks
from .task_rules import (
    ConfirmationRequired,
    TaskRuleError,
    add_dependency,
    approve_drafts,
    change_status,
    find_cycle,
    remove_dependency,
    would_create_cycle,
)
from .tasks import generate_phase_tasks

User = get_user_model()
PASSWORD = "Sturdy-Pass-2026"
POST_PATCH = "apps.ai_engine.providers.base.requests.post"
DELAY_PATCH = "apps.business.tasks.generate_phase_tasks.delay"

PHASE1_CONTENT = {
    "phase_overview": "Validate demand before building.",
    "objectives": ["Confirm demand"],
    "sections": [{"heading": "Demand", "content": "Interview parents.", "basis": "estimate"}],
    "actionable_recommendations": ["Interview 10 parents"],
    "estimated_costs": [],
    "estimated_timeline": "4 weeks",
    "priority": "high",
    "prerequisites": [],
    "expected_outcomes": [],
    "action_checklist": [],
    "risks": [],
    "sources": [],
}


def ai_tasks(*tasks):
    return json.dumps({"tasks": list(tasks)})


@override_settings(AI_RETRY_BACKOFF_SECONDS=0, FIELD_ENCRYPTION_KEY=Fernet.generate_key().decode(),
                   SITE_BASE_URL="http://testserver")
class TaskTestCase(TestCase):
    def setUp(self):
        call_command("seed_ai_defaults", stdout=StringIO())
        call_command("seed_business_lookups", stdout=StringIO())
        call_command("seed_phase2_defaults", stdout=StringIO())
        FeatureFlag.objects.filter(key__in=["TASK_MANAGEMENT", "TASK_DEPENDENCIES"]).update(is_enabled=True)
        provider = AIProvider(name="Test", provider_type="openai", base_url="https://api.example.test/v1")
        provider.set_api_key("sk-test-abcd")
        provider.save()
        model = AIModel.objects.create(provider=provider, display_name="M", api_model_id="m1")
        for feature in AIFeatureConfiguration.objects.filter(identifier__in=F.TASK_GENERATION_PHASES):
            feature.primary_model = model
            feature.retry_limit = 0
            feature.is_enabled = True
            feature.save()
        self.user = User.objects.create_user(email="owner@example.com", password=PASSWORD)
        self.other = User.objects.create_user(email="other@example.com", password=PASSWORD)
        self.client.force_login(self.user)
        self.roadmap = Roadmap.objects.create(
            owner=self.user, subject_key=f"user:{self.user.pk}", title="Tutor Connect",
            inputs={"industry": "Education", "country": "India", "budget": "Under INR 50,000",
                    "business_type": "Online", "business_description": "A tutor marketplace.",
                    "business_name": "Tutor Connect", "target_audience": "Parents"},
            status=Roadmap.Status.COMPLETED,
        )
        for number in range(1, 6):
            RoadmapPhase.objects.create(
                roadmap=self.roadmap, phase_number=number,
                status="succeeded" if number == 1 else "pending",
                content=PHASE1_CONTENT if number == 1 else None,
            )
        self.execution, _ = start_execution(self.roadmap, self.user)
        self.ops = self.execution.departments.get(name="Operations")
        self.finance = self.execution.departments.get(name="Finance")

    def make_task(self, title, status=Task.Status.PENDING, priority="medium", department=None, **extra):
        return Task.objects.create(execution=self.execution, title=title, status=status, priority=priority,
                                   department=department or self.ops, phase_number=1, **extra)

    def depend(self, task, prerequisite):
        return add_dependency(task, prerequisite)


class GenerationTests(TaskTestCase):
    def run_generation(self, body, phase=1):
        job = TaskGenerationJob.objects.create(execution=self.execution, phase_number=phase)
        with patch(POST_PATCH, return_value=openai_ok(body)):
            generate_phase_tasks(job.pk)
        job.refresh_from_db()
        return job

    def test_generation_creates_drafts_not_active_tasks(self):
        job = self.run_generation(ai_tasks({"ref": "register", "title": "Register the business",
                                            "department": "Finance", "priority": "high"}))
        self.assertEqual(job.status, TaskGenerationJob.Status.SUCCEEDED)
        self.assertEqual(job.created_count, 1)
        task = Task.objects.get(title="Register the business")
        self.assertEqual(task.status, Task.Status.DRAFT)
        self.assertTrue(task.ai_generated)
        self.assertEqual(task.department, self.finance)
        self.assertEqual(task.phase_number, 1)

    def test_unknown_department_falls_back_and_is_noted(self):
        self.run_generation(ai_tasks({"title": "Hire a designer", "department": "Interior Design"}))
        task = Task.objects.get(title="Hire a designer")
        self.assertIn("Interior Design", task.description)
        self.assertIn("review", task.description)
        self.assertIsNotNone(task.department)

    def test_prerequisites_within_response_become_dependencies(self):
        self.run_generation(ai_tasks(
            {"ref": "a", "title": "Validate demand"},
            {"ref": "b", "title": "Build prototype", "prerequisites": ["a"]},
        ))
        b = Task.objects.get(title="Build prototype")
        self.assertEqual(list(b.dependencies.values_list("prerequisite__title", flat=True)), ["Validate demand"])

    def test_unknown_prerequisite_is_noted_not_linked(self):
        self.run_generation(ai_tasks({"ref": "x", "title": "Pilot", "prerequisites": ["does-not-exist"]}))
        task = Task.objects.get(title="Pilot")
        self.assertFalse(task.dependencies.exists())
        self.assertIn("does-not-exist", task.notes)

    def test_duplicate_titles_are_skipped_on_rerun(self):
        self.run_generation(ai_tasks({"title": "Interview parents"}))
        job = self.run_generation(ai_tasks({"title": "interview parents"}, {"title": "Write survey"}))
        self.assertEqual(job.created_count, 1)
        self.assertEqual(job.skipped_count, 1)
        self.assertEqual(Task.objects.filter(title__iexact="Interview parents").count(), 1)

    def test_completed_tasks_survive_regeneration(self):
        done = self.make_task("Old finished work", status=Task.Status.COMPLETED)
        self.run_generation(ai_tasks({"title": "New follow-up"}))
        done.refresh_from_db()
        self.assertEqual(done.status, Task.Status.COMPLETED)

    def test_phase_without_roadmap_content_fails_cleanly(self):
        job = TaskGenerationJob.objects.create(execution=self.execution, phase_number=2)
        generate_phase_tasks(job.pk)
        job.refresh_from_db()
        self.assertEqual(job.status, TaskGenerationJob.Status.FAILED)
        self.assertIn("not ready", job.error_message)

    def test_invalid_ai_response_fails_the_job_without_tasks(self):
        job = TaskGenerationJob.objects.create(execution=self.execution, phase_number=1)
        with patch(POST_PATCH, return_value=FakeResponse(500, {})):
            generate_phase_tasks(job.pk)
        job.refresh_from_db()
        self.assertEqual(job.status, TaskGenerationJob.Status.FAILED)
        self.assertFalse(Task.objects.filter(execution=self.execution).exists())

    def test_generation_button_does_not_queue_twice(self):
        url = reverse("business:generate_tasks", args=[self.execution.pk, 1])
        with patch(DELAY_PATCH) as delay:
            self.client.post(url)
            self.client.post(url)
        self.assertEqual(delay.call_count, 1)
        self.assertEqual(TaskGenerationJob.objects.count(), 1)

    def test_generation_for_unfinished_roadmap_phase_is_refused(self):
        with patch(DELAY_PATCH) as delay:
            self.client.post(reverse("business:generate_tasks", args=[self.execution.pk, 3]))
        delay.assert_not_called()


class ApprovalAndBlockingTests(TaskTestCase):
    def test_approve_drafts_activates_them(self):
        draft = self.make_task("Draft one", status=Task.Status.DRAFT)
        approve_drafts([draft])
        draft.refresh_from_db()
        self.assertEqual(draft.status, Task.Status.PENDING)

    def test_dependent_task_is_blocked_until_prerequisite_done(self):
        first = self.make_task("Verify identity")
        second = self.make_task("Activate payments")
        self.depend(second, first)
        second.refresh_from_db()
        self.assertEqual(second.status, Task.Status.BLOCKED)
        self.assertIn("Verify identity", second.blocked_reason)
        change_status(first, Task.Status.COMPLETED)
        second.refresh_from_db()
        self.assertEqual(second.status, Task.Status.PENDING)
        self.assertEqual(second.blocked_reason, "")

    def test_cannot_complete_a_blocked_task(self):
        first = self.make_task("First")
        second = self.make_task("Second")
        self.depend(second, first)
        with self.assertRaises(TaskRuleError):
            change_status(second, Task.Status.COMPLETED)

    def test_reopening_prerequisite_reblocks_waiting_tasks(self):
        first = self.make_task("First", status=Task.Status.COMPLETED)
        waiting = self.make_task("Waiting")
        self.depend(waiting, first)
        waiting.refresh_from_db()
        self.assertEqual(waiting.status, Task.Status.PENDING)
        change_status(first, Task.Status.PENDING)
        waiting.refresh_from_db()
        self.assertEqual(waiting.status, Task.Status.BLOCKED)

    def test_completed_work_is_not_reset_by_dependencies(self):
        first = self.make_task("First")
        finished = self.make_task("Finished", status=Task.Status.COMPLETED)
        self.depend(finished, first)
        finished.refresh_from_db()
        self.assertEqual(finished.status, Task.Status.COMPLETED)

    def test_not_applicable_prerequisite_does_not_block(self):
        first = self.make_task("Skip me")
        second = self.make_task("Continue")
        self.depend(second, first)
        change_status(first, Task.Status.NOT_APPLICABLE)
        second.refresh_from_db()
        self.assertEqual(second.status, Task.Status.PENDING)

    def test_invalid_transition_is_refused(self):
        task = self.make_task("Done already", status=Task.Status.COMPLETED)
        with self.assertRaises(TaskRuleError):
            change_status(task, Task.Status.BLOCKED)

    def test_completing_sets_timestamp_and_progress(self):
        task = self.make_task("Finish me")
        change_status(task, Task.Status.COMPLETED)
        task.refresh_from_db()
        self.assertIsNotNone(task.completed_at)
        self.assertEqual(task.progress_percent, 100)


class DependencyRuleTests(TaskTestCase):
    def test_self_dependency_is_rejected(self):
        task = self.make_task("Solo")
        with self.assertRaises(TaskRuleError):
            self.depend(task, task)

    def test_direct_cycle_is_rejected(self):
        a, b = self.make_task("A"), self.make_task("B")
        self.depend(a, b)
        with self.assertRaises(TaskRuleError) as ctx:
            self.depend(b, a)
        self.assertIn("loop", str(ctx.exception))

    def test_longer_cycle_is_rejected(self):
        a, b, c = self.make_task("A"), self.make_task("B"), self.make_task("C")
        self.depend(a, b)
        self.depend(b, c)
        with self.assertRaises(TaskRuleError):
            self.depend(c, a)

    def test_duplicate_dependency_is_rejected(self):
        a, b = self.make_task("A"), self.make_task("B")
        self.depend(a, b)
        with self.assertRaises(TaskRuleError):
            self.depend(a, b)

    def test_cross_business_dependency_is_rejected(self):
        other_roadmap = Roadmap.objects.create(owner=self.user, subject_key=f"user:{self.user.pk}", title="Second",
                                               inputs={}, status=Roadmap.Status.COMPLETED)
        other_execution, _ = start_execution(other_roadmap, self.user)
        foreign = Task.objects.create(execution=other_execution, title="Elsewhere",
                                      department=other_execution.departments.first())
        local = self.make_task("Local")
        with self.assertRaises(TaskRuleError):
            self.depend(local, foreign)

    def test_removing_mandatory_dependency_needs_confirmation(self):
        a, b = self.make_task("A"), self.make_task("B")
        dep = self.depend(b, a)
        with self.assertRaises(ConfirmationRequired):
            remove_dependency(dep, confirmed=False)
        remove_dependency(dep, confirmed=True)
        self.assertFalse(TaskDependency.objects.filter(pk=dep.pk).exists())

    def test_dependency_changes_are_logged(self):
        a, b = self.make_task("A"), self.make_task("B")
        self.depend(b, a)
        self.assertTrue(TaskActivity.objects.filter(action="dependency_added").exists())

    def test_pure_cycle_detection(self):
        self.assertIsNone(find_cycle({1: {2}, 2: {3}, 3: set()}))
        cycle = find_cycle({1: {2}, 2: {3}, 3: {1}})
        self.assertIsNotNone(cycle)
        self.assertEqual(cycle[0], cycle[-1])
        self.assertTrue(would_create_cycle({1: {2}}, 2, 1))
        self.assertFalse(would_create_cycle({1: {2}}, 3, 1))


class ProgressTests(TaskTestCase):
    def test_readiness_uses_priority_weights(self):
        self.make_task("High done", status=Task.Status.COMPLETED, priority="high")   # weight 3
        self.make_task("Low open", priority="low")                                  # weight 1
        self.assertEqual(progress.readiness(self.execution), 75)

    def test_no_applicable_tasks_is_not_started(self):
        self.assertIsNone(progress.readiness(self.execution))

    def test_drafts_and_not_applicable_are_excluded(self):
        self.make_task("Draft", status=Task.Status.DRAFT, priority="critical")
        self.make_task("Skipped", status=Task.Status.NOT_APPLICABLE)
        self.make_task("Done", status=Task.Status.COMPLETED)
        self.assertEqual(progress.readiness(self.execution), 100)

    def test_archived_tasks_are_excluded(self):
        self.make_task("Archived", archived=True, priority="critical")
        self.make_task("Done", status=Task.Status.COMPLETED)
        self.assertEqual(progress.readiness(self.execution), 100)

    def test_phase_progress_status(self):
        self.make_task("Phase one work", status=Task.Status.COMPLETED)
        rows = {r["number"]: r for r in progress.phase_progress(self.execution)}
        self.assertEqual(rows[1]["status"], "completed")
        self.assertEqual(rows[2]["status"], "not_started")

    def test_department_progress(self):
        self.make_task("Finance task", status=Task.Status.COMPLETED, department=self.finance)
        self.make_task("Ops task", department=self.ops)
        rows = {r["department"].name: r for r in progress.department_progress(self.execution)}
        self.assertEqual(rows["Finance"]["percent"], 100)
        self.assertEqual(rows["Operations"]["percent"], 0)


class TaskPageTests(TaskTestCase):
    def test_create_and_edit_task(self):
        response = self.client.post(reverse("business:task_create", args=[self.execution.pk]),
                                    {"title": "Open bank account", "priority": "high", "phase_number": "3"})
        task = Task.objects.get(title="Open bank account")
        self.assertRedirects(response, reverse("business:task_detail", args=[self.execution.pk, task.pk]))
        self.assertEqual(task.priority, "high")

    def test_editing_ai_task_marks_it_user_edited(self):
        task = self.make_task("AI task", ai_generated=True)
        self.client.post(reverse("business:task_update", args=[self.execution.pk, task.pk]),
                         {"title": "AI task renamed", "priority": "low", "version": task.version})
        task.refresh_from_db()
        self.assertTrue(task.user_edited)
        self.assertEqual(task.title, "AI task renamed")

    def test_stale_edit_is_refused(self):
        task = self.make_task("Shared")
        self.client.post(reverse("business:task_update", args=[self.execution.pk, task.pk]),
                         {"title": "First save", "priority": "medium", "version": task.version})
        self.client.post(reverse("business:task_update", args=[self.execution.pk, task.pk]),
                         {"title": "Stale save", "priority": "medium", "version": task.version})
        task.refresh_from_db()
        self.assertEqual(task.title, "First save")

    def test_due_before_start_is_refused(self):
        response = self.client.post(reverse("business:task_create", args=[self.execution.pk]),
                                    {"title": "Bad dates", "priority": "medium",
                                     "start_date": "2027-02-10", "due_date": "2027-02-01"}, follow=True)
        self.assertContains(response, "cannot be before the start date")
        self.assertFalse(Task.objects.filter(title="Bad dates").exists())

    def test_note_is_appended_with_timestamp(self):
        task = self.make_task("Noted")
        self.client.post(reverse("business:task_note", args=[self.execution.pk, task.pk]), {"note": "Called the bank"})
        task.refresh_from_db()
        self.assertIn("Called the bank", task.notes)

    def test_archive_removes_from_active_list(self):
        task = self.make_task("To archive")
        self.client.post(reverse("business:task_archive", args=[self.execution.pk, task.pk]), {"action": "archive"})
        response = self.client.get(reverse("business:tasks", args=[self.execution.pk]))
        self.assertNotContains(response, "To archive")
        archived = self.client.get(reverse("business:tasks", args=[self.execution.pk]) + "?archived=1")
        self.assertContains(archived, "To archive")

    def test_list_filters_and_kanban_render(self):
        self.make_task("Urgent launch step", priority="critical")
        self.make_task("Routine check", priority="low")
        url = reverse("business:tasks", args=[self.execution.pk])
        self.assertContains(self.client.get(url + "?priority=critical"), "Urgent launch step")
        self.assertNotContains(self.client.get(url + "?priority=critical"), "Routine check")
        board = self.client.get(url + "?view=kanban")
        self.assertEqual(board.status_code, 200)
        self.assertContains(board, "Routine check")

    def test_list_paginates(self):
        for i in range(30):
            self.make_task(f"Task {i:02d}")
        response = self.client.get(reverse("business:tasks", args=[self.execution.pk]))
        self.assertEqual(len(response.context["page"].object_list), 25)
        self.assertEqual(response.context["page"].paginator.num_pages, 2)

    def test_draft_can_be_rejected_and_approved(self):
        draft = self.make_task("Maybe", status=Task.Status.DRAFT)
        keep = self.make_task("Keep", status=Task.Status.DRAFT)
        self.client.post(reverse("business:drafts_reject", args=[self.execution.pk, draft.pk]))
        self.assertFalse(Task.objects.filter(pk=draft.pk).exists())
        self.client.post(reverse("business:drafts_approve", args=[self.execution.pk]), {"task": [keep.pk]})
        keep.refresh_from_db()
        self.assertEqual(keep.status, Task.Status.PENDING)

    def test_dependency_from_other_business_is_404(self):
        local = self.make_task("Local")
        other_roadmap = Roadmap.objects.create(owner=self.user, subject_key=f"user:{self.user.pk}", title="Other",
                                               inputs={}, status=Roadmap.Status.COMPLETED)
        other_execution, _ = start_execution(other_roadmap, self.user)
        foreign = Task.objects.create(execution=other_execution, title="Foreign",
                                      department=other_execution.departments.first())
        response = self.client.post(reverse("business:dependency_add", args=[self.execution.pk, local.pk]),
                                    {"prerequisite": foreign.pk, "kind": "mandatory"})
        self.assertEqual(response.status_code, 404)


class IsolationAndFlagTests(TaskTestCase):
    def test_other_user_cannot_open_tasks(self):
        task = self.make_task("Private")
        self.client.force_login(self.other)
        urls = [
            reverse("business:tasks", args=[self.execution.pk]),
            reverse("business:task_detail", args=[self.execution.pk, task.pk]),
            reverse("business:task_drafts", args=[self.execution.pk]),
        ]
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 404, url)
        self.assertEqual(self.client.post(reverse("business:task_status", args=[self.execution.pk, task.pk]),
                                          {"status": "completed"}).status_code, 404)

    def test_disabled_task_feature_is_404(self):
        FeatureFlag.objects.filter(key="TASK_MANAGEMENT").update(is_enabled=False)
        self.assertEqual(self.client.get(reverse("business:tasks", args=[self.execution.pk])).status_code, 404)

    def test_disabled_dependency_feature_blocks_dependency_changes(self):
        a, b = self.make_task("A"), self.make_task("B")
        FeatureFlag.objects.filter(key="TASK_DEPENDENCIES").update(is_enabled=False)
        response = self.client.post(reverse("business:dependency_add", args=[self.execution.pk, b.pk]),
                                    {"prerequisite": a.pk, "kind": "mandatory"})
        self.assertEqual(response.status_code, 404)
        self.assertFalse(TaskDependency.objects.exists())

    def test_admin_task_pages_are_superuser_only(self):
        superuser = User.objects.create_superuser(email="root2@example.com", password=PASSWORD)
        self.make_task("Admin visible")
        self.client.force_login(superuser)
        self.assertEqual(self.client.get(reverse("admin:business_task_changelist")).status_code, 200)
        staff = User.objects.create_user(email="staff3@example.com", password=PASSWORD, is_staff=True)
        self.client.force_login(staff)
        self.assertEqual(self.client.get(reverse("admin:business_task_changelist")).status_code, 403)
