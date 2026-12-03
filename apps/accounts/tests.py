from django.contrib.auth import get_user_model
from django.core import mail
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from .models import UserProfile

User = get_user_model()

STRONG_PASSWORD = "Sturdy-Pass-2026"


@override_settings(SITE_BASE_URL="http://testserver")
class AccountFlowTests(TestCase):
    def setUp(self):
        self.client = Client()

    def registration_payload(self, **overrides):
        data = {
            "first_name": "Diya",
            "last_name": "Sharma",
            "email": "Diya@Example.com",
            "password1": STRONG_PASSWORD,
            "password2": STRONG_PASSWORD,
        }
        data.update(overrides)
        return data

    def test_registration_creates_user_profile_and_logs_in(self):
        response = self.client.post(reverse("accounts:register"), self.registration_payload())
        self.assertRedirects(response, reverse("accounts:dashboard"))
        user = User.objects.get(email="diya@example.com")
        self.assertTrue(UserProfile.objects.filter(user=user).exists())
        self.assertEqual(self.client.session["_auth_user_id"], str(user.pk))

    def test_password_is_hashed(self):
        self.client.post(reverse("accounts:register"), self.registration_payload())
        user = User.objects.get(email="diya@example.com")
        self.assertNotEqual(user.password, STRONG_PASSWORD)
        self.assertTrue(user.check_password(STRONG_PASSWORD))

    def test_duplicate_email_is_rejected_case_insensitively(self):
        User.objects.create_user(email="diya@example.com", password=STRONG_PASSWORD)
        response = self.client.post(reverse("accounts:register"), self.registration_payload())
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "An account with this email already exists.")
        self.assertEqual(User.objects.count(), 1)

    def test_mismatched_passwords_are_rejected(self):
        response = self.client.post(
            reverse("accounts:register"),
            self.registration_payload(password2="Different-Pass-2026"),
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "The two passwords do not match.")
        self.assertFalse(User.objects.exists())

    def test_weak_password_is_rejected(self):
        response = self.client.post(
            reverse("accounts:register"),
            self.registration_payload(password1="password", password2="password"),
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.exists())

    def test_login_with_email_and_password(self):
        User.objects.create_user(email="user@example.com", password=STRONG_PASSWORD)
        response = self.client.post(
            reverse("accounts:login"),
            {"username": "user@example.com", "password": STRONG_PASSWORD},
        )
        self.assertRedirects(response, reverse("accounts:dashboard"), fetch_redirect_response=False)

    def test_wrong_password_shows_generic_error(self):
        User.objects.create_user(email="user@example.com", password=STRONG_PASSWORD)
        response = self.client.post(
            reverse("accounts:login"),
            {"username": "user@example.com", "password": "wrong-password-here"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Enter a valid email address and password.")

    def test_logout_requires_post(self):
        User.objects.create_user(email="user@example.com", password=STRONG_PASSWORD)
        self.client.login(username="user@example.com", password=STRONG_PASSWORD)
        self.assertEqual(self.client.get(reverse("accounts:logout")).status_code, 405)
        self.client.post(reverse("accounts:logout"))
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_dashboard_requires_login(self):
        response = self.client.get(reverse("accounts:dashboard"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("accounts:login"), response["Location"])

    def test_private_pages_are_marked_noindex(self):
        User.objects.create_user(email="user@example.com", password=STRONG_PASSWORD)
        self.client.login(username="user@example.com", password=STRONG_PASSWORD)
        response = self.client.get(reverse("accounts:dashboard"))
        self.assertContains(response, 'name="robots" content="noindex, nofollow"')

    def test_profile_update_saves_name_and_profile_fields(self):
        user = User.objects.create_user(email="user@example.com", password=STRONG_PASSWORD)
        self.client.login(username="user@example.com", password=STRONG_PASSWORD)
        response = self.client.post(reverse("accounts:profile"), {
            "first_name": "Asha",
            "last_name": "Rao",
            "phone": "9999999999",
            "country": "India",
            "state": "Maharashtra",
            "city": "Pune",
        })
        self.assertRedirects(response, reverse("accounts:profile"))
        user.refresh_from_db()
        user.profile.refresh_from_db()
        self.assertEqual(user.first_name, "Asha")
        self.assertEqual(user.profile.city, "Pune")

    def test_password_reset_sends_email_without_revealing_accounts(self):
        User.objects.create_user(email="user@example.com", password=STRONG_PASSWORD)
        response = self.client.post(reverse("accounts:password_reset"), {"email": "user@example.com"})
        self.assertRedirects(response, reverse("accounts:password_reset_done"))
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("/reset/", mail.outbox[0].body)

        response = self.client.post(reverse("accounts:password_reset"), {"email": "nobody@example.com"})
        self.assertRedirects(response, reverse("accounts:password_reset_done"))
        self.assertEqual(len(mail.outbox), 1)


class UserModelTests(TestCase):
    def test_create_user_requires_email(self):
        with self.assertRaises(ValueError):
            User.objects.create_user(email="", password=STRONG_PASSWORD)

    def test_email_is_normalised_to_lowercase(self):
        user = User.objects.create_user(email="Mixed@Case.COM", password=STRONG_PASSWORD)
        self.assertEqual(user.email, "mixed@case.com")

    def test_superuser_flags(self):
        admin_user = User.objects.create_superuser(email="admin@example.com", password=STRONG_PASSWORD)
        self.assertTrue(admin_user.is_staff)
        self.assertTrue(admin_user.is_superuser)

    def test_profile_created_automatically(self):
        user = User.objects.create_user(email="auto@example.com", password=STRONG_PASSWORD)
        self.assertTrue(UserProfile.objects.filter(user=user).exists())
