import json
from datetime import timedelta

from django import forms
from django.contrib import admin, messages
from django.db.models import Avg, Count, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import path, reverse
from django.utils import timezone
from django.utils.html import format_html

from .models import (
    AIFeatureConfiguration,
    AIGenerationJob,
    AIModel,
    AIProvider,
    AIRequestLog,
    AIResponseSchema,
    AIUsageRecord,
    PromptTemplate,
    PromptVersion,
)
from .services.generation import FeatureUnavailable, run_feature
from .services.limits import GenerationBlocked
from .services.subjects import user_subject
from .services.templating import TemplateError, render_user_prompt
from .services.testing import SAMPLE_SYSTEM, SAMPLE_USER, test_model, test_provider
from .variables import SAMPLE_VARIABLES, find_placeholders

RESULT_TEMPLATE = "admin/ai_engine/result.html"


def _result_page(request, model_admin, title, rows=None, body=None, error=None, action_url=None,
                 action_label="Run", back_url=None):
    context = {
        **model_admin.admin_site.each_context(request),
        "opts": model_admin.model._meta,
        "title": title,
        "rows": rows or [],
        "body": body,
        "error": error,
        "action_url": action_url,
        "action_label": action_label,
        "back_url": back_url or reverse("admin:ai_engine_%s_changelist" % model_admin.model._meta.model_name),
    }
    return render(request, RESULT_TEMPLATE, context)


# ---------------------------------------------------------------------------
# Providers
# ---------------------------------------------------------------------------
class AIProviderForm(forms.ModelForm):
    api_key = forms.CharField(
        required=False,
        label="API key",
        widget=forms.PasswordInput(render_value=False),
        help_text="Enter a new key to replace the stored one. Leave blank to keep it. "
        "Stored encrypted and never shown again.",
    )

    class Meta:
        model = AIProvider
        fields = ["name", "provider_type", "base_url", "auth_type", "api_key", "timeout_seconds",
                  "retry_limit", "is_active"]

    def save(self, commit=True):
        provider = super().save(commit=False)
        key = self.cleaned_data.get("api_key")
        if key:
            provider.set_api_key(key)
        if commit:
            provider.save()
        return provider


@admin.register(AIProvider)
class AIProviderAdmin(admin.ModelAdmin):
    form = AIProviderForm
    list_display = ("name", "provider_type", "base_url", "key_status", "is_active", "last_test_status")
    list_filter = ("provider_type", "is_active")
    search_fields = ("name", "base_url")
    readonly_fields = ("key_status", "last_tested_at", "last_test_ok", "last_test_message", "created_at", "updated_at")
    actions = ["run_connection_test"]

    @admin.display(description="API key")
    def key_status(self, obj):
        return obj.masked_key

    @admin.display(description="Last test")
    def last_test_status(self, obj):
        if obj.last_test_ok is None:
            return "Not tested"
        return "OK" if obj.last_test_ok else "Failed"

    @admin.action(description="Test connection for selected providers")
    def run_connection_test(self, request, queryset):
        for provider in queryset:
            ok, message = test_provider(provider)
            level = messages.SUCCESS if ok else messages.ERROR
            self.message_user(request, f"{provider.name}: {message}", level=level)

    def get_fieldsets(self, request, obj=None):
        return (
            (None, {"fields": ("name", "provider_type", "base_url", "auth_type", "api_key", "key_status")}),
            ("Requests", {"fields": ("timeout_seconds", "retry_limit", "is_active")}),
            ("Last connection test", {"fields": ("last_tested_at", "last_test_ok", "last_test_message")}),
        )


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------
@admin.register(AIModel)
class AIModelAdmin(admin.ModelAdmin):
    list_display = ("display_name", "provider", "api_model_id", "is_active", "is_default", "priority", "test_link")
    list_filter = ("provider", "is_active", "is_default")
    list_editable = ("is_active", "priority")
    search_fields = ("display_name", "api_model_id")
    readonly_fields = ("created_at", "updated_at")

    @admin.display(description="Test")
    def test_link(self, obj):
        if obj.pk is None:
            return "-"
        url = reverse("admin:ai_engine_aimodel_test", args=[obj.pk])
        return format_html('<a href="{}">Run sample prompt</a>', url)

    def get_urls(self):
        custom = [
            path("<int:object_id>/test/", self.admin_site.admin_view(self.test_view),
                 name="ai_engine_aimodel_test"),
        ]
        return custom + super().get_urls()

    def test_view(self, request, object_id):
        model = get_object_or_404(AIModel, pk=object_id)
        self.check_test_permission(request)
        url = reverse("admin:ai_engine_aimodel_test", args=[object_id])
        back = reverse("admin:ai_engine_aimodel_change", args=[object_id])
        if request.method != "POST":
            return _result_page(request, self, f"Test model: {model.display_name}",
                                body="Sends one short sample prompt to this model. This uses provider credits.",
                                action_url=url, action_label="Run sample test", back_url=back)
        result = test_model(model, system=SAMPLE_SYSTEM, user=SAMPLE_USER)
        if not result["ok"]:
            return _result_page(request, self, f"Test model: {model.display_name}",
                                error=f"{result['category']}: {result['detail']}", back_url=back)
        rows = [
            ("Latency", f"{result['latency_ms']} ms"),
            ("Input tokens", result["input_tokens"]),
            ("Output tokens", result["output_tokens"]),
            ("Estimated cost", f"USD {result['cost']}"),
        ]
        return _result_page(request, self, f"Test model: {model.display_name}", rows=rows,
                            body=result["text"], back_url=back)

    def check_test_permission(self, request):
        if not self.has_change_permission(request):
            from django.core.exceptions import PermissionDenied
            raise PermissionDenied


# ---------------------------------------------------------------------------
# Response schemas
# ---------------------------------------------------------------------------
@admin.register(AIResponseSchema)
class AIResponseSchemaAdmin(admin.ModelAdmin):
    list_display = ("identifier", "description", "version", "is_active")
    list_filter = ("is_active",)
    search_fields = ("identifier", "description")
    readonly_fields = ("created_at", "updated_at")


# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------
class PromptVersionInline(admin.TabularInline):
    model = PromptVersion
    extra = 0
    can_delete = False
    fields = ("version_number", "created_at", "restore_link")
    readonly_fields = ("version_number", "created_at", "restore_link")

    def has_add_permission(self, request, obj=None):
        return False

    @admin.display(description="Restore")
    def restore_link(self, obj):
        if obj.pk is None:
            return "-"
        url = reverse("admin:ai_engine_promptversion_restore", args=[obj.pk])
        return format_html('<a href="{}">Restore this version</a>', url)


@admin.register(PromptTemplate)
class PromptTemplateAdmin(admin.ModelAdmin):
    list_display = ("identifier", "name", "feature_category", "version", "is_active", "preview_link")
    list_filter = ("feature_category", "is_active")
    search_fields = ("identifier", "name", "user_prompt_template")
    readonly_fields = ("version", "created_at", "updated_at")
    inlines = [PromptVersionInline]
    actions = ["duplicate_prompts"]

    fieldsets = (
        (None, {"fields": ("name", "identifier", "feature_category", "is_active", "version")}),
        ("Prompt text", {"fields": ("system_prompt", "user_prompt_template", "supported_variables"),
                         "description": "Placeholders look like {{business_name}}. Allowed variables are listed "
                                        "in the help text of Supported variables."}),
        ("Timestamps", {"fields": ("created_at", "updated_at"), "classes": ("collapse",)}),
    )

    @admin.display(description="Preview")
    def preview_link(self, obj):
        if obj.pk is None:
            return "-"
        return format_html('<a href="{}">Preview / test</a>',
                           reverse("admin:ai_engine_prompttemplate_preview", args=[obj.pk]))

    def get_urls(self):
        custom = [
            path("<int:object_id>/preview/", self.admin_site.admin_view(self.preview_view),
                 name="ai_engine_prompttemplate_preview"),
            path("<int:object_id>/test/", self.admin_site.admin_view(self.test_view),
                 name="ai_engine_prompttemplate_test"),
        ]
        return custom + super().get_urls()

    def preview_view(self, request, object_id):
        prompt = get_object_or_404(PromptTemplate, pk=object_id)
        back = reverse("admin:ai_engine_prompttemplate_change", args=[object_id])
        used = sorted(find_placeholders(prompt.user_prompt_template))
        sample = {name: SAMPLE_VARIABLES.get(name, "") for name in used}
        try:
            rendered = render_user_prompt(prompt.user_prompt_template, sample, prompt.supported_variables)
        except TemplateError as exc:
            return _result_page(request, self, f"Preview: {prompt.identifier}", error=str(exc), back_url=back)
        test_url = reverse("admin:ai_engine_prompttemplate_test", args=[object_id])
        return _result_page(
            request, self, f"Preview: {prompt.identifier}",
            rows=[("Variables used", ", ".join(used) or "none"), ("Version", prompt.version)],
            body="SYSTEM PROMPT\n" + prompt.system_prompt + "\n\nUSER PROMPT\n" + rendered,
            back_url=back, action_url=test_url, action_label="Run test with sample inputs",
        )

    def test_view(self, request, object_id):
        prompt = get_object_or_404(PromptTemplate, pk=object_id)
        back = reverse("admin:ai_engine_prompttemplate_change", args=[object_id])
        feature = prompt.features.select_related("prompt_template").first()
        if feature is None:
            return _result_page(request, self, f"Test: {prompt.identifier}",
                                error="Assign this prompt to a feature configuration before testing.", back_url=back)
        if request.method != "POST":
            return _result_page(request, self, f"Test: {prompt.identifier}",
                                body=f"Runs feature {feature.name} with sample inputs through its primary model. "
                                     "This uses provider credits and is not counted in user limits.",
                                action_url=reverse("admin:ai_engine_prompttemplate_test", args=[object_id]),
                                action_label="Run test", back_url=back)
        return _run_feature_test(request, self, feature, back)

    @admin.action(description="Duplicate selected prompts")
    def duplicate_prompts(self, request, queryset):
        for prompt in queryset:
            suffix = 1
            new_identifier = f"{prompt.identifier}_COPY"
            while PromptTemplate.objects.filter(identifier=new_identifier).exists():
                suffix += 1
                new_identifier = f"{prompt.identifier}_COPY{suffix}"
            PromptTemplate.objects.create(
                name=f"{prompt.name} (copy)",
                identifier=new_identifier,
                feature_category=prompt.feature_category,
                system_prompt=prompt.system_prompt,
                user_prompt_template=prompt.user_prompt_template,
                supported_variables=prompt.supported_variables,
                is_active=False,
            )
        self.message_user(request, "Copies were created as inactive prompts.", messages.SUCCESS)


@admin.register(PromptVersion)
class PromptVersionAdmin(admin.ModelAdmin):
    list_display = ("template", "version_number", "created_at")
    readonly_fields = ("template", "version_number", "system_prompt", "user_prompt_template",
                       "supported_variables", "created_at", "updated_at")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def get_urls(self):
        custom = [
            path("<int:object_id>/restore/", self.admin_site.admin_view(self.restore_view),
                 name="ai_engine_promptversion_restore"),
        ]
        return custom + super().get_urls()

    def restore_view(self, request, object_id):
        version = get_object_or_404(PromptVersion, pk=object_id)
        back = reverse("admin:ai_engine_prompttemplate_change", args=[version.template_id])
        if not self.has_view_permission(request):
            from django.core.exceptions import PermissionDenied
            raise PermissionDenied
        if request.method == "POST":
            version.template.restore_version(version)
            messages.success(request, f"Restored version {version.version_number}. It is now the current version.")
            return redirect(back)
        return _result_page(
            request, self, f"Restore {version}",
            body=f"This copies version {version.version_number} into the live prompt as a new version. "
                 "The current text is kept in history.",
            action_url=reverse("admin:ai_engine_promptversion_restore", args=[object_id]),
            action_label="Restore this version", back_url=back,
        )


# ---------------------------------------------------------------------------
# Feature configurations
# ---------------------------------------------------------------------------
@admin.register(AIFeatureConfiguration)
class AIFeatureConfigurationAdmin(admin.ModelAdmin):
    list_display = ("name", "identifier", "primary_model", "fallback_model", "is_enabled", "test_link")
    list_filter = ("is_enabled",)
    search_fields = ("name", "identifier")
    readonly_fields = ("created_at", "updated_at")
    actions = ["enable_selected", "disable_selected"]

    @admin.action(description="Enable selected features")
    def enable_selected(self, request, queryset):
        enabled, skipped = 0, 0
        for feature in queryset.select_related("primary_model"):
            if feature.primary_model_id is None:
                skipped += 1  # a feature cannot run without a primary model
                continue
            if not feature.is_enabled:
                feature.is_enabled = True
                feature.save(update_fields=["is_enabled", "updated_at"])
                enabled += 1
        self.message_user(request, f"Enabled {enabled} feature(s).")
        if skipped:
            self.message_user(request, f"{skipped} feature(s) were not enabled because they have no primary model.",
                              level=30)

    @admin.action(description="Disable selected features")
    def disable_selected(self, request, queryset):
        disabled = 0
        for feature in queryset:
            if feature.is_enabled:
                feature.is_enabled = False
                feature.save(update_fields=["is_enabled", "updated_at"])
                disabled += 1
        self.message_user(request, f"Disabled {disabled} feature(s).")

    @admin.display(description="Test")
    def test_link(self, obj):
        if obj.pk is None:
            return "-"
        return format_html('<a href="{}">Run with sample inputs</a>',
                           reverse("admin:ai_engine_aifeatureconfiguration_test", args=[obj.pk]))

    def get_urls(self):
        custom = [
            path("<int:object_id>/test/", self.admin_site.admin_view(self.test_view),
                 name="ai_engine_aifeatureconfiguration_test"),
        ]
        return custom + super().get_urls()

    def test_view(self, request, object_id):
        feature = get_object_or_404(AIFeatureConfiguration, pk=object_id)
        back = reverse("admin:ai_engine_aifeatureconfiguration_change", args=[object_id])
        if not self.has_change_permission(request):
            from django.core.exceptions import PermissionDenied
            raise PermissionDenied
        if request.method != "POST":
            return _result_page(
                request, self, f"Test: {feature.name}",
                body="Runs this feature with sample inputs, validates the result against its schema, and "
                     "shows the output. Works even while the feature is disabled. Uses provider credits.",
                action_url=reverse("admin:ai_engine_aifeatureconfiguration_test", args=[object_id]),
                action_label="Run test", back_url=back,
            )
        return _run_feature_test(request, self, feature, back)


def _run_feature_test(request, model_admin, feature, back):
    subject = user_subject(request.user)
    try:
        job = run_feature(feature.identifier, dict(SAMPLE_VARIABLES), subject, owner=request.user,
                          enforce_limits=False, require_enabled=False)
    except (FeatureUnavailable, GenerationBlocked) as exc:
        return _result_page(request, model_admin, f"Test: {feature.name}", error=str(exc), back_url=back)
    rows = [
        ("Status", job.get_status_display()),
        ("Attempts", job.attempts),
        ("Final model", str(job.final_model) if job.final_model else "none"),
        ("Prompt version", job.prompt_version_number),
    ]
    if job.status == AIGenerationJob.Status.FAILED:
        return _result_page(request, model_admin, f"Test: {feature.name}", rows=rows,
                            error=f"{job.error_category}: {job.error_message}", back_url=back)
    body = json.dumps(job.result, indent=2, ensure_ascii=False)
    return _result_page(request, model_admin, f"Test: {feature.name}", rows=rows, body=body, back_url=back)


# ---------------------------------------------------------------------------
# Logs, jobs and usage
# ---------------------------------------------------------------------------
@admin.register(AIRequestLog)
class AIRequestLogAdmin(admin.ModelAdmin):
    change_list_template = "admin/ai_engine/airequestlog/change_list.html"
    list_display = ("created_at", "feature_identifier", "model_id_text", "role", "outcome",
                    "error_category", "latency_ms", "estimated_cost", "is_guest")
    list_filter = ("outcome", "feature_identifier", "is_guest", "role", "provider_type")
    search_fields = ("model_id_text", "error_category")
    date_hierarchy = "created_at"

    readonly_fields = [f.name for f in AIRequestLog._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def get_urls(self):
        custom = [
            path("dashboard/", self.admin_site.admin_view(self.dashboard_view),
                 name="ai_engine_airequestlog_dashboard"),
        ]
        return custom + super().get_urls()

    def dashboard_view(self, request):
        since = timezone.now() - timedelta(days=30)
        logs = AIRequestLog.objects.filter(created_at__gte=since)
        jobs = AIGenerationJob.objects.filter(created_at__gte=since)
        log_totals = logs.aggregate(
            attempts=Count("id"),
            input_tokens=Sum("input_tokens"),
            output_tokens=Sum("output_tokens"),
            cost=Sum("estimated_cost"),
            latency=Avg("latency_ms"),
        )
        job_totals = jobs.aggregate(
            total=Count("id"),
            succeeded=Count("id", filter=Q(status=AIGenerationJob.Status.SUCCEEDED)),
            failed=Count("id", filter=Q(status=AIGenerationJob.Status.FAILED)),
            guest=Count("id", filter=Q(subject_key__startswith="guest:")),
            registered=Count("id", filter=~Q(subject_key__startswith="guest:")),
        )
        context = {
            **self.admin_site.each_context(request),
            "opts": self.model._meta,
            "title": "AI usage dashboard (last 30 days)",
            "job_totals": job_totals,
            "log_totals": log_totals,
            "top_models": logs.values("model_id_text").annotate(n=Count("id")).order_by("-n")[:5],
            "top_features": logs.values("feature_identifier").annotate(n=Count("id")).order_by("-n")[:5],
            "back_url": reverse("admin:ai_engine_airequestlog_changelist"),
        }
        return render(request, "admin/ai_engine/usage_dashboard.html", context)


@admin.register(AIGenerationJob)
class AIGenerationJobAdmin(admin.ModelAdmin):
    list_display = ("id", "feature_identifier", "status", "owner", "subject_key", "attempts", "created_at")
    list_filter = ("status", "feature_identifier")
    search_fields = ("subject_key", "owner__email")
    readonly_fields = [f.name for f in AIGenerationJob._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        # Deleting a job removes the only copy of a user's requested inputs. Keep it to superusers.
        return request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        # Jobs hold users' business information. Restrict to superusers.
        return request.user.is_superuser


@admin.register(AIUsageRecord)
class AIUsageRecordAdmin(admin.ModelAdmin):
    list_display = ("usage_date", "subject_key", "feature_identifier", "count")
    list_filter = ("feature_identifier", "usage_date")
    search_fields = ("subject_key",)
    readonly_fields = [f.name for f in AIUsageRecord._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
