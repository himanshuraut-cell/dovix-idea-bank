from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from apps.ai_engine import features as F
from apps.ai_engine.models import AIGenerationJob

from .models import BusinessIdea, BusinessValidation, Roadmap, RoadmapPhase

User = get_user_model()


class DashboardTestCase(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(email="owner@example.com", password="Sturdy-Pass-2026")
        self.other = User.objects.create_user(email="other@example.com", password="Sturdy-Pass-2026")
        self.client.force_login(self.user)

    def make_idea(self, owner, title="Idea A"):
        return BusinessIdea.objects.create(owner=owner, title=title, idea_data={}, input_context={})

    def make_validation(self, owner, title="Validation A"):
        return BusinessValidation.objects.create(owner=owner, title=title, report={}, input_context={})

    def make_roadmap(self, owner, title="Roadmap A"):
        return Roadmap.objects.create(owner=owner, subject_key=f"user:{owner.pk}", title=title, inputs={},
                                      status=Roadmap.Status.COMPLETED)


class DashboardPageTests(DashboardTestCase):
    def test_dashboard_requires_login(self):
        self.client.logout()
        response = self.client.get(reverse("accounts:dashboard"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("accounts:login"), response["Location"])

    def test_shows_only_own_items_and_counts(self):
        self.make_idea(self.user, "My idea")
        self.make_idea(self.other, "Their idea")
        self.make_validation(self.user, "My report")
        self.make_roadmap(self.user, "My roadmap")
        response = self.client.get(reverse("accounts:dashboard"))
        self.assertContains(response, "My idea")
        self.assertNotContains(response, "Their idea")
        counts = response.context["counts"]
        self.assertEqual((counts["ideas"], counts["validations"], counts["roadmaps"]), (1, 1, 1))
        self.assertEqual(counts["active_businesses"], 0)
        self.assertEqual(counts["pending_tasks"], 0)

    def test_quick_actions_are_present(self):
        response = self.client.get(reverse("accounts:dashboard"))
        self.assertContains(response, "Create New Business")
        self.assertContains(response, reverse("business:discover"))
        self.assertContains(response, reverse("business:validate"))
        self.assertContains(response, reverse("business:roadmap_form"))

    def test_recent_generation_links_to_its_result(self):
        job = AIGenerationJob.objects.create(
            feature_identifier=F.IDEA_DISCOVERY, owner=self.user, subject_key=f"user:{self.user.pk}",
            status=AIGenerationJob.Status.SUCCEEDED, input_hash="h1", result={"ideas": []},
        )
        response = self.client.get(reverse("accounts:dashboard"))
        generations = response.context["generations"]
        self.assertEqual(generations[0]["link"], reverse("business:results", args=[job.pk]))

    def test_roadmap_phase_generation_links_to_roadmap(self):
        roadmap = self.make_roadmap(self.user)
        job = AIGenerationJob.objects.create(
            feature_identifier=F.ROADMAP_PHASE_1, owner=self.user, subject_key=f"user:{self.user.pk}",
            status=AIGenerationJob.Status.SUCCEEDED, input_hash="h2", result={},
        )
        RoadmapPhase.objects.create(roadmap=roadmap, phase_number=1, job=job)
        response = self.client.get(reverse("accounts:dashboard"))
        self.assertEqual(response.context["generations"][0]["link"],
                         reverse("business:roadmap_detail", args=[roadmap.pk]))


class ManageItemTests(DashboardTestCase):
    def test_owner_can_rename_each_kind(self):
        idea = self.make_idea(self.user)
        report = self.make_validation(self.user)
        roadmap = self.make_roadmap(self.user)
        for kind, item, model in [("idea", idea, BusinessIdea), ("validation", report, BusinessValidation),
                                  ("roadmap", roadmap, Roadmap)]:
            response = self.client.post(reverse("business:rename_item", args=[kind, item.pk]),
                                        {"title": "Renamed"})
            self.assertRedirects(response, reverse("accounts:dashboard"))
            self.assertEqual(model.objects.get(pk=item.pk).title, "Renamed")

    def test_blank_name_is_rejected(self):
        idea = self.make_idea(self.user, "Keep me")
        self.client.post(reverse("business:rename_item", args=["idea", idea.pk]), {"title": "   "}, follow=True)
        idea.refresh_from_db()
        self.assertEqual(idea.title, "Keep me")

    def test_other_user_cannot_rename_or_delete(self):
        idea = self.make_idea(self.other, "Theirs")
        self.assertEqual(self.client.post(reverse("business:rename_item", args=["idea", idea.pk]),
                                          {"title": "Hacked"}).status_code, 404)
        self.assertEqual(self.client.post(reverse("business:delete_item", args=["idea", idea.pk])).status_code, 404)
        idea.refresh_from_db()
        self.assertEqual(idea.title, "Theirs")

    def test_owner_can_delete_roadmap_and_its_phases(self):
        roadmap = self.make_roadmap(self.user)
        RoadmapPhase.objects.create(roadmap=roadmap, phase_number=1)
        response = self.client.post(reverse("business:delete_item", args=["roadmap", roadmap.pk]))
        self.assertRedirects(response, reverse("accounts:dashboard"))
        self.assertFalse(Roadmap.objects.filter(pk=roadmap.pk).exists())
        self.assertFalse(RoadmapPhase.objects.filter(roadmap_id=roadmap.pk).exists())

    def test_delete_requires_post(self):
        idea = self.make_idea(self.user)
        self.assertEqual(self.client.get(reverse("business:delete_item", args=["idea", idea.pk])).status_code, 405)
        self.assertTrue(BusinessIdea.objects.filter(pk=idea.pk).exists())

    def test_unknown_kind_is_404(self):
        self.assertEqual(self.client.post(reverse("business:delete_item", args=["task", 1])).status_code, 404)
