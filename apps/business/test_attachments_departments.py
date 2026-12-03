from datetime import date
from decimal import Decimal
from io import StringIO
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from apps.ai_engine.services.generation import FeatureUnavailable
from apps.core.models import FeatureFlag

from .attachments import MAX_FILE_BYTES, MAX_FILES_PER_RECORD
from .execution_logic import start_execution
from .models import (
    BusinessDepartment,
    FinancialCategory,
    FinancialTransaction,
    Roadmap,
    RoadmapPhase,
    Task,
    TaskAttachment,
    TransactionAttachment,
)

User = get_user_model()
PASSWORD = "Sturdy-Pass-2026"
PDF = b"%PDF-1.4 quarterly plan"
SUGGEST_PATCH = "apps.business.department_suggest.run_feature"


class BusinessSetupMixin:
    def setUp(self):
        call_command("seed_ai_defaults", stdout=StringIO())
        call_command("seed_phase2_defaults", stdout=StringIO())
        call_command("seed_business_lookups", stdout=StringIO())
        FeatureFlag.objects.filter(key__in=["BUSINESS_EXECUTION", "DEPARTMENT_PROGRESS", "TASK_MANAGEMENT",
                                            "BASIC_FINANCIAL_TRACKING"]).update(is_enabled=True)
        self.user = User.objects.create_user(email="files@example.com", password=PASSWORD)
        self.other = User.objects.create_user(email="files2@example.com", password=PASSWORD)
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

    def tearDown(self):
        # Stored files live outside the test database, so remove them explicitly.
        for model in (TaskAttachment, TransactionAttachment):
            for attachment in model.objects.all():
                if attachment.file:
                    attachment.file.delete(save=False)
        super().tearDown()


class TaskAttachmentTests(BusinessSetupMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.task = Task.objects.create(execution=self.execution, title="Write the plan")
        self.upload_url = reverse("business:task_attachment_upload", args=[self.execution.pk, self.task.pk])

    def upload(self, name, content):
        return self.client.post(self.upload_url, {"file": SimpleUploadedFile(name, content)})

    def test_owner_attaches_and_downloads_a_pdf(self):
        response = self.upload("plan.pdf", PDF)
        self.assertEqual(response.status_code, 302)
        attachment = TaskAttachment.objects.get(task=self.task)
        self.assertEqual(attachment.original_name, "plan.pdf")
        self.assertTrue(self.task.activity.filter(action="attachment_added").exists())
        download = self.client.get(reverse("business:task_attachment_download",
                                           args=[self.execution.pk, self.task.pk, attachment.pk]))
        self.assertEqual(download.status_code, 200)
        self.assertEqual(b"".join(download.streaming_content), PDF)
        download.close()
        self.assertIn("attachment", download["Content-Disposition"])

    def test_disallowed_extension_is_rejected(self):
        self.upload("run.exe", b"MZ fake program")
        self.assertFalse(TaskAttachment.objects.exists())

    def test_contents_must_match_extension(self):
        self.upload("fake.pdf", b"not really a pdf")
        self.assertFalse(TaskAttachment.objects.exists())

    def test_files_over_the_size_limit_are_rejected(self):
        self.upload("big.txt", b"a" * (MAX_FILE_BYTES + 1))
        self.assertFalse(TaskAttachment.objects.exists())

    def test_record_limit_is_enforced(self):
        for n in range(MAX_FILES_PER_RECORD):
            TaskAttachment.objects.create(task=self.task, original_name=f"f{n}.txt", size_bytes=1)
        self.upload("one-more.txt", b"hello")
        self.assertEqual(TaskAttachment.objects.filter(task=self.task).count(), MAX_FILES_PER_RECORD)

    def test_other_user_cannot_download_or_delete(self):
        self.upload("plan.pdf", PDF)
        attachment = TaskAttachment.objects.get(task=self.task)
        self.client.force_login(self.other)
        download = self.client.get(reverse("business:task_attachment_download",
                                           args=[self.execution.pk, self.task.pk, attachment.pk]))
        self.assertEqual(download.status_code, 404)
        self.client.post(reverse("business:task_attachment_delete",
                                 args=[self.execution.pk, self.task.pk, attachment.pk]))
        self.assertTrue(TaskAttachment.objects.filter(pk=attachment.pk).exists())

    def test_delete_removes_record_and_file(self):
        self.upload("plan.pdf", PDF)
        attachment = TaskAttachment.objects.get(task=self.task)
        stored_path = attachment.file.path
        self.client.post(reverse("business:task_attachment_delete",
                                 args=[self.execution.pk, self.task.pk, attachment.pk]))
        self.assertFalse(TaskAttachment.objects.filter(pk=attachment.pk).exists())
        import os
        self.assertFalse(os.path.exists(stored_path))


class FinancialAttachmentTests(BusinessSetupMixin, TestCase):
    def setUp(self):
        super().setUp()
        category, _ = FinancialCategory.objects.get_or_create(name="Test expense",
                                                              defaults={"kind": FinancialCategory.Kind.EXPENSE})
        self.record = FinancialTransaction.objects.create(
            execution=self.execution, kind=FinancialTransaction.Kind.EXPENSE, category=category,
            amount=Decimal("10.00"), currency="INR", transaction_date=date.today())

    def test_receipt_is_attached_downloaded_and_removed(self):
        self.client.post(reverse("business:finance_attachment_upload", args=[self.execution.pk, self.record.pk]),
                         {"file": SimpleUploadedFile("receipt.png", b"\x89PNG\r\n\x1a\n" + b"0" * 20)})
        attachment = TransactionAttachment.objects.get(transaction=self.record)
        download = self.client.get(reverse("business:finance_attachment_download",
                                           args=[self.execution.pk, self.record.pk, attachment.pk]))
        self.assertEqual(download.status_code, 200)
        download.close()
        self.client.post(reverse("business:finance_attachment_delete",
                                 args=[self.execution.pk, self.record.pk, attachment.pk]))
        self.assertFalse(TransactionAttachment.objects.exists())

    def test_other_user_gets_404(self):
        self.client.post(reverse("business:finance_attachment_upload", args=[self.execution.pk, self.record.pk]),
                         {"file": SimpleUploadedFile("receipt.txt", b"paid")})
        attachment = TransactionAttachment.objects.get(transaction=self.record)
        self.client.force_login(self.other)
        response = self.client.get(reverse("business:finance_attachment_download",
                                           args=[self.execution.pk, self.record.pk, attachment.pk]))
        self.assertEqual(response.status_code, 404)


class DepartmentSuggestionTests(BusinessSetupMixin, TestCase):
    def fake_job(self, departments):
        return SimpleNamespace(status="succeeded", result={"departments": departments}, error_message="")

    def test_suggestions_skip_existing_names_and_are_only_saved_when_chosen(self):
        BusinessDepartment.objects.create(execution=self.execution, name="Legal Ops")
        departments = [
            {"name": "Partnerships", "description": "Sells the service.", "objectives": ["Close deals", "Track pipeline"]},
            {"name": "legal ops", "description": "Duplicate of an existing one."},
        ]
        with patch(SUGGEST_PATCH, return_value=self.fake_job(departments)):
            response = self.client.post(reverse("business:department_suggest", args=[self.execution.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Partnerships")
        self.assertFalse(BusinessDepartment.objects.filter(name="Partnerships").exists())

        self.client.post(reverse("business:department_suggest_accept", args=[self.execution.pk]), {
            "pick": ["0"], "name_0": "Partnerships", "description_0": "Sells the service.",
            "objectives_0": "Close deals\nTrack pipeline",
        })
        created = BusinessDepartment.objects.get(name="Partnerships")
        self.assertTrue(created.is_custom)
        self.assertEqual(created.objective_list, ["Close deals", "Track pipeline"])

    def test_tampered_pick_without_a_suggestion_adds_nothing(self):
        self.client.post(reverse("business:department_suggest_accept", args=[self.execution.pk]),
                         {"pick": ["5"]})
        self.assertFalse(BusinessDepartment.objects.filter(execution=self.execution, is_custom=True).exists())

    def test_unavailable_ai_shows_the_reason(self):
        with patch(SUGGEST_PATCH, side_effect=FeatureUnavailable("Department suggestions are turned off.")):
            response = self.client.post(reverse("business:department_suggest", args=[self.execution.pk]), follow=True)
        self.assertContains(response, "Department suggestions are turned off.")
