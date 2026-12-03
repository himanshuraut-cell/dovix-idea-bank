from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from apps.ai_engine.models import AIGenerationJob
from apps.ai_engine.services.generation import FeatureUnavailable
from apps.core.models import FeatureFlag

from . import virtual_departments as service
from .execution_logic import start_execution
from .models import (
    DepartmentMessage,
    DepartmentWork,
    Roadmap,
    RoadmapPhase,
    Task,
    TaskActivity,
    VirtualDepartment,
)
from .virtual_departments import DepartmentProblem

User = get_user_model()
PASSWORD = "Sturdy-Pass-2026"
RUN_PATCH = "apps.business.virtual_departments.run_feature"

CHAT_RESULT = {
    "reply": "Start with the cheapest channel and measure it.",
    "recommended_tasks": [
        {"title": "List three channels", "description": "Compare their costs.", "priority": "HIGH"},
        {"title": "", "description": "No title, so it is dropped."},
    ],
}
REPORT_RESULT = {
    "summary": "Drafted the outline.",
    "deliverables": [{"title": "Outline", "content": "1. Goal"}, {"title": "", "content": "dropped"}],
    "criteria_check": [
        {"criterion": "Outline written", "status": "MET", "evidence": "see outline"},
        {"criterion": "Budget approved", "status": "maybe"},
    ],
    "open_questions": ["Which city?"],
    "next_actions": ["Review the outline"],
    "confidence": "High",
}




class VirtualDepartmentTests(TestCase):
    def setUp(self):
        call_command("seed_phase3_defaults", stdout=StringIO())
        call_command("seed_business_lookups", stdout=StringIO())
        call_command("seed_phase2_defaults", stdout=StringIO())
        FeatureFlag.objects.filter(key="VIRTUAL_DEPARTMENTS").update(is_enabled=True)
        self.user = User.objects.create_user(email="depts@example.com", password=PASSWORD)
        self.other = User.objects.create_user(email="depts2@example.com", password=PASSWORD)
        self.client.force_login(self.user)
        roadmap = Roadmap.objects.create(owner=self.user, subject_key=f"user:{self.user.pk}", title="Tutor Connect",
                                         inputs={"industry": "Education", "business_description": "Tutors."},
                                         status=Roadmap.Status.COMPLETED)
        for n in range(1, 6):
            RoadmapPhase.objects.create(roadmap=roadmap, phase_number=n, status="pending")
        self.execution, _ = start_execution(roadmap, self.user)
        self.task = Task.objects.create(
            execution=self.execution, title="Write the plan", status=Task.Status.PENDING,
            description="A one-page plan.", completion_criteria="Outline written\nBudget approved")
        self.cfo = VirtualDepartment.objects.get(key="cfo")

    def ok(self, result):
        """A real, finished AI job record, so foreign keys accept it."""
        return AIGenerationJob.objects.create(
            feature_identifier="VIRTUAL_DEPARTMENT_CHAT", subject_key=f"user:{self.user.pk}",
            input_hash="0" * 64, status=AIGenerationJob.Status.SUCCEEDED, result=result)

    def test_six_departments_are_seeded(self):
        self.assertEqual(set(VirtualDepartment.objects.values_list("key", flat=True)),
                         {"ceo", "cto", "cfo", "cmo", "legal", "sales"})

    def test_context_contains_only_sections_the_department_may_read(self):
        self.cfo.context_sections = ["financials"]
        self.cfo.save()
        context = service.business_context(self.execution, self.cfo)
        self.assertIn("Financial summary", context)
        self.assertNotIn("Roadmap:", context)
        self.assertNotIn("Pending tasks", context)

    def test_chat_saves_both_messages_and_cleans_recommendations(self):
        conversation = service.conversation_for(self.execution, self.cfo)
        with patch(RUN_PATCH, return_value=self.ok(CHAT_RESULT)):
            message = service.ask(conversation, "What should I budget first?")
        self.assertEqual(conversation.messages.count(), 2)
        self.assertEqual(message.role, DepartmentMessage.Role.ASSISTANT)
        self.assertEqual(len(message.recommended_tasks), 1)
        self.assertEqual(message.recommended_tasks[0]["priority"], "high")

    def test_failed_ai_call_saves_nothing(self):
        conversation = service.conversation_for(self.execution, self.cfo)
        with patch(RUN_PATCH, side_effect=FeatureUnavailable("AI is turned off.")):
            with self.assertRaisesMessage(DepartmentProblem, "AI is turned off."):
                service.ask(conversation, "Hello?")
        self.assertFalse(DepartmentMessage.objects.exists())

    def test_approving_a_recommendation_creates_one_pending_task(self):
        conversation = service.conversation_for(self.execution, self.cfo)
        with patch(RUN_PATCH, return_value=self.ok(CHAT_RESULT)):
            message = service.ask(conversation, "Ideas?")
        task = service.approve_recommendation(message, 0, self.user)
        self.assertEqual(task.status, Task.Status.PENDING)
        self.assertTrue(task.ai_generated)
        self.assertEqual(task.source_section, "AI CFO recommendation")
        self.assertTrue(TaskActivity.objects.filter(task=task, action="task_created").exists())
        message.refresh_from_db()
        self.assertEqual(message.recommended_tasks[0]["task_id"], task.pk)
        with self.assertRaises(DepartmentProblem):
            service.approve_recommendation(message, 0, self.user)

    def test_chat_page_and_message_post(self):
        url = reverse("business:ai_department_message", args=[self.execution.pk, "cfo"])
        with patch(RUN_PATCH, return_value=self.ok(CHAT_RESULT)):
            response = self.client.post(url, {"message": "Ideas?"})
        self.assertEqual(response.status_code, 302)
        page = self.client.get(reverse("business:ai_department_chat", args=[self.execution.pk, "cfo"]))
        self.assertContains(page, "Start with the cheapest channel")
        self.assertContains(page, "Approve and create task")

    def test_disabled_flag_and_other_users_are_refused(self):
        url = reverse("business:ai_department_chat", args=[self.execution.pk, "cfo"])
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_login(self.user)
        FeatureFlag.objects.filter(key="VIRTUAL_DEPARTMENTS").update(is_enabled=False)
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_task_work_writes_a_report_and_leaves_the_task_open(self):
        with patch(RUN_PATCH, return_value=self.ok(REPORT_RESULT)):
            response = self.client.post(
                reverse("business:task_department_work", args=[self.execution.pk, self.task.pk]),
                {"department": "cfo", "note": "Keep it short."})
        self.assertEqual(response.status_code, 302)
        work = DepartmentWork.objects.get()
        self.assertEqual(work.report["summary"], "Drafted the outline.")
        self.assertEqual(work.report["criteria_check"][0]["status"], "met")
        self.assertEqual(work.report["criteria_check"][1]["status"], "unknown")
        self.assertEqual(work.report["confidence"], "high")
        self.assertEqual(len(work.report["deliverables"]), 1)
        self.task.refresh_from_db()
        self.assertEqual(self.task.status, Task.Status.PENDING)

    def test_completed_task_is_not_worked_on_again(self):
        self.task.status = Task.Status.COMPLETED
        self.task.save()
        with patch(RUN_PATCH, return_value=self.ok(REPORT_RESULT)):
            with self.assertRaisesMessage(DepartmentProblem, "already completed"):
                service.work_on_task(self.execution, self.task, self.cfo, "", self.user)

    def test_report_page_shows_result_and_marking_complete_uses_task_rules(self):
        self.task.status = Task.Status.IN_PROGRESS
        self.task.save()
        with patch(RUN_PATCH, return_value=self.ok(REPORT_RESULT)):
            service.work_on_task(self.execution, self.task, self.cfo, "", self.user)
        page = self.client.get(reverse("business:department_reports", args=[self.execution.pk]))
        self.assertContains(page, "Drafted the outline.")
        self.assertContains(page, "Still needed from you")
        self.client.post(reverse("business:task_status", args=[self.execution.pk, self.task.pk]),
                         {"status": "completed"})
        self.task.refresh_from_db()
        self.assertEqual(self.task.status, Task.Status.COMPLETED)

    def test_other_user_cannot_request_work(self):
        self.client.force_login(self.other)
        response = self.client.post(
            reverse("business:task_department_work", args=[self.execution.pk, self.task.pk]),
            {"department": "cfo"})
        self.assertEqual(response.status_code, 404)
        self.assertFalse(DepartmentWork.objects.exists())
        self.assertFalse(DepartmentMessage.objects.exists())
