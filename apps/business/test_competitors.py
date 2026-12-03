from datetime import timedelta
from io import StringIO
from types import SimpleNamespace
from unittest.mock import patch

import requests
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from apps.ai_engine.services.generation import FeatureUnavailable
from apps.core.models import FeatureFlag, Notification

from . import competitor_service as service
from .competitor_fetch import FetchError, extract, validate_url
from .competitor_service import CompetitorProblem
from .execution_logic import start_execution
from .models import (
    Competitor,
    CompetitorAnalysis,
    CompetitorChange,
    CompetitorSnapshot,
    MonitoringSettings,
    Roadmap,
    RoadmapPhase,
)
from .tasks import run_due_competitor_checks

User = get_user_model()
PASSWORD = "Sturdy-Pass-2026"
PUBLIC_PATCH = "apps.business.competitor_fetch._is_public_host"
GET_PATCH = "apps.business.competitor_fetch.requests.get"
RUN_PATCH = "apps.business.competitor_service.run_feature"
SITE = "https://tutorpro.example"
ROBOTS = "https://tutorpro.example/robots.txt"

PAGE_V1 = """<html><head><title>Tutor Pro</title>
<meta name="description" content="Home tutors for school students"></head>
<body><script>var price = "$999";</script><h1>Maths tutors</h1>
<p>Maths classes from ₹499 per month.</p>
<p>Limited offer: 20% off your first class this week.</p></body></html>"""
PAGE_V2 = PAGE_V1.replace("₹499", "₹449")


class FakeResponse:
    def __init__(self, status_code=200, body=b"", headers=None, url=""):
        self.status_code = status_code
        self._body = body
        self.headers = headers if headers is not None else {"Content-Type": "text/html; charset=utf-8"}
        self.url = url

    def iter_content(self, chunk_size=1024):
        for start in range(0, len(self._body), chunk_size):
            yield self._body[start:start + chunk_size]

    def close(self):
        pass


def site_responder(page_html, robots_text=None):
    """Answers the site's robots.txt and home page. Anything else is a 404."""
    def respond(url, **kwargs):
        if url == ROBOTS:
            if robots_text is None:
                return FakeResponse(404, b"", {}, url)
            return FakeResponse(200, robots_text.encode(), {"Content-Type": "text/plain"}, url)
        if url == SITE:
            return FakeResponse(200, page_html.encode(), None, url)
        return FakeResponse(404, b"", {}, url)
    return respond


class SubjectTests(SimpleTestCase):
    def test_validate_url_accepts_bare_domains_and_rejects_unsafe_ones(self):
        self.assertEqual(validate_url("tutorpro.example"), SITE)
        for raw in ("ftp://tutorpro.example", "https://user:pass@tutorpro.example", "localhost", ""):
            with self.subTest(raw=raw), self.assertRaises(FetchError):
                validate_url(raw)

    def test_extract_reads_visible_facts_and_ignores_scripts(self):
        facts = extract(PAGE_V1)
        self.assertEqual(facts["title"], "Tutor Pro")
        self.assertEqual(facts["meta_description"], "Home tutors for school students")
        self.assertEqual(facts["headings"], ["Maths tutors"])
        self.assertIn("₹499", facts["prices"])
        self.assertNotIn("$999", facts["prices"])
        self.assertTrue(any("20% off" in offer for offer in facts["offers"]))


class CompetitorServiceTests(TestCase):
    def setUp(self):
        call_command("seed_phase3_defaults", stdout=StringIO())
        FeatureFlag.objects.filter(key="COMPETITOR_MONITORING").update(is_enabled=True)
        self.user = User.objects.create_user(email="rivals@example.com", password=PASSWORD)
        self.execution = self.make_business(self.user)

    def make_business(self, owner):
        roadmap = Roadmap.objects.create(owner=owner, subject_key=f"user:{owner.pk}", title="Tutor Connect",
                                         inputs={"industry": "Education", "business_description": "Tutors."},
                                         status=Roadmap.Status.COMPLETED)
        for n in range(1, 6):
            RoadmapPhase.objects.create(roadmap=roadmap, phase_number=n, status="pending")
        execution, _ = start_execution(roadmap, owner)
        return execution

    def add(self, website=SITE):
        return service.add_competitor(self.execution, "Tutor Pro", website)

    def check(self, competitor, page_html, robots_text=None):
        with patch(PUBLIC_PATCH, return_value=True), \
                patch(GET_PATCH, side_effect=site_responder(page_html, robots_text)):
            return service.check_competitor(competitor)

    def test_first_read_verifies_the_site_and_creates_no_changes(self):
        competitor = self.add()
        snapshot = self.check(competitor, PAGE_V1)
        competitor.refresh_from_db()
        self.assertEqual(snapshot.status, CompetitorSnapshot.Status.OK)
        self.assertEqual(competitor.verification, Competitor.Verification.VERIFIED)
        self.assertEqual(snapshot.prices, ["₹499"])
        self.assertFalse(CompetitorChange.objects.exists())

    def test_price_change_is_significant_and_tells_the_owner(self):
        competitor = self.add()
        self.check(competitor, PAGE_V1)
        competitor.last_checked_at = None
        competitor.save(update_fields=["last_checked_at"])
        self.check(competitor, PAGE_V2)
        change = CompetitorChange.objects.get(kind=CompetitorChange.Kind.PRICE)
        self.assertTrue(change.significant)
        self.assertIn("₹449", change.detail)
        self.assertTrue(Notification.objects.filter(user=self.user, kind="competitor_change").exists())

    def test_a_recent_check_is_not_repeated(self):
        competitor = self.add()
        self.check(competitor, PAGE_V1)
        self.assertIsNone(self.check(competitor, PAGE_V1))

    def test_robots_txt_that_disallows_the_site_stops_the_read(self):
        competitor = self.add()
        with patch(PUBLIC_PATCH, return_value=True), \
                patch(GET_PATCH, side_effect=site_responder(PAGE_V1, "User-agent: *\nDisallow: /")) as get:
            snapshot = service.check_competitor(competitor)
        competitor.refresh_from_db()
        self.assertEqual(snapshot.status, CompetitorSnapshot.Status.BLOCKED)
        self.assertEqual(competitor.verification, Competitor.Verification.BLOCKED)
        requested = [call.args[0] for call in get.call_args_list]
        self.assertNotIn(SITE, requested)

    def test_network_failure_is_recorded_as_unreachable(self):
        competitor = self.add()

        def fail(url, **kwargs):
            if url == ROBOTS:
                return FakeResponse(404, b"", {}, url)
            raise requests.ConnectionError("no route")

        with patch(PUBLIC_PATCH, return_value=True), patch(GET_PATCH, side_effect=fail):
            snapshot = service.check_competitor(competitor)
        competitor.refresh_from_db()
        self.assertEqual(snapshot.status, CompetitorSnapshot.Status.ERROR)
        self.assertEqual(competitor.verification, Competitor.Verification.UNREACHABLE)

    def test_private_addresses_are_never_requested(self):
        competitor = self.add()
        with patch(PUBLIC_PATCH, return_value=False), patch(GET_PATCH) as get:
            snapshot = service.check_competitor(competitor)
        get.assert_not_called()
        self.assertEqual(snapshot.status, CompetitorSnapshot.Status.ERROR)
        self.assertIn("could not be checked", snapshot.message)

    def test_scheduled_run_checks_only_due_competitors(self):
        due = self.add("https://tutorpro.example")
        later = service.add_competitor(self.execution, "Later Co", "https://later.example")
        later.next_check_at = timezone.now() + timedelta(days=3)
        later.save(update_fields=["next_check_at"])
        with patch(PUBLIC_PATCH, return_value=True), \
                patch(GET_PATCH, side_effect=site_responder(PAGE_V1)):
            checked = service.run_due_checks()
        self.assertEqual(checked, 1)
        due.refresh_from_db()
        self.assertIsNotNone(due.last_checked_at)

    def test_scheduled_task_does_nothing_when_monitoring_is_off(self):
        FeatureFlag.objects.filter(key="COMPETITOR_MONITORING").update(is_enabled=False)
        self.add()
        with patch(GET_PATCH) as get:
            self.assertEqual(run_due_competitor_checks(), 0)
        get.assert_not_called()

    def test_business_limit_and_duplicates_are_refused(self):
        MonitoringSettings.objects.update_or_create(pk=1, defaults={"max_competitors_per_business": 1})
        self.add()
        with self.assertRaises(CompetitorProblem):
            service.add_competitor(self.execution, "Second", "https://second.example")
        MonitoringSettings.objects.update_or_create(pk=1, defaults={"max_competitors_per_business": 10})
        with self.assertRaises(CompetitorProblem):
            service.add_competitor(self.execution, "Again", SITE)

    def test_discovery_saves_only_valid_unverified_suggestions(self):
        result = {"competitors": [
            {"name": "Byju-like Learning", "website": "https://learn.example", "location": "India",
             "why_relevant": "Sells maths tuition online."},
            {"name": "Broken entry", "website": "ftp://bad.example"},
            {"name": "Duplicate", "website": "https://learn.example"},
            {"name": "", "website": "https://noname.example"},
        ]}
        job = SimpleNamespace(status="succeeded", result=result, error_message="")
        with patch(RUN_PATCH, return_value=job):
            added = service.discover(self.execution)
        self.assertEqual(added, 1)
        competitor = Competitor.objects.get(website="https://learn.example")
        self.assertEqual(competitor.source, Competitor.Source.AI)
        self.assertEqual(competitor.verification, Competitor.Verification.UNVERIFIED)
        self.assertIn("not yet checked", competitor.notes)

    def test_discovery_reports_when_ai_is_unavailable(self):
        with patch(RUN_PATCH, side_effect=FeatureUnavailable("Competitor discovery is turned off.")):
            with self.assertRaisesMessage(CompetitorProblem, "Competitor discovery is turned off."):
                service.discover(self.execution)

    def test_review_is_saved_from_the_ai_result(self):
        self.add()
        job = SimpleNamespace(status="succeeded", error_message="", result={
            "threats": [{"title": "Lower price", "detail": "Competitor lists INR 449.", "competitor": "Tutor Pro"}],
            "opportunities": [{"title": "Evening slots", "detail": "No competitor lists evening classes."}],
            "recommendations": [{"title": "Test a bundle", "detail": "Compare with the INR 449 price."}],
        })
        with patch(RUN_PATCH, return_value=job):
            analysis = service.analyse(self.execution, user=self.user)
        self.assertEqual(analysis.threats[0]["competitor"], "Tutor Pro")
        self.assertEqual(CompetitorAnalysis.objects.count(), 1)

    def test_review_needs_a_competitor(self):
        with self.assertRaisesMessage(CompetitorProblem, "Add or suggest at least one competitor first."):
            service.analyse(self.execution)


class CompetitorViewTests(TestCase):
    def setUp(self):
        call_command("seed_phase3_defaults", stdout=StringIO())
        FeatureFlag.objects.filter(key="COMPETITOR_MONITORING").update(is_enabled=True)
        self.user = User.objects.create_user(email="rivals2@example.com", password=PASSWORD)
        self.other = User.objects.create_user(email="rivals3@example.com", password=PASSWORD)
        self.client.force_login(self.user)
        self.execution = CompetitorServiceTests.make_business(self, self.user)

    def test_requires_login(self):
        self.client.logout()
        response = self.client.get(reverse("business:competitors", args=[self.execution.pk]))
        self.assertEqual(response.status_code, 302)

    def test_other_users_business_is_not_found(self):
        self.client.force_login(self.other)
        response = self.client.get(reverse("business:competitors", args=[self.execution.pk]))
        self.assertEqual(response.status_code, 404)

    def test_disabled_flag_hides_the_pages(self):
        FeatureFlag.objects.filter(key="COMPETITOR_MONITORING").update(is_enabled=False)
        response = self.client.get(reverse("business:competitors", args=[self.execution.pk]))
        self.assertEqual(response.status_code, 404)

    def test_add_then_check_now_reads_the_site(self):
        self.client.post(reverse("business:competitor_add", args=[self.execution.pk]),
                         {"name": "Tutor Pro", "website": "tutorpro.example", "check_every_days": "7"})
        competitor = Competitor.objects.get()
        with patch(PUBLIC_PATCH, return_value=True), patch(GET_PATCH, side_effect=site_responder(PAGE_V1)):
            response = self.client.post(reverse("business:competitor_check",
                                                args=[self.execution.pk, competitor.pk]), follow=True)
        self.assertContains(response, "Tutor Pro was read.")
        self.assertEqual(CompetitorSnapshot.objects.filter(competitor=competitor).count(), 1)

    def test_comparison_page_lists_competitors(self):
        service.add_competitor(self.execution, "Tutor Pro", SITE)
        response = self.client.get(reverse("business:competitors", args=[self.execution.pk]))
        self.assertContains(response, "Tutor Pro")
        self.assertContains(response, "Comparison")

    def test_delete_removes_competitor_and_history(self):
        competitor = service.add_competitor(self.execution, "Tutor Pro", SITE)
        self.client.post(reverse("business:competitor_delete", args=[self.execution.pk, competitor.pk]))
        self.assertFalse(Competitor.objects.exists())
        self.assertFalse(CompetitorSnapshot.objects.exists())
