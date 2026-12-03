from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from apps.core.models import FeatureFlag

from .execution_logic import start_execution
from .models import Roadmap

User = get_user_model()


class SidebarTests(TestCase):
    def setUp(self):
        call_command("seed_phase2_defaults", stdout=StringIO())
        FeatureFlag.objects.filter(key__in=["TASK_MANAGEMENT", "DEPARTMENT_PROGRESS"]).update(is_enabled=True)
        self.user = User.objects.create_user(email="side@example.com", password="Sturdy-Pass-2026")
        self.roadmap = Roadmap.objects.create(owner=self.user, subject_key=f"user:{self.user.pk}",
                                              title="Side Business", inputs={"industry": "Education"},
                                              status=Roadmap.Status.COMPLETED)
        self.execution, _ = start_execution(self.roadmap, self.user)
        self.client.force_login(self.user)

    def test_sidebar_shows_on_signed_in_pages(self):
        response = self.client.get(reverse("accounts:dashboard"))
        self.assertContains(response, "app-sidebar")
        self.assertContains(response, "Finances")

    def test_sidebar_tasks_link_goes_to_latest_business(self):
        response = self.client.get(reverse("accounts:dashboard"))
        self.assertContains(response, reverse("business:tasks", args=[self.execution.pk]))
        self.assertContains(response, reverse("business:execution_workspace", args=[self.execution.pk]))

    def test_business_tools_are_listed_in_the_sidebar_when_their_flag_is_on(self):
        call_command("seed_phase3_defaults", stdout=StringIO())
        FeatureFlag.objects.filter(key__in=["COMPETITOR_MONITORING", "BUSINESS_GAP_DETECTION"]).update(is_enabled=True)
        response = self.client.get(reverse("business:execution_workspace", args=[self.execution.pk]))
        self.assertContains(response, reverse("business:competitors", args=[self.execution.pk]))
        self.assertContains(response, reverse("business:audit", args=[self.execution.pk]))
        self.assertContains(response, "sidebar-business")

    def test_business_tools_hide_when_their_flag_is_off(self):
        response = self.client.get(reverse("business:execution_workspace", args=[self.execution.pk]))
        self.assertNotContains(response, reverse("business:simulator", args=[self.execution.pk]))
        self.assertNotContains(response, reverse("business:competitors", args=[self.execution.pk]))

    def test_no_sidebar_for_guests(self):
        self.client.logout()
        response = self.client.get(reverse("core:home"))
        self.assertNotContains(response, "app-sidebar")

    def test_my_businesses_lists_each_business_with_its_links(self):
        response = self.client.get(reverse("business:my_businesses"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Side Business")
        self.assertContains(response, reverse("business:tasks", args=[self.execution.pk]))

    def test_my_businesses_shows_unstarted_roadmaps_with_start_link(self):
        other = Roadmap.objects.create(owner=self.user, subject_key=f"user:{self.user.pk}", title="Not started",
                                       inputs={}, status=Roadmap.Status.COMPLETED)
        response = self.client.get(reverse("business:my_businesses"))
        self.assertContains(response, reverse("business:execution_start", args=[other.pk]))

    def test_my_businesses_requires_login(self):
        self.client.logout()
        self.assertEqual(self.client.get(reverse("business:my_businesses")).status_code, 302)


class TaskBusinessSwitcherTests(SidebarTests):
    def test_tasks_page_lists_every_business_and_marks_the_current_one(self):
        other_roadmap = Roadmap.objects.create(owner=self.user, subject_key=f"user:{self.user.pk}",
                                               title="Other Business", inputs={}, status=Roadmap.Status.COMPLETED)
        other_execution, _ = start_execution(other_roadmap, self.user)
        response = self.client.get(reverse("business:tasks", args=[self.execution.pk]))
        self.assertContains(response, reverse("business:tasks", args=[other_execution.pk]))
        # One marker on the business chip and one on the active sidebar tool.
        self.assertContains(response, 'aria-current="page"', count=2)
        self.assertContains(response, "Other Business")
        self.assertContains(response, "Side Business")


class PageLayoutTests(SidebarTests):
    def test_business_pages_show_sidebar_for_signed_in_users(self):
        for name in ["business:discover", "business:validate", "business:roadmap_form", "business:saved_roadmaps"]:
            response = self.client.get(reverse(name))
            self.assertContains(response, "app-sidebar", msg_prefix=name)

    def test_business_pages_have_no_public_header_for_signed_in_users(self):
        response = self.client.get(reverse("business:discover"))
        self.assertNotContains(response, "site-header")
        self.assertNotContains(response, "site-footer")

    def test_guests_still_get_public_layout_on_business_pages(self):
        self.client.logout()
        response = self.client.get(reverse("business:discover"))
        self.assertNotContains(response, "app-sidebar")
        self.assertContains(response, "site-header")
        self.assertContains(response, "Discover business ideas")

    def test_landing_page_keeps_public_layout_when_signed_in(self):
        response = self.client.get(reverse("core:home"))
        self.assertNotContains(response, "app-sidebar")
        # The landing page has its own public header.
        self.assertContains(response, "lp-header")
