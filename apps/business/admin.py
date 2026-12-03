from django.contrib import admin

from .models import (
    BusinessAudit,
    BusinessGap,
    BusinessGapActivity,
    FinancialScenario,
    GapCategory,
    ScenarioPreset,
    Competitor,
    CompetitorAnalysis,
    CompetitorChange,
    CompetitorSnapshot,
    MonitoringSettings,
    DepartmentConversation,
    DepartmentMessage,
    DepartmentWork,
    VirtualDepartment,
    BudgetRange,
    BusinessDepartment,
    BusinessExecution,
    BusinessIdea,
    BusinessSector,
    BusinessType,
    BusinessValidation,
    Country,
    DepartmentTemplate,
    ExperienceLevel,
    Roadmap,
    Task,
    TaskActivity,
    TaskDependency,
    TaskGenerationJob,
    TaskPriorityWeight,
)


class LookupAdmin(admin.ModelAdmin):
    list_display = ("name", "display_order", "is_active")
    list_editable = ("display_order", "is_active")
    list_filter = ("is_active",)
    search_fields = ("name",)
    readonly_fields = ("created_at", "updated_at")


@admin.register(BusinessSector)
class BusinessSectorAdmin(LookupAdmin):
    pass


@admin.register(BusinessType)
class BusinessTypeAdmin(LookupAdmin):
    pass


@admin.register(Country)
class CountryAdmin(LookupAdmin):
    pass


@admin.register(ExperienceLevel)
class ExperienceLevelAdmin(LookupAdmin):
    pass


@admin.register(BudgetRange)
class BudgetRangeAdmin(LookupAdmin):
    list_display = ("name", "currency_code", "min_amount", "max_amount", "display_order", "is_active")
    list_editable = ("display_order", "is_active")


@admin.register(BusinessIdea)
class BusinessIdeaAdmin(admin.ModelAdmin):
    """Saved ideas hold users' business information. Only superusers can see them."""

    list_display = ("title", "owner", "created_at")
    search_fields = ("title", "owner__email")
    readonly_fields = [f.name for f in BusinessIdea._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser


@admin.register(BusinessValidation)
class BusinessValidationAdmin(admin.ModelAdmin):
    """Saved validation reports hold users' business information. Only superusers can see them."""

    list_display = ("title", "owner", "created_at")
    search_fields = ("title", "owner__email")
    readonly_fields = [f.name for f in BusinessValidation._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser


@admin.register(Roadmap)
class RoadmapAdmin(admin.ModelAdmin):
    """Roadmaps hold users' business plans. Only superusers can see them."""

    list_display = ("title", "owner", "status", "created_at")
    list_filter = ("status",)
    search_fields = ("title", "owner__email")
    readonly_fields = [f.name for f in Roadmap._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser


@admin.register(TaskPriorityWeight)
class TaskPriorityWeightAdmin(admin.ModelAdmin):
    list_display = ("priority", "weight", "updated_at")
    list_editable = ("weight",)
    readonly_fields = ("priority", "created_at", "updated_at")

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(DepartmentTemplate)
class DepartmentTemplateAdmin(admin.ModelAdmin):
    list_display = ("name", "category", "display_order", "is_active")
    list_editable = ("display_order", "is_active")
    list_filter = ("is_active", "category")
    search_fields = ("name", "description")
    filter_horizontal = ("sectors",)
    readonly_fields = ("created_at", "updated_at")


@admin.register(BusinessExecution)
class BusinessExecutionAdmin(admin.ModelAdmin):
    """Execution workspaces hold users' business data. Superusers only."""

    list_display = ("roadmap", "owner", "status", "created_at")
    list_filter = ("status",)
    search_fields = ("roadmap__title", "owner__email")
    readonly_fields = [f.name for f in BusinessExecution._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser


@admin.register(BusinessDepartment)
class BusinessDepartmentAdmin(admin.ModelAdmin):
    list_display = ("name", "execution", "status", "is_custom")
    search_fields = ("name", "execution__roadmap__title")
    readonly_fields = [f.name for f in BusinessDepartment._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser


class SuperuserReadOnlyAdmin(admin.ModelAdmin):
    """Business execution records. Superusers can view and delete; nobody can add or edit here."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser


@admin.register(Task)
class TaskAdmin(SuperuserReadOnlyAdmin):
    list_display = ("title", "execution", "phase_number", "status", "priority", "ai_generated")
    list_filter = ("status", "priority", "ai_generated")
    search_fields = ("title", "ref", "execution__roadmap__title")
    readonly_fields = [f.name for f in Task._meta.fields]


@admin.register(TaskDependency)
class TaskDependencyAdmin(SuperuserReadOnlyAdmin):
    list_display = ("task", "prerequisite", "dependency_type")
    readonly_fields = [f.name for f in TaskDependency._meta.fields]


@admin.register(TaskGenerationJob)
class TaskGenerationJobAdmin(SuperuserReadOnlyAdmin):
    list_display = ("execution", "phase_number", "status", "created_count", "skipped_count", "created_at")
    list_filter = ("status", "phase_number")
    readonly_fields = [f.name for f in TaskGenerationJob._meta.fields]


@admin.register(TaskActivity)
class TaskActivityAdmin(SuperuserReadOnlyAdmin):
    list_display = ("execution", "action", "detail", "created_at")
    list_filter = ("action",)
    readonly_fields = [f.name for f in TaskActivity._meta.fields]


@admin.register(GapCategory)
class GapCategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "key", "display_order", "is_active")
    list_editable = ("display_order", "is_active")
    readonly_fields = ("key", "created_at", "updated_at")


@admin.register(BusinessAudit)
class BusinessAuditAdmin(SuperuserReadOnlyAdmin):
    list_display = ("execution", "status", "trigger", "new_count", "updated_count", "created_at")
    list_filter = ("status", "trigger")
    readonly_fields = [f.name for f in BusinessAudit._meta.fields]


@admin.register(BusinessGap)
class BusinessGapAdmin(SuperuserReadOnlyAdmin):
    list_display = ("title", "execution", "severity", "status", "needs_review")
    list_filter = ("status", "severity")
    search_fields = ("title", "execution__roadmap__title")
    readonly_fields = [f.name for f in BusinessGap._meta.fields]


@admin.register(BusinessGapActivity)
class BusinessGapActivityAdmin(SuperuserReadOnlyAdmin):
    list_display = ("gap", "action", "detail", "actor", "created_at")
    list_filter = ("action",)
    readonly_fields = [f.name for f in BusinessGapActivity._meta.fields]


@admin.register(ScenarioPreset)
class ScenarioPresetAdmin(admin.ModelAdmin):
    """Multipliers for the financial simulator's three scenarios. Edit here to change what each scenario means."""

    list_display = ("label", "kind", "customers_multiplier", "growth_multiplier", "price_multiplier",
                    "cost_multiplier", "display_order", "is_active")
    list_editable = ("display_order", "is_active")
    list_filter = ("is_active",)


@admin.register(FinancialScenario)
class FinancialScenarioAdmin(SuperuserReadOnlyAdmin):
    list_display = ("name", "execution", "kind", "created_by", "created_at")
    list_filter = ("kind",)
    readonly_fields = [f.name for f in FinancialScenario._meta.fields]


@admin.register(MonitoringSettings)
class MonitoringSettingsAdmin(admin.ModelAdmin):
    """Limits for competitor monitoring. One row only."""

    def has_add_permission(self, request):
        return not MonitoringSettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Competitor)
class CompetitorAdmin(SuperuserReadOnlyAdmin):
    list_display = ("name", "execution", "source", "verification", "is_active", "last_checked_at")
    list_filter = ("source", "verification", "is_active")
    readonly_fields = [f.name for f in Competitor._meta.fields]


@admin.register(CompetitorSnapshot)
class CompetitorSnapshotAdmin(SuperuserReadOnlyAdmin):
    list_display = ("competitor", "status", "title", "created_at")
    list_filter = ("status",)
    readonly_fields = [f.name for f in CompetitorSnapshot._meta.fields]


@admin.register(CompetitorChange)
class CompetitorChangeAdmin(SuperuserReadOnlyAdmin):
    list_display = ("competitor", "kind", "significant", "detail", "created_at")
    list_filter = ("kind", "significant")
    readonly_fields = [f.name for f in CompetitorChange._meta.fields]


@admin.register(CompetitorAnalysis)
class CompetitorAnalysisAdmin(SuperuserReadOnlyAdmin):
    list_display = ("execution", "competitor_count", "created_at")
    readonly_fields = [f.name for f in CompetitorAnalysis._meta.fields]


@admin.register(VirtualDepartment)
class VirtualDepartmentAdmin(admin.ModelAdmin):
    """The six AI departments. Edit responsibilities, the business information each may read, and suggested questions."""

    list_display = ("name", "key", "is_enabled", "display_order")
    list_editable = ("is_enabled", "display_order")
    list_filter = ("is_enabled",)
    search_fields = ("name", "key")
    prepopulated_fields = {"key": ("name",)}


@admin.register(DepartmentConversation)
class DepartmentConversationAdmin(SuperuserReadOnlyAdmin):
    list_display = ("execution", "department", "updated_at")
    readonly_fields = [f.name for f in DepartmentConversation._meta.fields]


@admin.register(DepartmentMessage)
class DepartmentMessageAdmin(SuperuserReadOnlyAdmin):
    list_display = ("conversation", "role", "created_at")
    list_filter = ("role",)
    readonly_fields = [f.name for f in DepartmentMessage._meta.fields]


@admin.register(DepartmentWork)
class DepartmentWorkAdmin(SuperuserReadOnlyAdmin):
    list_display = ("department", "task", "created_at")
    readonly_fields = [f.name for f in DepartmentWork._meta.fields]
