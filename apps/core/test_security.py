from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from apps.ai_engine import features as F
from apps.ai_engine.models import AIGenerationJob, AIModel, AIProvider
from apps.business.models import BusinessIdea

User = get_user_model()
PASSWORD = "Sturdy-Pass-2026"
SECRET = "sk-live-SECRET-9999"


@override_settings(FIELD_ENCRYPTION_KEY=Fernet.generate_key().decode(), SITE_BASE_URL="http://testserver")
class SecurityTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(email="sec@example.com", password=PASSWORD)
        self.staff = User.objects.create_user(email="staffsec@example.com", password=PASSWORD, is_staff=True,
                                              is_superuser=True)

    def test_state_changing_posts_reject_missing_csrf_token(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        idea = BusinessIdea.objects.create(owner=self.user, title="x", idea_data={}, input_context={})
        response = client.post(reverse("business:rename_item", args=["idea", idea.pk]), {"title": "hacked"})
        self.assertEqual(response.status_code, 403)
        idea.refresh_from_db()
        self.assertEqual(idea.title, "x")

    def test_login_next_parameter_cannot_redirect_off_site(self):
        response = self.client.post(
            reverse("accounts:login") + "?next=https://evil.example.com/steal",
            {"username": self.user.email, "password": PASSWORD},
        )
        self.assertNotIn("evil.example.com", response.get("Location", ""))

    def test_api_key_is_never_rendered_in_admin(self):
        provider = AIProvider(name="P", provider_type="openai", base_url="https://api.example.test/v1")
        provider.set_api_key(SECRET)
        provider.save()
        AIModel.objects.create(provider=provider, display_name="M", api_model_id="m")
        self.client.force_login(self.staff)
        for url in [reverse("admin:ai_engine_aiprovider_change", args=[provider.pk]),
                    reverse("admin:ai_engine_aiprovider_changelist")]:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200)
            self.assertNotContains(response, SECRET)
        self.assertContains(self.client.get(reverse("admin:ai_engine_aiprovider_change", args=[provider.pk])), "9999")

    def test_stored_ai_output_is_escaped_when_displayed(self):
        payload = "<img src=x onerror=alert(1)>"
        job = AIGenerationJob.objects.create(
            feature_identifier=F.IDEA_DISCOVERY, owner=self.user, subject_key=f"user:{self.user.pk}",
            status=AIGenerationJob.Status.SUCCEEDED, input_hash="sec1",
            input_snapshot={"industry": payload},
            result={"ideas": [{"business_name": payload, "business_concept": payload}]},
        )
        self.client.force_login(self.user)
        response = self.client.get(reverse("business:idea_detail", args=[job.pk, 0]))
        self.assertNotContains(response, "<img src=x")
        self.assertContains(response, "&lt;img src=x")

    def test_admin_pages_require_staff(self):
        response = self.client.get(reverse("admin:ai_engine_aiprovider_changelist"))
        self.assertEqual(response.status_code, 302)
        self.client.force_login(self.user)
        response = self.client.get(reverse("admin:ai_engine_aiprovider_changelist"))
        self.assertEqual(response.status_code, 302)

    def test_saved_content_pages_are_noindex(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("business:saved_ideas"))
        self.assertContains(response, 'name="robots" content="noindex, nofollow"')


class ErrorPageTests(TestCase):
    def test_unknown_page_shows_friendly_404(self):
        response = self.client.get("/this-page-does-not-exist/")
        self.assertEqual(response.status_code, 404)
        self.assertContains(response, "Page not found", status_code=404)
