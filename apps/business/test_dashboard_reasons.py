from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from apps.ai_engine.models import AIGenerationJob

User = get_user_model()
PASSWORD = "Sturdy-Pass-2026"


class FailedGenerationReasonTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(email="reasons@example.com", password=PASSWORD)
        self.client.force_login(self.user)

    def job(self, status, error_message=""):
        return AIGenerationJob.objects.create(
            feature_identifier="IDEA_VALIDATION", owner=self.user, subject_key=f"user:{self.user.pk}",
            input_hash="0" * 64, status=status, error_message=error_message)

    def test_failed_generation_shows_its_reason_on_the_dashboard(self):
        self.job(AIGenerationJob.Status.FAILED, "The provider rejected the API key.")
        response = self.client.get(reverse("accounts:dashboard"))
        self.assertContains(response, "Reason: The provider rejected the API key.")

    def test_failed_generation_without_a_stored_reason_still_explains_itself(self):
        self.job(AIGenerationJob.Status.FAILED, "")
        response = self.client.get(reverse("accounts:dashboard"))
        self.assertContains(response, "did not return a usable answer")

    def test_successful_generation_shows_no_reason(self):
        self.job(AIGenerationJob.Status.SUCCEEDED, "")
        response = self.client.get(reverse("accounts:dashboard"))
        self.assertNotContains(response, "Reason:")
