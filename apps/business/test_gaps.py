import json
from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.ai_engine import features as F
from apps.ai_engine.models import AIFeatureConfiguration, AIModel, AIProvider
from apps.ai_engine.tests import FakeResponse, openai_ok
from apps.core.models import FeatureFlag

from . import gap_service
from .execution_logic import start_execution
from .models import (
    BusinessAudit,
    BusinessExecution,
    BusinessGap,
    BusinessGapActivity,
    GapCategory,
    GapTaskLink,
    Roadmap,
    RoadmapPhase,
    Task,
)
from .task_rules import change_status
from .tasks import run_business_audit, run_due_audits

User = get_user_model()
PASSWORD = "Sturdy-Pass-2026"
POST_PATCH = "apps.ai_engine.providers.base.requests.post"
DELAY_PATCH = "apps.business.gap_views.run_business_audit.delay"


def gaps_json(*gaps):
    return json.dumps({"gaps": list(gaps)})


def gap(title, category="legal_compliance", severity="high", evidence="No privacy policy found in the plan.",
        confidence="confirmed", **extra):
    data = {"title": title, "category": category, "severity": severity, "evidence": evidence,
            "confidence": confidence, "description": f"{title} is missing.", "recommended_solution": "Write one.",
            "suggested_task_title": f"Write: {title}", "related_phase": 3}
    data.update(extra)
    return data


@override_settings(AI_RETRY_BACKOFF_SECONDS=0, FIELD_ENCRYPTION_KEY=Fernet.generate_key().decode(),
                   SITE_BASE_URL="http://testserver")
class GapTestCase(TestCase):
    def setUp(self):
        call_command("seed_ai_defaults", stdout=StringIO())
        call_command("seed_phase2_defaults", stdout=StringIO())
        call_command("seed_business_lookups", stdout=StringIO())
        FeatureFlag.objects.filter(key__in=["BUSINESS_GAP_DETECTION", "TASK_MANAGEMENT"]).update(is_enabled=True)
        provider = AIProvider(name="Test", provider_type="openai", base_url="https://api.example.test/v1")
        provider.set_api_key("sk-test-abcd")
        provider.save()
        model = AIModel.objects.create(provider=provider, display_name="M", api_model_id="m1")
        feature = AIFeatureConfiguration.objects.get(identifier=F.BUSINESS_GAP_DETECTION)
        feature.primary_model = model
        feature.retry_limit = 0
        feature.is_enabled = True
        feature.save()
        self.user = User.objects.create_user(email="gapper@example.com", password=PASSWORD)
        self.other = User.objects.create_user(email="gapper2@example.com", password=PASSWORD)
        self.client.force_login(self.user)
        self.execution = self.make_business(self.user, "Tutor Connect")

    def make_business(self, owner, title):
        roadmap = Roadmap.objects.create(owner=owner, subject_key=f"user:{owner.pk}", title=title,
                                         inputs={"industry": "Education", "business_description": "Tutors."},
                                         status=Roadmap.Status.COMPLETED)
        for n in range(1, 6):
            RoadmapPhase.objects.create(roadmap=roadmap, phase_number=n, status="pending")
        execution, _ = start_execution(roadmap, owner)
        return execution

    def audit(self, body, execution=None):
        execution = execution or self.execution
        audit = BusinessAudit.objects.create(execution=execution, trigger="manual")
        with patch(POST_PATCH, return_value=openai_ok(body)):
            run_business_audit(audit.pk)
        audit.refresh_from_db()
        return audit


class AuditRunTests(GapTestCase):
    def test_audit_saves_gaps_with_status_from_evidence(self):
        audit = self.audit(gaps_json(gap("No privacy policy"),
                                     gap("No pricing", category="financial_planning", evidence="")))
        self.assertEqual(audit.status, BusinessAudit.Status.SUCCEEDED)
        self.assertEqual(audit.new_count, 2)
        self.assertEqual(BusinessGap.objects.get(title="No privacy policy").status, BusinessGap.Status.OPEN)
        self.assertEqual(BusinessGap.objects.get(title="No pricing").status,
                         BusinessGap.Status.REQUIRES_VERIFICATION)

    def test_unknown_category_and_bad_values_are_normalised(self):
        self.audit(gaps_json(gap("Odd one", category="space travel", severity="apocalyptic", related_phase="nine")))
        g = BusinessGap.objects.get(title="Odd one")
        self.assertEqual(g.category.key, "other")
        self.assertEqual(g.severity, "medium")
        self.assertIsNone(g.phase_number)

    def test_missing_or_bad_json_fails_audit_without_gaps(self):
        audit = BusinessAudit.objects.create(execution=self.execution, trigger="manual")
        with patch(POST_PATCH, return_value=FakeResponse(500, {})):
            run_business_audit(audit.pk)
        audit.refresh_from_db()
        self.assertEqual(audit.status, BusinessAudit.Status.FAILED)
        self.assertFalse(BusinessGap.objects.exists())

    def test_gap_key_ignores_case_and_punctuation(self):
        self.assertEqual(gap_service.gap_key("legal_compliance", "No privacy policy!"),
                         gap_service.gap_key("legal_compliance", "no  privacy policy"))


class DuplicatePreventionTests(GapTestCase):
    def test_repeat_audit_does_not_duplicate_and_keeps_user_decisions(self):
        self.audit(gaps_json(gap("No privacy policy")))
        g = BusinessGap.objects.get()
        gap_service.add_note(g, "Asked the lawyer", self.user)
        gap_service.set_status(g, BusinessGap.Status.IN_PROGRESS, self.user)
        second = self.audit(gaps_json(gap("No privacy policy", severity="critical")))
        self.assertEqual(BusinessGap.objects.count(), 1)
        g.refresh_from_db()
        self.assertEqual(g.status, BusinessGap.Status.IN_PROGRESS)
        self.assertIn("Asked the lawyer", g.user_notes)
        self.assertEqual(g.severity, "critical")
        self.assertEqual(second.updated_count, 1)
        self.assertEqual(second.new_count, 0)

    def test_dismissed_gap_stays_dismissed_without_new_evidence(self):
        self.audit(gaps_json(gap("No privacy policy", evidence="Plan says nothing about privacy.")))
        g = BusinessGap.objects.get()
        gap_service.set_status(g, BusinessGap.Status.DISMISSED, self.user, reason="Not needed for us")
        self.audit(gaps_json(gap("No privacy policy", evidence="Plan says nothing about privacy.")))
        g.refresh_from_db()
        self.assertEqual(g.status, BusinessGap.Status.DISMISSED)

    def test_dismissed_gap_returns_with_new_evidence(self):
        self.audit(gaps_json(gap("No privacy policy", evidence="Old evidence.")))
        g = BusinessGap.objects.get()
        gap_service.set_status(g, BusinessGap.Status.DISMISSED, self.user, reason="Later")
        audit = self.audit(gaps_json(gap("No privacy policy", evidence="Different new evidence.")))
        g.refresh_from_db()
        self.assertEqual(g.status, BusinessGap.Status.OPEN)
        self.assertEqual(audit.reopened_count, 1)

    def test_resolved_gap_is_not_reopened_by_repeat_audit(self):
        self.audit(gaps_json(gap("No terms")))
        g = BusinessGap.objects.get()
        gap_service.set_status(g, BusinessGap.Status.RESOLVED, self.user)
        self.audit(gaps_json(gap("No terms")))
        g.refresh_from_db()
        self.assertEqual(g.status, BusinessGap.Status.RESOLVED)

    def test_gaps_missing_from_a_new_audit_are_kept(self):
        self.audit(gaps_json(gap("First gap"), gap("Second gap")))
        self.audit(gaps_json(gap("First gap")))
        self.assertEqual(BusinessGap.objects.count(), 2)


class ConversionAndReviewTests(GapTestCase):
    def setUp(self):
        super().setUp()
        self.audit(gaps_json(gap("Missing refund policy", severity="critical", related_phase=3)))
        self.gap = BusinessGap.objects.get()

    def test_convert_to_task_creates_linked_task_once(self):
        task, created = gap_service.convert_to_task(self.gap, self.user)
        again, created_again = gap_service.convert_to_task(self.gap, self.user)
        self.assertTrue(created)
        self.assertFalse(created_again)
        self.assertEqual(task.pk, again.pk)
        self.assertEqual(task.priority, "critical")
        self.assertEqual(task.phase_number, 3)
        self.assertFalse(task.ai_generated)
        self.assertEqual(GapTaskLink.objects.filter(gap=self.gap).count(), 1)

    def test_linked_task_completion_flags_gap_for_review_only(self):
        task, _ = gap_service.convert_to_task(self.gap)
        change_status(task, Task.Status.COMPLETED)
        self.gap.refresh_from_db()
        self.assertTrue(self.gap.needs_review)
        self.assertEqual(self.gap.status, BusinessGap.Status.OPEN)

    def test_resolving_clears_review_flag(self):
        task, _ = gap_service.convert_to_task(self.gap)
        change_status(task, Task.Status.COMPLETED)
        gap_service.set_status(self.gap, BusinessGap.Status.RESOLVED, self.user)
        self.gap.refresh_from_db()
        self.assertFalse(self.gap.needs_review)

    def test_link_existing_task_from_same_business_only(self):
        mine = Task.objects.create(execution=self.execution, title="Mine")
        gap_service.link_task(self.gap, mine)
        self.assertTrue(GapTaskLink.objects.filter(gap=self.gap, task=mine).exists())
        other_roadmap = Roadmap.objects.create(owner=self.user, subject_key=f"user:{self.user.pk}", title="Other",
                                               inputs={}, status=Roadmap.Status.COMPLETED)
        other_execution = self.make_business(self.user, "Other business")
        foreign = Task.objects.create(execution=other_execution, title="Foreign")
        with self.assertRaises(gap_service.AuditProblem):
            gap_service.link_task(self.gap, foreign)

    def test_dismiss_requires_reason(self):
        with self.assertRaises(gap_service.AuditProblem):
            gap_service.set_status(self.gap, BusinessGap.Status.DISMISSED, self.user, reason="  ")

    def test_notes_are_timestamped_and_logged(self):
        gap_service.add_note(self.gap, "Call the lawyer on Monday", self.user)
        self.gap.refresh_from_db()
        self.assertIn("Call the lawyer on Monday", self.gap.user_notes)
        self.assertTrue(BusinessGapActivity.objects.filter(gap=self.gap, action="note_added").exists())


class ScheduleTests(GapTestCase):
    def enable(self):
        FeatureFlag.objects.filter(key="AUTOMATIC_BUSINESS_AUDITS").update(is_enabled=True)
        self.execution.audit_frequency_days = 7
        self.execution.save()

    def test_schedule_does_nothing_when_flag_off(self):
        self.execution.audit_frequency_days = 7
        self.execution.save()
        self.assertEqual(gap_service.schedule_due_audits(), [])

    def test_due_business_with_changes_is_queued(self):
        self.enable()
        self.assertEqual(len(gap_service.schedule_due_audits()), 1)

    def test_unchanged_business_is_not_audited_again(self):
        self.enable()
        audit = self.audit(gaps_json(gap("Known")))
        audit.finished_at = timezone.now() - timedelta(days=8)
        audit.save(update_fields=["finished_at"])
        self.assertEqual(gap_service.schedule_due_audits(), [])

    def test_recent_audit_blocks_scheduled_run(self):
        self.enable()
        self.audit(gaps_json(gap("Recent")))
        self.execution.roadmap.save()
        self.assertEqual(gap_service.schedule_due_audits(), [])

    def test_no_duplicate_queue_while_one_is_pending(self):
        self.enable()
        BusinessAudit.objects.create(execution=self.execution, status=BusinessAudit.Status.QUEUED)
        self.assertEqual(gap_service.schedule_due_audits(), [])

    def test_beat_task_queues_and_runs_due_audits(self):
        self.enable()
        with patch(POST_PATCH, return_value=openai_ok(gaps_json(gap("Scheduled gap")))), \
                patch("apps.business.tasks.run_business_audit.delay",
                      side_effect=lambda pk: run_business_audit(pk)):
            self.assertEqual(run_due_audits(), 1)
        self.assertTrue(BusinessGap.objects.filter(title="Scheduled gap").exists())


class PageAndAccessTests(GapTestCase):
    def test_audit_page_shows_counts_and_gaps(self):
        self.audit(gaps_json(gap("Visible gap", severity="critical")))
        response = self.client.get(reverse("business:audit", args=[self.execution.pk]))
        self.assertEqual(response.context["stats"]["critical"], 1)
        self.assertContains(response, "Visible gap")

    def test_severity_filter(self):
        self.audit(gaps_json(gap("Big one", severity="critical"), gap("Small one", severity="low")))
        response = self.client.get(reverse("business:audit", args=[self.execution.pk]) + "?severity=low")
        self.assertContains(response, "Small one")
        self.assertNotContains(response, "Big one")

    def test_other_user_cannot_see_audit_or_gap(self):
        self.audit(gaps_json(gap("Private gap")))
        g = BusinessGap.objects.get()
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(reverse("business:audit", args=[self.execution.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("business:gap_detail", args=[self.execution.pk, g.pk])).status_code,
                         404)

    def test_gap_from_another_business_is_404_through_this_business(self):
        self.audit(gaps_json(gap("Other business gap")))
        g = BusinessGap.objects.get()
        second = self.make_business(self.user, "Second")
        self.assertEqual(self.client.get(reverse("business:gap_detail", args=[second.pk, g.pk])).status_code, 404)

    def test_disabled_flag_hides_audit(self):
        FeatureFlag.objects.filter(key="BUSINESS_GAP_DETECTION").update(is_enabled=False)
        self.assertEqual(self.client.get(reverse("business:audit", args=[self.execution.pk])).status_code, 404)

    def test_run_button_queues_one_audit(self):
        with patch(DELAY_PATCH) as delay:
            self.client.post(reverse("business:audit_run", args=[self.execution.pk]))
            self.client.post(reverse("business:audit_run", args=[self.execution.pk]))
        self.assertEqual(delay.call_count, 1)

    def test_gap_status_post_updates_and_logs(self):
        self.audit(gaps_json(gap("Status target")))
        g = BusinessGap.objects.get()
        self.client.post(reverse("business:gap_status", args=[self.execution.pk, g.pk]),
                         {"status": "in_progress"})
        g.refresh_from_db()
        self.assertEqual(g.status, BusinessGap.Status.IN_PROGRESS)

    def test_dismiss_without_reason_shows_error(self):
        self.audit(gaps_json(gap("Keep me")))
        g = BusinessGap.objects.get()
        self.client.post(reverse("business:gap_status", args=[self.execution.pk, g.pk]),
                         {"status": "dismissed", "reason": ""}, follow=True)
        g.refresh_from_db()
        self.assertEqual(g.status, BusinessGap.Status.OPEN)

    def test_workspace_links_to_audit_when_enabled(self):
        response = self.client.get(reverse("business:execution_workspace", args=[self.execution.pk]))
        self.assertContains(response, reverse("business:audit", args=[self.execution.pk]))

    def test_admin_gap_pages_are_superuser_only(self):
        superuser = User.objects.create_superuser(email="root3@example.com", password=PASSWORD)
        self.audit(gaps_json(gap("Admin gap")))
        self.client.force_login(superuser)
        self.assertEqual(self.client.get(reverse("admin:business_businessgap_changelist")).status_code, 200)
        staff = User.objects.create_user(email="staff5@example.com", password=PASSWORD, is_staff=True)
        self.client.force_login(staff)
        self.assertEqual(self.client.get(reverse("admin:business_businessgap_changelist")).status_code, 403)

    def test_audit_prompt_inputs_exclude_secrets(self):
        variables = gap_service.build_variables(self.execution)
        self.assertNotIn("sk-test", json.dumps(variables))
        self.assertIn("business_name", variables)
