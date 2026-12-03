from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from apps.core.models import FeatureFlag

from .execution_logic import start_execution
from .models import Roadmap, Task

User = get_user_model()
PASSWORD = "Sturdy-Pass-2026"


class SearchAndHeaderTests(TestCase):
    def setUp(self):
        call_command("seed_phase2_defaults", stdout=StringIO())
        FeatureFlag.objects.filter(key="TASK_MANAGEMENT").update(is_enabled=True)
        self.user = User.objects.create_user(email="search@example.com", password=PASSWORD, first_name="Asha")
        self.other = User.objects.create_user(email="search2@example.com", password=PASSWORD)
        self.execution = self.make_business(self.user, "Tutor Connect")
        self.task = Task.objects.create(execution=self.execution, title="Write tutor onboarding plan")
        other_execution = self.make_business(self.other, "Tutor Secret")
        Task.objects.create(execution=other_execution, title="Tutor onboarding for others")
        self.client.force_login(self.user)

    def make_business(self, owner, title):
        roadmap = Roadmap.objects.create(owner=owner, subject_key=f"user:{owner.pk}", title=title, inputs={},
                                         status=Roadmap.Status.COMPLETED)
        execution, _ = start_execution(roadmap, owner)
        return execution

    def test_search_finds_own_businesses_and_tasks_only(self):
        response = self.client.get(reverse("business:search"), {"q": "tutor"})
        self.assertContains(response, "Tutor Connect")
        self.assertContains(response, "Write tutor onboarding plan")
        self.assertNotContains(response, "Tutor Secret")
        self.assertNotContains(response, "Tutor onboarding for others")

    def test_search_requires_login(self):
        self.client.logout()
        self.assertEqual(self.client.get(reverse("business:search"), {"q": "tutor"}).status_code, 302)

    def test_header_shows_brand_search_notifications_and_profile(self):
        response = self.client.get(reverse("accounts:dashboard"))
        self.assertContains(response, "app-header")
        self.assertContains(response, 'name="q"')
        self.assertContains(response, reverse("core:notifications"))
        self.assertContains(response, "Asha")
        self.assertContains(response, "app-sidebar")

    def test_header_shows_unread_count(self):
        from apps.core.models import Notification
        Notification.objects.create(user=self.user, kind="test", title="One")
        Notification.objects.create(user=self.user, kind="test", title="Two")
        response = self.client.get(reverse("accounts:dashboard"))
        self.assertContains(response, '<span class="app-count">2</span>', html=True)
