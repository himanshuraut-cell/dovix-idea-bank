from datetime import timedelta
from decimal import Decimal
from io import StringIO
from unittest.mock import patch

from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.ai_engine import features as F
from apps.ai_engine.models import AIFeatureConfiguration, AIGenerationJob, AIModel, AIProvider
from apps.ai_engine.tests import FakeResponse, openai_ok, valid_discovery_json
from apps.business.forms import DiscoveryForm
from apps.business.handoff import HANDOFF_SESSION_KEY
from apps.business.models import BudgetRange, BusinessIdea, BusinessSector, BusinessType, Country, ExperienceLevel
from apps.business.signals import GUEST_SUBJECT_SESSION_KEY

User = get_user_model()
PASSWORD = "Sturdy-Pass-2026"
POST_PATCH = "apps.ai_engine.providers.base.requests.post"


@override_settings(AI_RETRY_BACKOFF_SECONDS=0, FIELD_ENCRYPTION_KEY=Fernet.generate_key().decode(),
                   SITE_BASE_URL="http://testserver")
class DiscoveryTestCase(TestCase):
    def setUp(self):
        call_command("seed_ai_defaults", stdout=StringIO())
        call_command("seed_business_lookups", stdout=StringIO())
        provider = AIProvider(name="Test", provider_type="openai", base_url="https://api.example.test/v1")
        provider.set_api_key("sk-test-abcd")
        provider.save()
        model = AIModel.objects.create(provider=provider, display_name="M", api_model_id="m1")
        feature = AIFeatureConfiguration.objects.get(identifier=F.IDEA_DISCOVERY)
        feature.primary_model = model
        feature.retry_limit = 0
        feature.is_enabled = True
        feature.save()
        self.feature = feature
        self.sector = BusinessSector.objects.get(name="Education")
        self.country = Country.objects.get(name="India")
        self.budget = BudgetRange.objects.first()
        self.experience = ExperienceLevel.objects.first()
        self.business_type = BusinessType.objects.get(name="Online")

    def form_data(self, **overrides):
        data = {
            "industry": [self.sector.pk],
            "country": self.country.pk,
            "budget": self.budget.pk,
            "skills": "Teaching, web development",
            "interests": "Education technology",
            "experience": self.experience.pk,
            "business_type": self.business_type.pk,
        }
        data.update(overrides)
        return data

    def generate_as(self, client, responses=None, data=None):
        responses = responses or [openai_ok(valid_discovery_json())]
        with patch(POST_PATCH, side_effect=responses) as post:
            response = client.post(reverse("business:discover"), data or self.form_data())
        return response, post

    def make_user(self, email="user@example.com"):
        return User.objects.create_user(email=email, password=PASSWORD, first_name="Asha")


class LookupAndFormTests(DiscoveryTestCase):
    def test_lookup_seed_is_idempotent(self):
        before = (BusinessSector.objects.count(), Country.objects.count(), BudgetRange.objects.count())
        call_command("seed_business_lookups", stdout=StringIO())
        after = (BusinessSector.objects.count(), Country.objects.count(), BudgetRange.objects.count())
        self.assertEqual(before, after)
        self.assertEqual(BusinessSector.objects.count(), 16)

    def test_inactive_sector_is_not_offered(self):
        self.sector.is_active = False
        self.sector.save()
        form = DiscoveryForm(data=self.form_data())
        self.assertFalse(form.is_valid())
        self.assertIn("industry", form.errors)

    def test_form_maps_to_prompt_variables(self):
        form = DiscoveryForm(data=self.form_data(customer_type="B2B", team_type="Individual",
                                                 state="Maharashtra", city="Pune"))
        self.assertTrue(form.is_valid(), form.errors)
        variables = form.to_variables()
        self.assertEqual(variables["industry"], "Education")
        self.assertEqual(variables["country"], "India")
        self.assertEqual(variables["target_audience"], "Businesses (B2B)")
        self.assertEqual(variables["team_size"], "Individual (solo founder)")
        self.assertEqual(variables["city"], "Pune")
        self.assertEqual(variables["idea_count"], "5")

    def test_every_field_is_optional(self):
        form = DiscoveryForm(data={})
        self.assertTrue(form.is_valid(), form.errors)
        variables = form.to_variables()
        self.assertEqual(variables["industry"], "")
        self.assertEqual(variables["country"], "")
        self.assertEqual(variables["skills"], "")

    def test_several_sectors_are_joined_for_the_prompt(self):
        other, _ = BusinessSector.objects.get_or_create(name="Logistics", defaults={"is_active": True})
        form = DiscoveryForm(data=self.form_data(industry=[self.sector.pk, other.pk]))
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.to_variables()["industry"], "Education, Logistics")

    def test_discover_page_has_advanced_options(self):
        response = self.client.get(reverse("business:discover"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Extra details")
        self.assertContains(response, 'name="customer_type"')


class GenerationFlowTests(DiscoveryTestCase):
    def test_guest_generation_redirects_to_results_and_is_session_owned(self):
        response, post = self.generate_as(self.client)
        job = AIGenerationJob.objects.get()
        self.assertRedirects(response, reverse("business:results", args=[job.pk]))
        self.assertEqual(job.status, AIGenerationJob.Status.SUCCEEDED)
        self.assertTrue(job.subject_key.startswith("guest:"))
        self.assertEqual(self.client.session[GUEST_SUBJECT_SESSION_KEY], job.subject_key)
        self.assertEqual(post.call_count, 1)

    def test_results_page_shows_cards_for_owner(self):
        response, _ = self.generate_as(self.client)
        results = self.client.get(response["Location"])
        self.assertContains(results, "Tutor Connect")
        self.assertContains(results, "Validate this idea")
        self.assertContains(results, "Save idea")
        self.assertContains(results, "kept in this browser")

    def test_another_visitor_cannot_open_results(self):
        response, _ = self.generate_as(self.client)
        other = Client()
        self.assertEqual(other.get(response["Location"]).status_code, 404)

    def test_idea_detail_out_of_range_is_404(self):
        response, _ = self.generate_as(self.client)
        job = AIGenerationJob.objects.get()
        self.assertEqual(self.client.get(reverse("business:idea_detail", args=[job.pk, 5])).status_code, 404)
        detail = self.client.get(reverse("business:idea_detail", args=[job.pk, 0]))
        self.assertContains(detail, "Tutor Connect")
        self.assertContains(detail, "Assumptions behind the estimates")

    def test_expired_guest_results_are_not_shown(self):
        response, _ = self.generate_as(self.client)
        job = AIGenerationJob.objects.get()
        job.expires_at = timezone.now() - timedelta(minutes=1)
        job.save()
        self.assertEqual(self.client.get(response["Location"]).status_code, 404)

    def test_limit_message_shown_without_generating(self):
        self.feature.guest_usage_limit = 1
        self.feature.save()
        self.generate_as(self.client)
        response, post = self.generate_as(self.client, data=self.form_data(skills="Accounting"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "limit of 1")
        post.assert_not_called()

    def test_disabled_feature_shows_message(self):
        self.feature.is_enabled = False
        self.feature.save()
        response, post = self.generate_as(self.client)
        self.assertContains(response, "currently unavailable")
        post.assert_not_called()

    def test_failed_generation_redisplays_form_with_safe_message(self):
        server_error = FakeResponse(500, {})
        response, _ = self.generate_as(self.client, responses=[server_error] * 2)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "temporarily unavailable")
        self.assertEqual(AIGenerationJob.objects.get().status, AIGenerationJob.Status.FAILED)


class SaveAndLoginClaimTests(DiscoveryTestCase):
    def test_guest_save_asks_to_log_in_and_keeps_results(self):
        response, _ = self.generate_as(self.client)
        job = AIGenerationJob.objects.get()
        save_url = reverse("business:save_idea", args=[job.pk, 0])
        response = self.client.post(save_url)
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("accounts:login"), response["Location"])
        self.assertFalse(BusinessIdea.objects.exists())

    def test_login_claims_guest_results_without_new_ai_request(self):
        user = self.make_user()
        response, _ = self.generate_as(self.client)
        job = AIGenerationJob.objects.get()
        self.client.post(reverse("business:save_idea", args=[job.pk, 0]))

        with patch(POST_PATCH) as post:
            self.client.post(reverse("accounts:login"), {"username": user.email, "password": PASSWORD})
            post.assert_not_called()

        job.refresh_from_db()
        self.assertEqual(job.owner, user)
        self.assertEqual(job.subject_key, f"user:{user.pk}")
        self.assertIsNone(job.expires_at)
        self.assertNotIn(GUEST_SUBJECT_SESSION_KEY, self.client.session)

        with patch(POST_PATCH) as post:
            save = self.client.post(reverse("business:save_idea", args=[job.pk, 0]), follow=True)
            post.assert_not_called()
        self.assertEqual(BusinessIdea.objects.filter(owner=user).count(), 1)
        self.assertContains(save, "Tutor Connect")

    def test_saving_twice_does_not_duplicate(self):
        user = self.make_user()
        self.client.force_login(user)
        response, _ = self.generate_as(self.client)
        job = AIGenerationJob.objects.get()
        self.assertEqual(AIGenerationJob.objects.get().owner, user)
        self.client.post(reverse("business:save_idea", args=[job.pk, 0]))
        self.client.post(reverse("business:save_idea", args=[job.pk, 0]))
        self.assertEqual(BusinessIdea.objects.count(), 1)

    def test_login_does_not_take_results_owned_by_someone_else(self):
        owner = self.make_user("owner@example.com")
        intruder = self.make_user("intruder@example.com")
        job = AIGenerationJob.objects.create(
            feature_identifier=F.IDEA_DISCOVERY, owner=owner, subject_key=f"user:{owner.pk}",
            status=AIGenerationJob.Status.SUCCEEDED, input_hash="x", result={"ideas": []},
        )
        self.client.post(reverse("accounts:login"), {"username": intruder.email, "password": PASSWORD})
        job.refresh_from_db()
        self.assertEqual(job.owner, owner)

    def test_registered_user_cannot_open_another_users_results(self):
        owner = self.make_user("owner2@example.com")
        job = AIGenerationJob.objects.create(
            feature_identifier=F.IDEA_DISCOVERY, owner=owner, subject_key=f"user:{owner.pk}",
            status=AIGenerationJob.Status.SUCCEEDED, input_hash="y", result={"ideas": [{"business_name": "X"}]},
        )
        other = self.make_user("other@example.com")
        self.client.force_login(other)
        self.assertEqual(self.client.get(reverse("business:results", args=[job.pk])).status_code, 404)


class SavedIdeasAndHandoffTests(DiscoveryTestCase):
    def setUp(self):
        super().setUp()
        self.user = self.make_user()
        self.client.force_login(self.user)
        self.generate_as(self.client)
        self.job = AIGenerationJob.objects.get()
        self.client.post(reverse("business:save_idea", args=[self.job.pk, 0]))
        self.saved = BusinessIdea.objects.get()

    def test_saved_ideas_list_and_detail(self):
        response = self.client.get(reverse("business:saved_ideas"))
        self.assertContains(response, "Tutor Connect")
        detail = self.client.get(reverse("business:saved_idea_detail", args=[self.saved.pk]))
        self.assertContains(detail, "Assumptions behind the estimates")

    def test_other_user_cannot_open_saved_idea(self):
        other = self.make_user("another@example.com")
        self.client.force_login(other)
        self.assertEqual(self.client.get(reverse("business:saved_idea_detail", args=[self.saved.pk])).status_code, 404)

    def test_saved_idea_survives_job_removal(self):
        self.job.delete()
        self.saved.refresh_from_db()
        self.assertEqual(self.saved.idea_data["business_name"], "Tutor Connect")
        self.assertIsNone(self.saved.source_job)

    def test_handoff_stores_idea_for_validation(self):
        response = self.client.get(reverse("business:handoff", args=[self.job.pk, 0, "validate"]))
        self.assertRedirects(response, reverse("business:validate"), fetch_redirect_response=False)
        handoff = self.client.session[HANDOFF_SESSION_KEY]
        self.assertEqual(handoff["business_name"], "Tutor Connect")
        self.assertEqual(handoff["industry"], "Education")
        self.assertEqual(handoff["business_type"], "Online")
        self.assertEqual(handoff["source"], "discovery")

    def test_handoff_for_roadmap_from_saved_idea(self):
        response = self.client.get(reverse("business:saved_idea_handoff", args=[self.saved.pk, "roadmap"]))
        self.assertRedirects(response, reverse("business:roadmap_form"), fetch_redirect_response=False)
        self.assertEqual(self.client.session[HANDOFF_SESSION_KEY]["country"], "India")

    def test_invalid_handoff_target_is_404(self):
        response = self.client.get(reverse("business:handoff", args=[self.job.pk, 0, "finance"]))
        self.assertEqual(response.status_code, 404)

    def test_saved_ideas_requires_login(self):
        self.client.logout()
        response = self.client.get(reverse("business:saved_ideas"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("accounts:login"), response["Location"])
