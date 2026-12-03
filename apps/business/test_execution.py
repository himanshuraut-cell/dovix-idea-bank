from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import Client, TestCase
from django.urls import reverse

from apps.core.flags import is_enabled
from apps.core.models import FeatureFlag

from .execution_logic import add_department, start_execution, update_department
from .models import BusinessDepartment, BusinessExecution, BusinessSector, DepartmentTemplate, Roadmap

User = get_user_model()
PASSWORD = "Sturdy-Pass-2026"


class ExecutionTestCase(TestCase):
    def setUp(self):
        call_command("seed_phase2_defaults", stdout=StringIO())
        self.user = User.objects.create_user(email="owner@example.com", password=PASSWORD)
        self.other = User.objects.create_user(email="other@example.com", password=PASSWORD)
        self.client.force_login(self.user)

    def make_roadmap(self, owner=None, title="Tutor Connect", status=Roadmap.Status.COMPLETED, industry="Education"):
        owner = owner or self.user
        return Roadmap.objects.create(
            owner=owner, subject_key=f"user:{owner.pk}", title=title,
            inputs={"industry": industry, "country": "India", "business_type": "Online",
                    "business_description": "A tutor marketplace for school students."},
            status=status,
        )

    def set_flag(self, key, enabled):
        FeatureFlag.objects.filter(key=key).update(is_enabled=enabled)


class FlagTests(ExecutionTestCase):
    def test_flag_helper_fails_closed_for_unknown_key(self):
        self.assertFalse(is_enabled("NO_SUCH_FLAG"))

    def test_disabled_execution_feature_is_404_even_by_direct_url(self):
        roadmap = self.make_roadmap()
        self.set_flag("BUSINESS_EXECUTION", False)
        self.assertEqual(self.client.get(reverse("business:execution_start", args=[roadmap.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("business:execution_create", args=[roadmap.pk])).status_code, 404)

    def test_disabled_department_feature_blocks_department_changes(self):
        roadmap = self.make_roadmap()
        execution, _ = start_execution(roadmap, self.user)
        self.set_flag("DEPARTMENT_PROGRESS", False)
        response = self.client.post(reverse("business:department_add", args=[execution.pk]), {"name": "Ops"})
        self.assertEqual(response.status_code, 404)
        self.assertFalse(execution.departments.filter(name="Ops").exists())

    def test_seeded_flags_match_plan(self):
        self.assertTrue(FeatureFlag.objects.get(key="BUSINESS_EXECUTION").is_enabled)
        self.assertFalse(FeatureFlag.objects.get(key="AUTOMATIC_DAILY_PLANS").is_enabled)


class StartExecutionTests(ExecutionTestCase):
    def test_confirmation_page_shows_roadmap_details(self):
        roadmap = self.make_roadmap()
        response = self.client.get(reverse("business:execution_start", args=[roadmap.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Tutor Connect")
        self.assertContains(response, "Confirm and start")

    def test_confirm_creates_workspace_with_default_departments(self):
        roadmap = self.make_roadmap()
        response = self.client.post(reverse("business:execution_create", args=[roadmap.pk]))
        execution = BusinessExecution.objects.get(roadmap=roadmap)
        self.assertRedirects(response, reverse("business:execution_workspace", args=[execution.pk]))
        self.assertEqual(execution.owner, self.user)
        self.assertEqual(execution.departments.count(), DepartmentTemplate.objects.filter(is_active=True).count())
        self.assertTrue(execution.departments.filter(name="Finance").exists())

    def test_repeated_submissions_do_not_duplicate_workspace(self):
        roadmap = self.make_roadmap()
        for _ in range(3):
            self.client.post(reverse("business:execution_create", args=[roadmap.pk]))
        self.assertEqual(BusinessExecution.objects.filter(roadmap=roadmap).count(), 1)
        departments = BusinessDepartment.objects.filter(execution__roadmap=roadmap)
        self.assertEqual(departments.values("name").distinct().count(), departments.count())

    def test_start_page_redirects_to_existing_workspace(self):
        roadmap = self.make_roadmap()
        execution, _ = start_execution(roadmap, self.user)
        response = self.client.get(reverse("business:execution_start", args=[roadmap.pk]))
        self.assertRedirects(response, reverse("business:execution_workspace", args=[execution.pk]))

    def test_unfinished_roadmap_cannot_start(self):
        roadmap = self.make_roadmap(status=Roadmap.Status.GENERATING)
        response = self.client.get(reverse("business:execution_start", args=[roadmap.pk]), follow=True)
        self.assertContains(response, "Finish generating the roadmap")
        self.assertFalse(BusinessExecution.objects.exists())

    def test_partially_generated_roadmap_can_start(self):
        roadmap = self.make_roadmap(status=Roadmap.Status.PARTIAL)
        self.client.post(reverse("business:execution_create", args=[roadmap.pk]))
        self.assertTrue(BusinessExecution.objects.filter(roadmap=roadmap).exists())

    def test_guest_is_sent_to_login(self):
        roadmap = self.make_roadmap()
        guest = Client()
        response = guest.get(reverse("business:execution_start", args=[roadmap.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("accounts:login"), response["Location"])

    def test_launch_date_before_start_date_is_rejected(self):
        roadmap = self.make_roadmap()
        response = self.client.post(reverse("business:execution_create", args=[roadmap.pk]),
                                    {"business_start_date": "2027-03-01", "target_launch_date": "2027-02-01"},
                                    follow=True)
        self.assertContains(response, "cannot be before the start date")
        self.assertFalse(BusinessExecution.objects.exists())

    def test_sector_restricted_template_only_for_its_sector(self):
        healthcare = BusinessSector.objects.get_or_create(name="Healthcare")[0]
        template = DepartmentTemplate.objects.create(name="Clinical Quality", display_order=999)
        template.sectors.add(healthcare)
        education_roadmap = self.make_roadmap(industry="Education")
        execution, _ = start_execution(education_roadmap, self.user)
        self.assertFalse(execution.departments.filter(name="Clinical Quality").exists())

        health_roadmap = self.make_roadmap(title="Clinic", industry="Healthcare")
        health_execution, _ = start_execution(health_roadmap, self.user)
        self.assertTrue(health_execution.departments.filter(name="Clinical Quality").exists())


class IsolationTests(ExecutionTestCase):
    def test_each_roadmap_has_its_own_workspace(self):
        first = self.make_roadmap(title="First")
        second = self.make_roadmap(title="Second")
        a, _ = start_execution(first, self.user)
        b, _ = start_execution(second, self.user)
        self.assertNotEqual(a.pk, b.pk)
        add_department(a, "Only In First")
        self.assertFalse(b.departments.filter(name="Only In First").exists())
        self.assertNotContains(self.client.get(reverse("business:execution_workspace", args=[b.pk])),
                               "Only In First")

    def test_other_user_cannot_see_or_change_workspace(self):
        roadmap = self.make_roadmap()
        execution, _ = start_execution(roadmap, self.user)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(reverse("business:execution_workspace", args=[execution.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("business:department_add", args=[execution.pk]),
                                          {"name": "Hijack"}).status_code, 404)
        self.assertEqual(self.client.get(reverse("business:execution_start", args=[roadmap.pk])).status_code, 404)

    def test_other_user_cannot_start_someone_elses_roadmap(self):
        roadmap = self.make_roadmap()
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(reverse("business:execution_create", args=[roadmap.pk])).status_code, 404)
        self.assertFalse(BusinessExecution.objects.exists())

    def test_department_from_another_business_is_404(self):
        first, _ = start_execution(self.make_roadmap(title="A"), self.user)
        second, _ = start_execution(self.make_roadmap(title="B"), self.user)
        foreign = second.departments.first()
        response = self.client.post(
            reverse("business:department_update", args=[first.pk, foreign.pk]),
            {"name": "Renamed"},
        )
        self.assertEqual(response.status_code, 404)
        foreign.refresh_from_db()
        self.assertNotEqual(foreign.name, "Renamed")


class DepartmentManagementTests(ExecutionTestCase):
    def setUp(self):
        super().setUp()
        self.execution, _ = start_execution(self.make_roadmap(), self.user)

    def test_add_custom_department(self):
        self.client.post(reverse("business:department_add", args=[self.execution.pk]),
                         {"name": "Community", "icon_class": "fa-solid fa-people-group",
                          "objectives": "Build a local network"})
        department = self.execution.departments.get(name="Community")
        self.assertTrue(department.is_custom)
        self.assertEqual(department.objective_list, ["Build a local network"])

    def test_duplicate_name_is_refused(self):
        response = self.client.post(reverse("business:department_add", args=[self.execution.pk]),
                                    {"name": "finance"}, follow=True)
        self.assertContains(response, "already has a department with that name")

    def test_icon_must_be_font_awesome_class(self):
        response = self.client.post(reverse("business:department_add", args=[self.execution.pk]),
                                    {"name": "Bad", "icon_class": "<script>"}, follow=True)
        self.assertContains(response, "Use a Font Awesome class")
        self.assertFalse(self.execution.departments.filter(name="Bad").exists())

    def test_rename_keeps_uniqueness(self):
        department = self.execution.departments.get(name="Sales")
        with self.assertRaises(Exception):
            update_department(department, "Finance")

    def test_archive_and_restore(self):
        department = self.execution.departments.get(name="Legal & Compliance")
        url = reverse("business:department_archive", args=[self.execution.pk, department.pk])
        self.client.post(url, {"action": "archive"})
        department.refresh_from_db()
        self.assertEqual(department.status, BusinessDepartment.Status.ARCHIVED)
        self.client.post(url, {"action": "restore"})
        department.refresh_from_db()
        self.assertEqual(department.status, BusinessDepartment.Status.ACTIVE)

    def test_departments_are_listed_by_status(self):
        response = self.client.get(reverse("business:execution_workspace", args=[self.execution.pk]))
        self.assertEqual(len(response.context["active_departments"]), 12)
        self.assertEqual(response.context["archived_departments"], [])


class RoadmapEntryPointTests(ExecutionTestCase):
    def test_start_button_on_completed_roadmap(self):
        roadmap = self.make_roadmap()
        response = self.client.get(reverse("business:roadmap_detail", args=[roadmap.pk]))
        self.assertContains(response, "Start business execution")

    def test_button_links_to_workspace_once_started(self):
        roadmap = self.make_roadmap()
        execution, _ = start_execution(roadmap, self.user)
        response = self.client.get(reverse("business:roadmap_detail", args=[roadmap.pk]))
        self.assertContains(response, "Open business workspace")
        self.assertContains(response, reverse("business:execution_workspace", args=[execution.pk]))

    def test_button_hidden_when_flag_off(self):
        roadmap = self.make_roadmap()
        self.set_flag("BUSINESS_EXECUTION", False)
        response = self.client.get(reverse("business:roadmap_detail", args=[roadmap.pk]))
        self.assertNotContains(response, "Start business execution")


class SeedAndAdminTests(ExecutionTestCase):
    def test_seed_is_idempotent(self):
        before = (FeatureFlag.objects.count(), DepartmentTemplate.objects.count())
        call_command("seed_phase2_defaults", stdout=StringIO())
        self.assertEqual(before, (FeatureFlag.objects.count(), DepartmentTemplate.objects.count()))

    def test_seed_keeps_admin_edits(self):
        template = DepartmentTemplate.objects.get(name="Finance")
        template.description = "Edited in admin"
        template.save()
        call_command("seed_phase2_defaults", stdout=StringIO())
        template.refresh_from_db()
        self.assertEqual(template.description, "Edited in admin")

    def test_superuser_can_view_execution_admin_staff_cannot(self):
        roadmap = self.make_roadmap()
        start_execution(roadmap, self.user)
        superuser = User.objects.create_superuser(email="root@example.com", password=PASSWORD)
        self.client.force_login(superuser)
        self.assertEqual(self.client.get(reverse("admin:business_businessexecution_changelist")).status_code, 200)
        staff = User.objects.create_user(email="staffx@example.com", password=PASSWORD, is_staff=True)
        self.client.force_login(staff)
        self.assertEqual(self.client.get(reverse("admin:business_businessexecution_changelist")).status_code, 403)
