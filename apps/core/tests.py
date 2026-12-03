from io import StringIO

from django.core import mail
from django.core.cache import cache
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from .models import FAQ, NavigationItem, StaticPage, WebsiteSection, WebsiteSettings


def update_site_settings(**values):
    """Change singleton settings through save() so the cache is invalidated."""
    site = WebsiteSettings.load()
    for field, value in values.items():
        setattr(site, field, value)
    site.save()


class CachedTestCase(TestCase):
    def setUp(self):
        super().setUp()
        cache.clear()


class SeedingTests(CachedTestCase):
    def test_seed_creates_content_and_is_idempotent(self):
        call_command("seed_website_content", stdout=StringIO())
        counts_after_first = (
            NavigationItem.objects.count(),
            WebsiteSection.objects.count(),
            FAQ.objects.count(),
            StaticPage.objects.count(),
        )
        self.assertGreater(counts_after_first[0], 0)
        self.assertEqual(WebsiteSection.objects.filter(section_key="hero").count(), 1)

        out = StringIO()
        call_command("seed_website_content", stdout=out)
        counts_after_second = (
            NavigationItem.objects.count(),
            WebsiteSection.objects.count(),
            FAQ.objects.count(),
            StaticPage.objects.count(),
        )
        self.assertEqual(counts_after_first, counts_after_second)
        self.assertIn("0 created", out.getvalue())

    def test_seed_keeps_admin_edits_unless_forced(self):
        call_command("seed_website_content", stdout=StringIO())
        hero = WebsiteSection.objects.get(section_key="hero")
        hero.title = "Edited in admin"
        hero.save()

        call_command("seed_website_content", stdout=StringIO())
        hero.refresh_from_db()
        self.assertEqual(hero.title, "Edited in admin")

        call_command("seed_website_content", "--force-update", stdout=StringIO())
        hero.refresh_from_db()
        self.assertNotEqual(hero.title, "Edited in admin")


class WebsiteSettingsTests(CachedTestCase):
    def test_singleton_always_uses_pk_one_and_cannot_be_deleted(self):
        settings_obj = WebsiteSettings.load()
        self.assertEqual(settings_obj.pk, 1)
        settings_obj.delete()
        self.assertTrue(WebsiteSettings.objects.filter(pk=1).exists())


@override_settings(SITE_BASE_URL="http://testserver")
class PublicPagesTests(CachedTestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_website_content", stdout=StringIO())

    def setUp(self):
        self.client = Client()

    def test_home_renders_seeded_content(self):
        response = self.client.get(reverse("core:home"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Turn Your Business Idea Into Reality.")
        self.assertContains(response, "Discover Ideas")
        self.assertContains(response, "Validate Idea")
        self.assertContains(response, "Generate Roadmap")
        self.assertContains(response, 'rel="canonical"')
        self.assertContains(response, 'name="robots" content="index, follow"')

    def test_home_shows_only_active_sections(self):
        WebsiteSection.objects.filter(section_key="benefits").update(is_active=False)
        response = self.client.get(reverse("core:home"))
        self.assertNotContains(response, "Why plan with Dovix Idea Bank")

    def test_about_and_policy_pages_render(self):
        for name in ["core:about", "core:privacy", "core:terms", "core:ai_disclaimer"]:
            response = self.client.get(reverse(name))
            self.assertEqual(response.status_code, 200, name)

    def test_inactive_or_unknown_static_page_returns_404(self):
        StaticPage.objects.filter(slug="about").update(is_active=False)
        self.assertEqual(self.client.get(reverse("core:about")).status_code, 404)
        self.assertEqual(self.client.get("/pages/does-not-exist/").status_code, 404)

    def test_security_headers_present(self):
        response = self.client.get(reverse("core:home"))
        self.assertEqual(response["X-Frame-Options"], "DENY")
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")

    def test_robots_and_sitemap(self):
        robots = self.client.get("/robots.txt")
        self.assertEqual(robots.status_code, 200)
        body = robots.content.decode()
        self.assertIn("Disallow: /dashboard/", body)
        self.assertIn("Sitemap: http://testserver/sitemap.xml", body)

        sitemap = self.client.get("/sitemap.xml")
        self.assertEqual(sitemap.status_code, 200)
        self.assertContains(sitemap, "http://testserver/about/")
        self.assertNotContains(sitemap, "/dashboard/")
        self.assertNotContains(sitemap, "/login/")


@override_settings(SITE_BASE_URL="http://testserver")
class ContactFormTests(CachedTestCase):
    def setUp(self):
        super().setUp()
        call_command("seed_website_content", stdout=StringIO())
        update_site_settings(contact_email="team@example.com")

    def valid_payload(self, **overrides):
        data = {
            "name": "Test Visitor",
            "email": "visitor@example.com",
            "subject": "Question",
            "message": "I would like to know more about the roadmap.",
            "website": "",
        }
        data.update(overrides)
        return data

    def test_valid_submission_sends_email(self):
        response = self.client.post(reverse("core:contact"), self.valid_payload(), follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["team@example.com"])
        self.assertContains(response, "Thank you. Your message has been sent.")

    def test_honeypot_blocks_submission(self):
        self.client.post(reverse("core:contact"), self.valid_payload(website="http://spam.example"))
        self.assertEqual(len(mail.outbox), 0)

    def test_short_message_is_rejected(self):
        response = self.client.post(reverse("core:contact"), self.valid_payload(message="hi"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(mail.outbox), 0)
        self.assertContains(response, "Ensure this value has at least 10 characters")


@override_settings(SITE_BASE_URL="http://testserver")
class MaintenanceModeTests(CachedTestCase):
    def setUp(self):
        super().setUp()
        call_command("seed_website_content", stdout=StringIO())
        update_site_settings(maintenance_mode=True)

    def test_public_pages_show_maintenance_notice(self):
        response = self.client.get(reverse("core:home"))
        self.assertEqual(response.status_code, 503)
        self.assertContains(response, "Scheduled maintenance", status_code=503)

    def test_admin_login_page_remains_accessible(self):
        response = self.client.get("/admin/login/")
        self.assertEqual(response.status_code, 200)
