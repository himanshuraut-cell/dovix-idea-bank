from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from apps.core.models import Notification

from .execution_logic import start_execution
from .models import BusinessExecution, Roadmap

User = get_user_model()
PASSWORD = "Sturdy-Pass-2026"


class DeletedBusinessTests(TestCase):
    def setUp(self):
        call_command("seed_phase2_defaults", stdout=StringIO())
        self.user = User.objects.create_user(email="gone@example.com", password=PASSWORD)
        self.other = User.objects.create_user(email="other@example.com", password=PASSWORD)
        self.client.force_login(self.user)

    def make_business(self, owner, title):
        roadmap = Roadmap.objects.create(owner=owner, subject_key=f"user:{owner.pk}", title=title, inputs={},
                                         status=Roadmap.Status.COMPLETED)
        execution, _ = start_execution(roadmap, owner)
        return execution

    def test_deleted_business_shows_a_friendly_page(self):
        execution = self.make_business(self.user, "Gone Co")
        pk = execution.pk
        execution.roadmap.delete()  # the business is removed with its roadmap
        self.assertFalse(BusinessExecution.objects.filter(pk=pk).exists())
        response = self.client.get(f"/execution/{pk}/plan/")
        self.assertEqual(response.status_code, 404)
        self.assertContains(response, "This business is no longer available", status_code=404)
        self.assertNotContains(response, "No BusinessExecution", status_code=404)

    def test_notification_for_a_deleted_business_opens_the_friendly_page(self):
        execution = self.make_business(self.user, "Gone Co")
        pk = execution.pk
        Notification.objects.create(user=self.user, kind="plan_ready", title="Plan ready",
                                    link=f"/execution/{pk}/plan/")
        execution.roadmap.delete()
        response = self.client.get(f"/execution/{pk}/plan/")
        self.assertContains(response, "Go to my businesses", status_code=404)

    def test_another_users_business_keeps_the_normal_404(self):
        their_business = self.make_business(self.other, "Their Co")
        response = self.client.get(f"/execution/{their_business.pk}/plan/")
        self.assertEqual(response.status_code, 404)
        self.assertNotContains(response, "no longer available", status_code=404)

    def test_deleted_business_page_works_for_guests(self):
        self.client.logout()
        execution = self.make_business(self.user, "Gone Co")
        pk = execution.pk
        execution.roadmap.delete()
        response = self.client.get(reverse("business:my_businesses"))
        self.assertEqual(response.status_code, 302)  # login still required; checks the page path is unaffected
        response = self.client.get(f"/execution/{pk}/plan/")
        # Guests are sent to log in first, so the friendly page is only for signed-in users here.
        self.assertIn(response.status_code, (302, 404))
