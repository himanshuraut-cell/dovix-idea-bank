import datetime
import logging
from django.conf import settings
from django.db.models.signals import post_delete
from django.dispatch import receiver
from decimal import Decimal

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from apps.core.models import TimeStampedModel

from .attachments import get_private_storage, upload_path
from .simulator import Multipliers


class LookupModel(TimeStampedModel):
    """Admin-managed choice list used by forms. Inactive items are hidden from users."""

    name = models.CharField(max_length=120, unique=True)
    display_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        abstract = True
        ordering = ["display_order", "name"]

    def __str__(self):
        return self.name


class BusinessSector(LookupModel):
    class Meta(LookupModel.Meta):
        verbose_name = "business sector"
        verbose_name_plural = "business sectors"


class BusinessType(LookupModel):
    class Meta(LookupModel.Meta):
        verbose_name = "business type"
        verbose_name_plural = "business types"


class Country(LookupModel):
    class Meta(LookupModel.Meta):
        verbose_name = "country"
        verbose_name_plural = "countries"


class ExperienceLevel(LookupModel):
    class Meta(LookupModel.Meta):
        verbose_name = "experience level"
        verbose_name_plural = "experience levels"


class BudgetRange(LookupModel):
    currency_code = models.CharField(max_length=3, default="INR", help_text="ISO code, for example INR or USD.")
    min_amount = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    max_amount = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True,
                                     help_text="Leave blank for an open-ended range.")

    class Meta(LookupModel.Meta):
        verbose_name = "budget range"
        verbose_name_plural = "budget ranges"


class BusinessIdea(TimeStampedModel):
    """An AI-generated idea saved by a registered user. The idea content is copied, so it
    stays available even if the original generation job expires or is removed."""

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="business_ideas")
    title = models.CharField(max_length=200)
    source_job = models.ForeignKey(
        "ai_engine.AIGenerationJob", on_delete=models.SET_NULL, null=True, blank=True, related_name="saved_ideas"
    )
    source_index = models.PositiveSmallIntegerField(null=True, blank=True)
    idea_data = models.JSONField(help_text="Copy of the AI-generated idea.")
    input_context = models.JSONField(default=dict, blank=True, help_text="Inputs the idea was generated from.")

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "saved business idea"
        verbose_name_plural = "saved business ideas"
        constraints = [
            models.UniqueConstraint(
                fields=["owner", "source_job", "source_index"],
                condition=models.Q(source_job__isnull=False),
                name="unique_saved_idea_per_job_index",
            ),
        ]

    def __str__(self):
        return self.title


class BusinessValidation(TimeStampedModel):
    """A validation report saved by a registered user. The report is copied so it stays available
    even if the generation job is later removed."""

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="business_validations")
    title = models.CharField(max_length=200)
    source_job = models.ForeignKey(
        "ai_engine.AIGenerationJob", on_delete=models.SET_NULL, null=True, blank=True, related_name="saved_validations"
    )
    report = models.JSONField(help_text="Copy of the AI validation report.")
    input_context = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "saved validation report"
        verbose_name_plural = "saved validation reports"
        constraints = [
            models.UniqueConstraint(
                fields=["owner", "source_job"],
                condition=models.Q(source_job__isnull=False),
                name="unique_saved_validation_per_job",
            ),
        ]

    def __str__(self):
        return self.title


class Roadmap(TimeStampedModel):
    """A five-phase business roadmap. Each phase is stored separately (RoadmapPhase), so a failed phase
    can be retried without regenerating the others."""

    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        GENERATING = "generating", "Generating"
        COMPLETED = "completed", "Completed"
        PARTIAL = "partial", "Some phases need attention"
        FAILED = "failed", "Failed"

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="roadmaps"
    )
    subject_key = models.CharField(max_length=80, db_index=True)
    title = models.CharField(max_length=200)
    inputs = models.JSONField(default=dict, help_text="Roadmap form values, in prompt-variable form.")
    validation_summary = models.JSONField(null=True, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.QUEUED)
    current_stage = models.CharField(max_length=160, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True, help_text="Set for guest roadmaps only.")

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "business roadmap"
        verbose_name_plural = "business roadmaps"

    def __str__(self):
        return self.title

    @property
    def is_running(self):
        return self.status in (self.Status.QUEUED, self.Status.GENERATING)


class RoadmapPhase(TimeStampedModel):
    class Status(models.TextChoices):
        PENDING = "pending", "Waiting"
        RUNNING = "running", "Generating"
        SUCCEEDED = "succeeded", "Ready"
        FAILED = "failed", "Failed"

    roadmap = models.ForeignKey(Roadmap, on_delete=models.CASCADE, related_name="phases")
    phase_number = models.PositiveSmallIntegerField()
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    content = models.JSONField(null=True, blank=True)
    job = models.ForeignKey(
        "ai_engine.AIGenerationJob", on_delete=models.SET_NULL, null=True, blank=True, related_name="roadmap_phases"
    )
    error_message = models.CharField(max_length=300, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["phase_number"]
        constraints = [
            models.UniqueConstraint(fields=["roadmap", "phase_number"], name="unique_phase_per_roadmap"),
        ]
        verbose_name = "roadmap phase"
        verbose_name_plural = "roadmap phases"

    def __str__(self):
        return f"{self.roadmap} phase {self.phase_number}"


class TaskPriorityWeight(TimeStampedModel):
    """Weight of each task priority in readiness and progress. Admin-configurable."""

    class Priority(models.TextChoices):
        LOW = "low", "Low"
        MEDIUM = "medium", "Medium"
        HIGH = "high", "High"
        CRITICAL = "critical", "Critical"

    priority = models.CharField(max_length=10, choices=Priority.choices, unique=True)
    weight = models.PositiveSmallIntegerField(default=1, validators=[MinValueValidator(1), MaxValueValidator(20)])

    class Meta:
        ordering = ["weight"]
        verbose_name = "task priority weight"
        verbose_name_plural = "task priority weights"

    def __str__(self):
        return f"{self.get_priority_display()}: {self.weight}"


class DepartmentTemplate(TimeStampedModel):
    """Default department offered to a new business. Admin-managed."""

    name = models.CharField(max_length=120, unique=True)
    description = models.TextField(blank=True)
    icon_class = models.CharField(max_length=80, default="fa-solid fa-folder",
                                  help_text="Font Awesome class, for example fa-solid fa-coins.")
    category = models.CharField(max_length=60, blank=True)
    default_objectives = models.TextField(blank=True, help_text="One objective per line.")
    sectors = models.ManyToManyField(
        BusinessSector, blank=True, related_name="department_templates",
        help_text="Leave empty to offer this department to every sector.",
    )
    display_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["display_order", "name"]
        verbose_name = "department template"
        verbose_name_plural = "department templates"

    def __str__(self):
        return self.name

    def applies_to(self, sector):
        if not self.sectors.exists():
            return True
        return sector is not None and self.sectors.filter(pk=sector.pk).exists()


class BusinessExecution(TimeStampedModel):
    """The execution workspace for one saved roadmap. A roadmap has at most one execution."""

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        ARCHIVED = "archived", "Archived"

    roadmap = models.OneToOneField(Roadmap, on_delete=models.CASCADE, related_name="execution")
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="business_executions")
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.ACTIVE)
    business_start_date = models.DateField(null=True, blank=True)
    target_launch_date = models.DateField(null=True, blank=True)
    currency = models.CharField(max_length=3, default="INR")
    audit_frequency_days = models.PositiveSmallIntegerField(
        null=True, blank=True, help_text="Run an audit automatically every N days. Blank means never.")

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "business execution"
        verbose_name_plural = "business executions"

    def __str__(self):
        return f"Execution: {self.roadmap.title}"

    @property
    def name(self):
        return self.roadmap.title


class BusinessDepartment(TimeStampedModel):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        ARCHIVED = "archived", "Archived"

    execution = models.ForeignKey(BusinessExecution, on_delete=models.CASCADE, related_name="departments")
    template = models.ForeignKey(DepartmentTemplate, on_delete=models.SET_NULL, null=True, blank=True,
                                 related_name="departments")
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    icon_class = models.CharField(max_length=80, default="fa-solid fa-folder")
    objectives = models.TextField(blank=True, help_text="One objective per line.")
    estimated_budget = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)
    is_custom = models.BooleanField(default=False)

    class Meta:
        ordering = ["name"]
        verbose_name = "business department"
        verbose_name_plural = "business departments"
        constraints = [
            models.UniqueConstraint(fields=["execution", "name"], name="unique_department_name_per_execution"),
        ]

    def __str__(self):
        return self.name

    @property
    def objective_list(self):
        return [line.strip() for line in self.objectives.splitlines() if line.strip()]


class Task(TimeStampedModel):
    """A unit of business execution. Tasks belong to one execution, one roadmap phase and one primary department."""

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        PENDING = "pending", "Pending"
        IN_PROGRESS = "in_progress", "In progress"
        BLOCKED = "blocked", "Blocked"
        COMPLETED = "completed", "Completed"
        NOT_APPLICABLE = "not_applicable", "Not applicable"

    class Priority(models.TextChoices):
        LOW = "low", "Low"
        MEDIUM = "medium", "Medium"
        HIGH = "high", "High"
        CRITICAL = "critical", "Critical"

    execution = models.ForeignKey(BusinessExecution, on_delete=models.CASCADE, related_name="tasks")
    phase_number = models.PositiveSmallIntegerField(null=True, blank=True, help_text="Roadmap phase 1 to 5.")
    department = models.ForeignKey(BusinessDepartment, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="tasks")
    ref = models.CharField(max_length=60, blank=True, help_text="Stable AI reference, unique within the business.")
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    priority = models.CharField(max_length=10, choices=Priority.choices, default=Priority.MEDIUM)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    blocked_reason = models.CharField(max_length=400, blank=True)
    progress_percent = models.PositiveSmallIntegerField(default=0, validators=[MaxValueValidator(100)])
    start_date = models.DateField(null=True, blank=True)
    due_date = models.DateField(null=True, blank=True)
    estimated_duration_days = models.PositiveSmallIntegerField(null=True, blank=True)
    estimated_cost = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    actual_cost = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    required_resources = models.TextField(blank=True, help_text="One resource per line.")
    completion_criteria = models.TextField(blank=True, help_text="One criterion per line.")
    expected_outcome = models.TextField(blank=True)
    recommended_steps = models.TextField(blank=True, help_text="One step per line.")
    notes = models.TextField(blank=True)
    source_section = models.CharField(max_length=200, blank=True, help_text="Roadmap section this task came from.")
    ai_generated = models.BooleanField(default=False)
    user_edited = models.BooleanField(default=False, help_text="Set when a person edits an AI task. Protects it.")
    archived = models.BooleanField(default=False)
    completed_at = models.DateTimeField(null=True, blank=True)
    version = models.PositiveIntegerField(default=1, help_text="Incremented on each change. Used to detect conflicts.")

    class Meta:
        ordering = ["phase_number", "due_date", "priority", "title"]
        verbose_name = "task"
        verbose_name_plural = "tasks"
        indexes = [models.Index(fields=["execution", "status"]), models.Index(fields=["execution", "due_date"])]
        constraints = [
            models.UniqueConstraint(fields=["execution", "ref"], condition=~models.Q(ref=""),
                                    name="unique_task_ref_per_execution"),
        ]

    def __str__(self):
        return self.title

    @property
    def is_applicable(self):
        return not self.archived and self.status not in (self.Status.DRAFT, self.Status.NOT_APPLICABLE)

    @property
    def steps(self):
        return [line.strip() for line in self.recommended_steps.splitlines() if line.strip()]

    @property
    def criteria(self):
        return [line.strip() for line in self.completion_criteria.splitlines() if line.strip()]

    @property
    def resources(self):
        return [line.strip() for line in self.required_resources.splitlines() if line.strip()]


class TaskDependency(TimeStampedModel):
    """`task` waits for `prerequisite`. Mandatory dependencies block the task; recommended ones only suggest order."""

    class Kind(models.TextChoices):
        MANDATORY = "mandatory", "Mandatory (blocks the task)"
        RECOMMENDED = "recommended", "Recommended order (does not block)"

    task = models.ForeignKey(Task, on_delete=models.CASCADE, related_name="dependencies")
    prerequisite = models.ForeignKey(Task, on_delete=models.CASCADE, related_name="dependents")
    dependency_type = models.CharField(max_length=12, choices=Kind.choices, default=Kind.MANDATORY)
    description = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["created_at"]
        verbose_name = "task dependency"
        verbose_name_plural = "task dependencies"
        constraints = [
            models.UniqueConstraint(fields=["task", "prerequisite"], name="unique_dependency_pair"),
            models.CheckConstraint(condition=~models.Q(task=models.F("prerequisite")), name="no_self_dependency"),
        ]

    def __str__(self):
        return f"{self.task} needs {self.prerequisite}"


class TaskActivity(TimeStampedModel):
    """History of task and dependency changes for one business."""

    execution = models.ForeignKey(BusinessExecution, on_delete=models.CASCADE, related_name="task_activity")
    task = models.ForeignKey(Task, on_delete=models.SET_NULL, null=True, blank=True, related_name="activity")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    action = models.CharField(max_length=40)
    detail = models.CharField(max_length=400, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "task activity"
        verbose_name_plural = "task activity"

    def __str__(self):
        return f"{self.action}: {self.detail}"


class TaskGenerationJob(TimeStampedModel):
    """One AI task-generation run for one roadmap phase of one business. Failed runs can be retried alone."""

    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        RUNNING = "running", "Running"
        SUCCEEDED = "succeeded", "Succeeded"
        FAILED = "failed", "Failed"

    execution = models.ForeignKey(BusinessExecution, on_delete=models.CASCADE, related_name="generation_jobs")
    phase_number = models.PositiveSmallIntegerField()
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.QUEUED)
    ai_job = models.ForeignKey("ai_engine.AIGenerationJob", on_delete=models.SET_NULL, null=True, blank=True,
                               related_name="task_generation_jobs")
    created_count = models.PositiveSmallIntegerField(default=0)
    skipped_count = models.PositiveSmallIntegerField(default=0)
    error_message = models.CharField(max_length=300, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "task generation job"
        verbose_name_plural = "task generation jobs"
        indexes = [models.Index(fields=["execution", "phase_number", "status"])]

    def __str__(self):
        return f"Phase {self.phase_number} tasks ({self.status})"


class FinancialCategory(TimeStampedModel):
    """Category for a recorded transaction. Admin-managed. Each category belongs to one kind of transaction."""

    class Kind(models.TextChoices):
        INVESTMENT = "investment", "Investment"
        EXPENSE = "expense", "Expense"
        REVENUE = "revenue", "Revenue"

    name = models.CharField(max_length=120, unique=True)
    kind = models.CharField(max_length=12, choices=Kind.choices)
    display_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["kind", "display_order", "name"]
        verbose_name = "financial category"
        verbose_name_plural = "financial categories"

    def __str__(self):
        return self.name


class FinancialTransaction(TimeStampedModel):
    """Money actually recorded for a business. Kept separate from the AI's estimated investment."""

    class Kind(models.TextChoices):
        INITIAL_INVESTMENT = "initial_investment", "Initial investment"
        ADDITIONAL_INVESTMENT = "additional_investment", "Additional investment"
        EXPENSE = "expense", "Expense"
        REVENUE = "revenue", "Revenue"

    execution = models.ForeignKey(BusinessExecution, on_delete=models.CASCADE, related_name="transactions")
    kind = models.CharField(max_length=24, choices=Kind.choices)
    category = models.ForeignKey(FinancialCategory, on_delete=models.PROTECT, related_name="transactions")
    amount = models.DecimalField(max_digits=14, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    currency = models.CharField(max_length=3, default="INR")
    description = models.CharField(max_length=300, blank=True)
    transaction_date = models.DateField()
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)

    class Meta:
        ordering = ["-transaction_date", "-created_at"]
        verbose_name = "financial transaction"
        verbose_name_plural = "financial transactions"
        indexes = [models.Index(fields=["execution", "kind", "transaction_date"])]

    def __str__(self):
        return f"{self.get_kind_display()} {self.amount} {self.currency}"

    @property
    def is_investment(self):
        return self.kind in (self.Kind.INITIAL_INVESTMENT, self.Kind.ADDITIONAL_INVESTMENT)


class GapCategory(TimeStampedModel):
    """Category of a business gap. Admin-managed; keys are stable identifiers used by the AI schema."""

    key = models.SlugField(max_length=40, unique=True)
    name = models.CharField(max_length=120)
    display_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["display_order", "name"]
        verbose_name = "gap category"
        verbose_name_plural = "gap categories"

    def __str__(self):
        return self.name


class BusinessAudit(TimeStampedModel):
    """One AI audit of a business. Each audit records how many gaps were new, updated or reopened."""

    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        RUNNING = "running", "Running"
        SUCCEEDED = "succeeded", "Completed"
        FAILED = "failed", "Failed"

    execution = models.ForeignKey(BusinessExecution, on_delete=models.CASCADE, related_name="audits")
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.QUEUED)
    trigger = models.CharField(max_length=12, default="manual", help_text="manual or scheduled")
    ai_job = models.ForeignKey("ai_engine.AIGenerationJob", on_delete=models.SET_NULL, null=True, blank=True,
                               related_name="business_audits")
    fingerprint = models.CharField(max_length=64, blank=True, help_text="Business state when the audit ran.")
    new_count = models.PositiveSmallIntegerField(default=0)
    updated_count = models.PositiveSmallIntegerField(default=0)
    reopened_count = models.PositiveSmallIntegerField(default=0)
    error_message = models.CharField(max_length=300, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "business audit"
        verbose_name_plural = "business audits"
        indexes = [models.Index(fields=["execution", "status", "created_at"])]

    def __str__(self):
        return f"Audit {self.pk} ({self.status})"


class BusinessGap(TimeStampedModel):
    class Severity(models.TextChoices):
        CRITICAL = "critical", "Critical"
        HIGH = "high", "High"
        MEDIUM = "medium", "Medium"
        LOW = "low", "Low"

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        IN_PROGRESS = "in_progress", "In progress"
        RESOLVED = "resolved", "Resolved"
        DISMISSED = "dismissed", "Dismissed"
        REQUIRES_VERIFICATION = "requires_verification", "Requires verification"

    execution = models.ForeignKey(BusinessExecution, on_delete=models.CASCADE, related_name="gaps")
    gap_key = models.CharField(max_length=32, help_text="Stable fingerprint used to avoid duplicates.")
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    category = models.ForeignKey(GapCategory, on_delete=models.PROTECT, related_name="gaps")
    severity = models.CharField(max_length=10, choices=Severity.choices, default=Severity.MEDIUM)
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.OPEN)
    phase_number = models.PositiveSmallIntegerField(null=True, blank=True)
    department = models.ForeignKey(BusinessDepartment, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="gaps")
    evidence = models.TextField(blank=True)
    evidence_hash = models.CharField(max_length=32, blank=True)
    potential_impact = models.TextField(blank=True)
    recommended_solution = models.TextField(blank=True)
    suggested_action = models.TextField(blank=True)
    estimated_effort = models.CharField(max_length=120, blank=True)
    suggested_task_title = models.CharField(max_length=200, blank=True)
    confidence_note = models.TextField(blank=True, help_text="Why the AI is or is not confident in this gap.")
    user_notes = models.TextField(blank=True)
    dismissed_reason = models.CharField(max_length=300, blank=True)
    needs_review = models.BooleanField(default=False, help_text="A linked task was completed; check if the gap is resolved.")
    first_audit = models.ForeignKey(BusinessAudit, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name="new_gaps")
    last_audit = models.ForeignKey(BusinessAudit, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="seen_gaps")

    class Meta:
        ordering = ["status", "-severity", "title"]
        verbose_name = "business gap"
        verbose_name_plural = "business gaps"
        constraints = [
            models.UniqueConstraint(fields=["execution", "gap_key"], name="unique_gap_per_business"),
        ]
        indexes = [models.Index(fields=["execution", "status", "severity"])]

    def __str__(self):
        return self.title

    @property
    def is_open(self):
        return self.status in (self.Status.OPEN, self.Status.IN_PROGRESS, self.Status.REQUIRES_VERIFICATION)


class GapTaskLink(TimeStampedModel):
    """A gap linked to a task: created when a gap is converted, or when an existing task is linked."""

    gap = models.ForeignKey(BusinessGap, on_delete=models.CASCADE, related_name="task_links")
    task = models.ForeignKey(Task, on_delete=models.CASCADE, related_name="gap_links")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["gap", "task"], name="unique_gap_task_link")]
        verbose_name = "gap task link"
        verbose_name_plural = "gap task links"


class BusinessGapActivity(TimeStampedModel):
    gap = models.ForeignKey(BusinessGap, on_delete=models.CASCADE, related_name="activity")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    action = models.CharField(max_length=40)
    detail = models.CharField(max_length=400, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "business gap activity"
        verbose_name_plural = "business gap activity"

    def __str__(self):
        return f"{self.action}: {self.detail}"


class BusinessExecutionPreferences(TimeStampedModel):
    """How one business wants its daily plan: working time, days, timezone and automatic generation."""

    execution = models.OneToOneField(BusinessExecution, on_delete=models.CASCADE, related_name="preferences")
    working_hours_per_day = models.DecimalField(max_digits=4, decimal_places=2, default=Decimal("2.00"),
                                                validators=[MinValueValidator(Decimal("0.25")),
                                                            MaxValueValidator(Decimal("16"))])
    working_days = models.CharField(max_length=7, default="12345",
                                    help_text="ISO weekdays, 1 = Monday to 7 = Sunday, for example 12345.")
    timezone = models.CharField(max_length=60, default="Asia/Kolkata")
    auto_generation_enabled = models.BooleanField(default=False)
    generation_time = models.TimeField(default=datetime.time(8, 0))
    notify_when_ready = models.BooleanField(default=False)

    class Meta:
        verbose_name = "business execution preferences"
        verbose_name_plural = "business execution preferences"

    def __str__(self):
        return f"Preferences for {self.execution}"


class DailyActionPlan(TimeStampedModel):
    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        GENERATING = "generating", "Generating"
        READY = "ready", "Ready"
        FAILED = "failed", "Failed"

    execution = models.ForeignKey(BusinessExecution, on_delete=models.CASCADE, related_name="daily_plans")
    plan_date = models.DateField()
    is_automatic = models.BooleanField(default=False, help_text="Created by the schedule, not by a person.")
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.QUEUED)
    focus = models.CharField(max_length=400, blank=True)
    alerts = models.TextField(blank=True, help_text="One alert per line.")
    total_minutes = models.PositiveIntegerField(default=0)
    available_minutes = models.PositiveIntegerField(default=0)
    ai_job = models.ForeignKey("ai_engine.AIGenerationJob", on_delete=models.SET_NULL, null=True, blank=True,
                               related_name="daily_plans")
    error_message = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-plan_date", "-created_at"]
        verbose_name = "daily action plan"
        verbose_name_plural = "daily action plans"
        indexes = [models.Index(fields=["execution", "plan_date"])]
        constraints = [
            models.UniqueConstraint(fields=["execution", "plan_date"], condition=models.Q(is_automatic=True),
                                    name="one_automatic_plan_per_day"),
        ]

    def __str__(self):
        return f"Plan for {self.plan_date}"

    @property
    def alert_list(self):
        return [line.strip() for line in self.alerts.splitlines() if line.strip()]


class DailyActionItem(TimeStampedModel):
    class Status(models.TextChoices):
        PENDING = "pending", "To do"
        COMPLETED = "completed", "Done"
        SKIPPED = "skipped", "Skipped"
        RESCHEDULED = "rescheduled", "Moved"
        SUGGESTION = "suggestion", "Suggested new task"
        ACCEPTED = "accepted", "Accepted as task"
        DECLINED = "declined", "Declined"

    plan = models.ForeignKey(DailyActionPlan, on_delete=models.CASCADE, related_name="items")
    position = models.PositiveSmallIntegerField(default=1)
    task = models.ForeignKey(Task, on_delete=models.SET_NULL, null=True, blank=True, related_name="daily_items")
    title = models.CharField(max_length=200)
    reason = models.CharField(max_length=400, blank=True)
    priority = models.CharField(max_length=10, default="medium")
    estimated_minutes = models.PositiveSmallIntegerField(default=30)
    expected_impact = models.CharField(max_length=300, blank=True)
    department_name = models.CharField(max_length=120, blank=True)
    phase_number = models.PositiveSmallIntegerField(null=True, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    suggestion_description = models.TextField(blank=True)

    class Meta:
        ordering = ["position", "id"]
        verbose_name = "daily action item"
        verbose_name_plural = "daily action items"

    def __str__(self):
        return self.title


# ---------------------------------------------------------------------------
# Attachments. Files are stored privately; see attachments.py.
# ---------------------------------------------------------------------------
class TaskAttachment(TimeStampedModel):
    task = models.ForeignKey(Task, on_delete=models.CASCADE, related_name="attachments")
    file = models.FileField(upload_to=upload_path, storage=get_private_storage, max_length=120)
    original_name = models.CharField(max_length=200)
    size_bytes = models.PositiveIntegerField(default=0)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name="+")

    class Meta:
        ordering = ["created_at"]
        verbose_name = "task attachment"
        verbose_name_plural = "task attachments"

    def __str__(self):
        return self.original_name


class TransactionAttachment(TimeStampedModel):
    transaction = models.ForeignKey(FinancialTransaction, on_delete=models.CASCADE, related_name="attachments")
    file = models.FileField(upload_to=upload_path, storage=get_private_storage, max_length=120)
    original_name = models.CharField(max_length=200)
    size_bytes = models.PositiveIntegerField(default=0)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name="+")

    class Meta:
        ordering = ["created_at"]
        verbose_name = "financial attachment"
        verbose_name_plural = "financial attachments"

    def __str__(self):
        return self.original_name


logger = logging.getLogger(__name__)


@receiver(post_delete, sender=TaskAttachment)
@receiver(post_delete, sender=TransactionAttachment)
def remove_attachment_file(sender, instance, **kwargs):
    # Deleting a record, or the task or transaction it belongs to, also removes the stored file.
    if instance.file:
        try:
            instance.file.delete(save=False)
        except OSError:
            # The record is already gone. A file that cannot be removed right now must not fail the request.
            logger.warning("Could not remove stored attachment %s", instance.file.name)


# ---------------------------------------------------------------------------
# Financial simulator (Phase 3, Step 1). Calculations live in simulator.py.
# ---------------------------------------------------------------------------
class ScenarioKind(models.TextChoices):
    CONSERVATIVE = "conservative", "Conservative"
    EXPECTED = "expected", "Expected"
    OPTIMISTIC = "optimistic", "Optimistic"


class ScenarioPreset(TimeStampedModel):
    """Multipliers that turn the base assumptions into one scenario. Admin-managed."""

    kind = models.CharField(max_length=16, choices=ScenarioKind.choices, unique=True)
    label = models.CharField(max_length=120)
    customers_multiplier = models.DecimalField(max_digits=6, decimal_places=3, default=Decimal("1"),
                                               validators=[MinValueValidator(Decimal("0.01"))],
                                               help_text="Multiplies customers in month 1.")
    growth_multiplier = models.DecimalField(max_digits=6, decimal_places=3, default=Decimal("1"),
                                            validators=[MinValueValidator(Decimal("0.01"))],
                                            help_text="Multiplies monthly customer growth.")
    price_multiplier = models.DecimalField(max_digits=6, decimal_places=3, default=Decimal("1"),
                                           validators=[MinValueValidator(Decimal("0.01"))],
                                           help_text="Multiplies the selling price.")
    cost_multiplier = models.DecimalField(max_digits=6, decimal_places=3, default=Decimal("1"),
                                          validators=[MinValueValidator(Decimal("0.01"))],
                                          help_text="Multiplies the variable cost per unit. Fixed expenses are not changed.")
    display_order = models.PositiveSmallIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["display_order", "kind"]
        verbose_name = "scenario preset"
        verbose_name_plural = "scenario presets"

    def __str__(self):
        return self.label

    def multipliers(self):
        return Multipliers(customers=self.customers_multiplier, growth=self.growth_multiplier,
                           price=self.price_multiplier, cost=self.cost_multiplier)


class FinancialScenario(TimeStampedModel):
    """A saved set of base assumptions for one business. Results are recalculated, never stored."""

    execution = models.ForeignKey(BusinessExecution, on_delete=models.CASCADE, related_name="financial_scenarios")
    name = models.CharField(max_length=120)
    kind = models.CharField(max_length=16, choices=ScenarioKind.choices, default=ScenarioKind.EXPECTED)
    inputs = models.JSONField(default=dict, blank=True,
                              help_text="Base assumptions as text, before the scenario preset is applied.")
    recommendations = models.JSONField(default=list, blank=True)
    recommendations_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="+")

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "financial scenario"
        verbose_name_plural = "financial scenarios"

    def __str__(self):
        return self.name


# ---------------------------------------------------------------------------
# Competitor monitoring (Phase 3, Step 2). Fetching rules: competitor_fetch.py. Checks: competitor_service.py.
# ---------------------------------------------------------------------------
class MonitoringSettings(TimeStampedModel):
    """Platform limits for competitor monitoring. A single row, edited in Django Admin."""

    default_check_days = models.PositiveSmallIntegerField(
        default=7, validators=[MinValueValidator(1), MaxValueValidator(90)],
        help_text="How often a new competitor is checked, in days.")
    min_check_interval_hours = models.PositiveSmallIntegerField(
        default=24, validators=[MinValueValidator(1), MaxValueValidator(168)],
        help_text="The shortest time between two checks of the same website, including manual checks.")
    max_competitors_per_business = models.PositiveSmallIntegerField(
        default=10, validators=[MinValueValidator(1), MaxValueValidator(50)])
    max_pages_per_run = models.PositiveSmallIntegerField(
        default=25, validators=[MinValueValidator(1), MaxValueValidator(200)],
        help_text="Websites checked by one scheduled run. Keeps load on other sites low.")
    fetch_timeout_seconds = models.PositiveSmallIntegerField(
        default=10, validators=[MinValueValidator(2), MaxValueValidator(30)])
    max_page_kilobytes = models.PositiveSmallIntegerField(
        default=1024, validators=[MinValueValidator(64), MaxValueValidator(4096)],
        help_text="Pages are read up to this size.")

    class Meta:
        verbose_name = "competitor monitoring settings"
        verbose_name_plural = "competitor monitoring settings"

    def __str__(self):
        return "Competitor monitoring settings"

    @classmethod
    def load(cls):
        settings_row, _ = cls.objects.get_or_create(pk=1)
        return settings_row


class Competitor(TimeStampedModel):
    class Source(models.TextChoices):
        MANUAL = "manual", "Added by you"
        AI = "ai", "Suggested by AI"

    class Verification(models.TextChoices):
        UNVERIFIED = "unverified", "Not checked yet"
        VERIFIED = "verified", "Website read"
        UNREACHABLE = "unreachable", "Website could not be read"
        BLOCKED = "blocked", "robots.txt asks that it is not read"

    execution = models.ForeignKey(BusinessExecution, on_delete=models.CASCADE, related_name="competitors")
    name = models.CharField(max_length=120)
    website = models.CharField(max_length=300)
    location = models.CharField(max_length=120, blank=True)
    notes = models.CharField(max_length=300, blank=True)
    source = models.CharField(max_length=10, choices=Source.choices, default=Source.MANUAL)
    verification = models.CharField(max_length=12, choices=Verification.choices, default=Verification.UNVERIFIED)
    check_every_days = models.PositiveSmallIntegerField(default=7, validators=[MinValueValidator(1),
                                                                             MaxValueValidator(90)])
    is_active = models.BooleanField(default=True)
    last_checked_at = models.DateTimeField(null=True, blank=True)
    next_check_at = models.DateTimeField(null=True, blank=True, db_index=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="+")

    class Meta:
        ordering = ["name"]
        verbose_name = "competitor"
        verbose_name_plural = "competitors"
        constraints = [
            models.UniqueConstraint(fields=["execution", "website"], name="unique_competitor_website_per_business"),
        ]

    def __str__(self):
        return self.name


class CompetitorSnapshot(TimeStampedModel):
    class Status(models.TextChoices):
        OK = "ok", "Read"
        ERROR = "error", "Could not read"
        BLOCKED = "blocked", "Blocked by robots.txt"

    competitor = models.ForeignKey(Competitor, on_delete=models.CASCADE, related_name="snapshots")
    status = models.CharField(max_length=10, choices=Status.choices)
    final_url = models.CharField(max_length=300, blank=True)
    title = models.CharField(max_length=200, blank=True)
    meta_description = models.CharField(max_length=400, blank=True)
    content_hash = models.CharField(max_length=64, blank=True)
    prices = models.JSONField(default=list, blank=True)
    offers = models.JSONField(default=list, blank=True)
    headings = models.JSONField(default=list, blank=True)
    excerpt = models.CharField(max_length=400, blank=True)
    message = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "competitor snapshot"
        verbose_name_plural = "competitor snapshots"
        indexes = [models.Index(fields=["competitor", "status", "created_at"])]

    def __str__(self):
        return f"{self.competitor.name} {self.created_at:%d %b %Y} ({self.status})"


class CompetitorChange(TimeStampedModel):
    class Kind(models.TextChoices):
        PRICE = "price", "Price"
        OFFER = "offer", "Offer"
        HEADING = "heading", "Headings"
        TITLE = "title", "Title"
        CONTENT = "content", "Page content"

    competitor = models.ForeignKey(Competitor, on_delete=models.CASCADE, related_name="changes")
    snapshot = models.ForeignKey(CompetitorSnapshot, on_delete=models.CASCADE, related_name="changes")
    kind = models.CharField(max_length=12, choices=Kind.choices)
    detail = models.CharField(max_length=400)
    significant = models.BooleanField(default=False, help_text="Prices and offers are significant. Others are not.")

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "competitor change"
        verbose_name_plural = "competitor changes"

    def __str__(self):
        return self.detail


class CompetitorAnalysis(TimeStampedModel):
    """One AI review of the monitored competitors. Each run is kept so the history can be seen."""

    execution = models.ForeignKey(BusinessExecution, on_delete=models.CASCADE, related_name="competitor_analyses")
    competitor_count = models.PositiveSmallIntegerField(default=0)
    threats = models.JSONField(default=list, blank=True)
    opportunities = models.JSONField(default=list, blank=True)
    recommendations = models.JSONField(default=list, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="+")

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "competitor analysis"
        verbose_name_plural = "competitor analyses"

    def __str__(self):
        return f"Competitor analysis {self.created_at:%d %b %Y}"


# ---------------------------------------------------------------------------
# AI virtual departments (Phase 3, Step 3). Prompts and context: virtual_departments.py.
# ---------------------------------------------------------------------------
class VirtualDepartment(TimeStampedModel):
    """One AI assistant role (CEO, CTO, CFO, CMO, Legal, Sales). Admin-managed."""

    CONTEXT_CHOICES = [
        ("roadmap", "Roadmap"),
        ("tasks", "Tasks"),
        ("department_progress", "Department progress"),
        ("financials", "Financial records and simulator summary"),
        ("competitors", "Competitor monitoring"),
    ]

    key = models.SlugField(max_length=20, unique=True)
    name = models.CharField(max_length=120)
    icon_class = models.CharField(max_length=80, default="fa-solid fa-user-tie")
    responsibilities = models.TextField(help_text="What this department is responsible for. Shapes the AI's role.")
    context_sections = models.JSONField(
        default=list, blank=True,
        help_text="Which business information this department may read. Choose from: "
                  + ", ".join(value for value, _label in CONTEXT_CHOICES) + ".")
    suggested_questions = models.JSONField(default=list, blank=True, help_text="One question per item.")
    is_enabled = models.BooleanField(default=True)
    display_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["display_order", "name"]
        verbose_name = "AI virtual department"
        verbose_name_plural = "AI virtual departments"

    def __str__(self):
        return self.name

    def allows(self, section):
        return section in (self.context_sections or [])


class DepartmentConversation(TimeStampedModel):
    execution = models.ForeignKey(BusinessExecution, on_delete=models.CASCADE, related_name="department_chats")
    department = models.ForeignKey(VirtualDepartment, on_delete=models.CASCADE, related_name="conversations")

    class Meta:
        ordering = ["-updated_at"]
        verbose_name = "department conversation"
        verbose_name_plural = "department conversations"
        constraints = [
            models.UniqueConstraint(fields=["execution", "department"], name="one_chat_per_department_per_business"),
        ]

    def __str__(self):
        return f"{self.department.name} for {self.execution.name}"


class DepartmentMessage(TimeStampedModel):
    class Role(models.TextChoices):
        USER = "user", "You"
        ASSISTANT = "assistant", "Department"

    conversation = models.ForeignKey(DepartmentConversation, on_delete=models.CASCADE, related_name="messages")
    role = models.CharField(max_length=10, choices=Role.choices)
    content = models.TextField(max_length=6000)
    recommended_tasks = models.JSONField(default=list, blank=True,
                                         help_text="Tasks the department suggests. Each needs your approval.")
    ai_job = models.ForeignKey("ai_engine.AIGenerationJob", on_delete=models.SET_NULL, null=True, blank=True,
                               related_name="department_messages")

    class Meta:
        ordering = ["created_at"]
        verbose_name = "department message"
        verbose_name_plural = "department messages"

    def __str__(self):
        return f"{self.get_role_display()}: {self.content[:60]}"


class DepartmentWork(TimeStampedModel):
    """A department's report on one task: the drafts it produced and how each completion criterion was judged."""

    execution = models.ForeignKey(BusinessExecution, on_delete=models.CASCADE, related_name="department_work")
    task = models.ForeignKey(Task, on_delete=models.CASCADE, related_name="department_work")
    department = models.ForeignKey(VirtualDepartment, on_delete=models.CASCADE, related_name="work")
    note = models.CharField(max_length=300, blank=True)
    report = models.JSONField(default=dict, blank=True)
    ai_job = models.ForeignKey("ai_engine.AIGenerationJob", on_delete=models.SET_NULL, null=True, blank=True,
                               related_name="department_work")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="+")

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "department work report"
        verbose_name_plural = "department work reports"

    def __str__(self):
        return f"{self.department.name} on {self.task.title}"
