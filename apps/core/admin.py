from django.contrib import admin
from django.shortcuts import redirect
from django.urls import reverse

from .models import FAQ, FeatureFlag, Notification, NavigationItem, PlatformSettings, StaticPage, WebsiteSection, WebsiteSettings


@admin.register(WebsiteSettings)
class WebsiteSettingsAdmin(admin.ModelAdmin):
    fieldsets = (
        ("Branding", {"fields": ("site_name", "tagline", "logo", "favicon")}),
        ("Contact", {"fields": ("contact_email", "contact_phone", "contact_address")}),
        ("Footer and disclaimer", {"fields": ("footer_text", "ai_disclaimer_short")}),
        ("Social links", {"fields": ("social_facebook", "social_x", "social_linkedin", "social_instagram")}),
        ("Search engine metadata", {"fields": ("seo_title", "seo_description")}),
        ("Maintenance", {"fields": ("maintenance_mode", "maintenance_message")}),
        ("Timestamps", {"fields": ("created_at", "updated_at"), "classes": ("collapse",)}),
    )
    readonly_fields = ("created_at", "updated_at")

    def has_add_permission(self, request):
        return not WebsiteSettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False

    def changelist_view(self, request, extra_context=None):
        # Go straight to the single settings record instead of showing a list.
        obj, _ = WebsiteSettings.objects.get_or_create(pk=1)
        return redirect(reverse("admin:core_websitesettings_change", args=[obj.pk]))


@admin.register(WebsiteSection)
class WebsiteSectionAdmin(admin.ModelAdmin):
    list_display = ("title", "section_key", "display_order", "is_active", "updated_at")
    list_editable = ("display_order", "is_active")
    list_filter = ("is_active",)
    search_fields = ("title", "section_key", "subtitle", "body")
    ordering = ("display_order", "id")
    readonly_fields = ("created_at", "updated_at")


@admin.register(NavigationItem)
class NavigationItemAdmin(admin.ModelAdmin):
    list_display = ("label", "location", "url", "display_order", "is_active")
    list_editable = ("display_order", "is_active")
    list_filter = ("location", "is_active")
    search_fields = ("label", "url")
    readonly_fields = ("created_at", "updated_at")


@admin.register(FAQ)
class FAQAdmin(admin.ModelAdmin):
    list_display = ("question", "display_order", "is_active", "updated_at")
    list_editable = ("display_order", "is_active")
    list_filter = ("is_active",)
    search_fields = ("question", "answer")
    readonly_fields = ("created_at", "updated_at")


@admin.register(StaticPage)
class StaticPageAdmin(admin.ModelAdmin):
    list_display = ("title", "slug", "is_active", "last_reviewed_on", "updated_at")
    list_editable = ("is_active",)
    list_filter = ("is_active",)
    prepopulated_fields = {"slug": ("title",)}
    search_fields = ("title", "body")
    readonly_fields = ("created_at", "updated_at")


@admin.register(PlatformSettings)
class PlatformSettingsAdmin(admin.ModelAdmin):
    readonly_fields = ("created_at", "updated_at")

    def has_add_permission(self, request):
        return not PlatformSettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False

    def changelist_view(self, request, extra_context=None):
        obj = PlatformSettings.load()
        return redirect(reverse("admin:core_platformsettings_change", args=[obj.pk]))


@admin.register(FeatureFlag)
class FeatureFlagAdmin(admin.ModelAdmin):
    list_display = ("key", "name", "is_enabled", "updated_at")
    list_editable = ("is_enabled",)
    search_fields = ("key", "name")
    readonly_fields = ("key", "created_at", "updated_at")
    fields = ("key", "name", "description", "is_enabled", "created_at", "updated_at")

    def has_add_permission(self, request):
        # Flags are seeded by management command so keys stay stable.
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    """In-app notifications belong to one user. Superusers can view them for support; nobody edits them here."""

    list_display = ("title", "user", "kind", "is_read", "created_at")
    list_filter = ("kind", "is_read")
    search_fields = ("title", "user__email")
    readonly_fields = [f.name for f in Notification._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser
