from decimal import ROUND_HALF_UP, Decimal
from urllib.parse import urlparse

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models, transaction
from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

from apps.core.models import TimeStampedModel

from .crypto import decrypt_secret, encrypt_secret
from .features import FEATURE_CHOICES
from .variables import ALLOWED_VARIABLES, find_placeholders

IDENTIFIER_VALIDATOR = RegexValidator(
    r"^[A-Z][A-Z0-9_]*$", "Use upper-case letters, digits and underscores, starting with a letter."
)


class AIProvider(TimeStampedModel):
    class ProviderType(models.TextChoices):
        OPENAI = "openai", "OpenAI"
        GEMINI = "gemini", "Google Gemini"
        ANTHROPIC = "anthropic", "Anthropic"
        OPENROUTER = "openrouter", "OpenRouter"
        OPENAI_COMPATIBLE = "openai_compatible", "OpenAI-compatible API"

    class AuthType(models.TextChoices):
        BEARER = "bearer", "Authorization: Bearer <key>"
        X_API_KEY = "x_api_key", "x-api-key header"
        GOOGLE_API_KEY = "google_api_key", "x-goog-api-key header"
        NONE = "none", "No authentication (local servers only)"

    name = models.CharField(max_length=80, unique=True)
    provider_type = models.CharField(max_length=30, choices=ProviderType.choices)
    base_url = models.URLField(
        max_length=300,
        help_text="Examples: https://api.openai.com/v1, https://api.anthropic.com/v1, "
        "https://generativelanguage.googleapis.com/v1beta, https://openrouter.ai/api/v1",
    )
    auth_type = models.CharField(max_length=20, choices=AuthType.choices, default=AuthType.BEARER)
    api_key_encrypted = models.TextField(blank=True, editable=False)
    api_key_hint = models.CharField(max_length=8, blank=True, editable=False)
    timeout_seconds = models.PositiveSmallIntegerField(
        default=60,
        validators=[MinValueValidator(5), MaxValueValidator(300)],
        help_text="Seconds to wait for a response.",
    )
    retry_limit = models.PositiveSmallIntegerField(
        default=2,
        validators=[MaxValueValidator(5)],
        help_text="Extra attempts on the same model after a retryable error.",
    )
    is_active = models.BooleanField(default=True)
    last_tested_at = models.DateTimeField(null=True, blank=True, editable=False)
    last_test_ok = models.BooleanField(null=True, editable=False)
    last_test_message = models.CharField(max_length=300, blank=True, editable=False)

    class Meta:
        ordering = ["name"]
        verbose_name = "AI provider"
        verbose_name_plural = "AI providers"

    def __str__(self):
        return self.name

    def clean(self):
        parsed = urlparse(self.base_url or "")
        is_local = parsed.hostname in {"localhost", "127.0.0.1"}
        if parsed.scheme != "https" and not (parsed.scheme == "http" and is_local):
            raise ValidationError({"base_url": "Use HTTPS. Plain HTTP is allowed only for localhost."})

    def set_api_key(self, plaintext):
        plaintext = (plaintext or "").strip()
        if not plaintext:
            return
        self.api_key_encrypted = encrypt_secret(plaintext)
        self.api_key_hint = plaintext[-4:]

    def clear_api_key(self):
        self.api_key_encrypted = ""
        self.api_key_hint = ""

    def get_api_key(self):
        return decrypt_secret(self.api_key_encrypted)

    @property
    def has_api_key(self):
        return bool(self.api_key_encrypted)

    @property
    def masked_key(self):
        if not self.api_key_hint:
            return "Not set"
        return f"••••{self.api_key_hint}"


class AIModel(TimeStampedModel):
    provider = models.ForeignKey(AIProvider, on_delete=models.PROTECT, related_name="models")
    display_name = models.CharField(max_length=100)
    api_model_id = models.CharField(
        max_length=150, help_text="The exact model identifier the provider expects."
    )
    description = models.TextField(blank=True)
    temperature = models.FloatField(
        default=0.3,
        validators=[MinValueValidator(0), MaxValueValidator(2)],
    )
    max_output_tokens = models.PositiveIntegerField(
        default=2000, validators=[MaxValueValidator(32000)]
    )
    context_window = models.PositiveIntegerField(default=128000)
    input_cost_per_million = models.DecimalField(
        max_digits=12, decimal_places=4, default=0, help_text="USD per one million input tokens."
    )
    output_cost_per_million = models.DecimalField(
        max_digits=12, decimal_places=4, default=0, help_text="USD per one million output tokens."
    )
    supports_json_mode = models.BooleanField(
        default=True, help_text="Ask the provider for JSON-only output when the feature expects JSON."
    )
    is_active = models.BooleanField(default=True)
    is_default = models.BooleanField(
        default=False, help_text="Default model suggested for new features. Only one model can be the default."
    )
    priority = models.PositiveSmallIntegerField(
        default=100, help_text="Lower numbers are preferred when choosing a model for connection tests."
    )

    class Meta:
        ordering = ["priority", "display_name"]
        verbose_name = "AI model"
        verbose_name_plural = "AI models"
        constraints = [
            models.UniqueConstraint(fields=["provider", "api_model_id"], name="unique_model_per_provider"),
        ]

    def __str__(self):
        return f"{self.display_name} ({self.provider.name})"

    def save(self, *args, **kwargs):
        with transaction.atomic():
            if self.is_default:
                AIModel.objects.exclude(pk=self.pk).update(is_default=False)
            super().save(*args, **kwargs)

    def estimate_cost(self, input_tokens, output_tokens):
        input_tokens = input_tokens or 0
        output_tokens = output_tokens or 0
        total = (
            Decimal(input_tokens) * self.input_cost_per_million
            + Decimal(output_tokens) * self.output_cost_per_million
        ) / Decimal(1_000_000)
        return total.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)


class AIResponseSchema(TimeStampedModel):
    identifier = models.CharField(max_length=60, unique=True, validators=[IDENTIFIER_VALIDATOR])
    description = models.CharField(max_length=255, blank=True)
    json_schema = models.JSONField(help_text="JSON Schema (draft 2020-12) that every response must match.")
    version = models.PositiveIntegerField(default=1)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["identifier"]
        verbose_name = "AI response schema"
        verbose_name_plural = "AI response schemas"

    def __str__(self):
        return self.identifier

    def clean(self):
        if not isinstance(self.json_schema, dict):
            raise ValidationError({"json_schema": "The schema must be a JSON object."})
        try:
            Draft202012Validator.check_schema(self.json_schema)
        except SchemaError as exc:
            raise ValidationError({"json_schema": f"Invalid JSON Schema: {exc.message}"}) from exc


PROMPT_CONTENT_FIELDS = ("system_prompt", "user_prompt_template", "supported_variables")


class PromptTemplate(TimeStampedModel):
    class Category(models.TextChoices):
        DISCOVERY = "discovery", "Idea Discovery"
        VALIDATION = "validation", "Idea Validation"
        ROADMAP = "roadmap", "Business Roadmap"
        TASKS = "tasks", "Business Execution Tasks"

    name = models.CharField(max_length=120)
    identifier = models.CharField(max_length=60, unique=True, validators=[IDENTIFIER_VALIDATOR])
    feature_category = models.CharField(max_length=20, choices=Category.choices)
    system_prompt = models.TextField()
    user_prompt_template = models.TextField(
        help_text="Use {{variable_name}} placeholders from the supported variables list."
    )
    supported_variables = models.JSONField(
        default=list,
        blank=True,
        help_text="Variables this prompt may use. Allowed values: " + ", ".join(ALLOWED_VARIABLES),
    )
    version = models.PositiveIntegerField(default=1, editable=False)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["identifier"]
        verbose_name = "prompt template"
        verbose_name_plural = "prompt templates"

    def __str__(self):
        return f"{self.identifier} (v{self.version})"

    def clean(self):
        supported = self.supported_variables or []
        if not isinstance(supported, list) or not all(isinstance(v, str) for v in supported):
            raise ValidationError({"supported_variables": "Enter a JSON list of variable names."})
        unknown = sorted(set(supported) - set(ALLOWED_VARIABLES))
        if unknown:
            raise ValidationError({"supported_variables": f"Unknown variables: {', '.join(unknown)}"})
        used = find_placeholders(self.user_prompt_template)
        not_declared = sorted(used - set(supported))
        if not_declared:
            raise ValidationError({
                "user_prompt_template": "Placeholders not listed in supported variables: "
                + ", ".join(not_declared)
            })

    def save(self, *args, **kwargs):
        with transaction.atomic():
            changed = True
            if self.pk:
                previous = PromptTemplate.objects.filter(pk=self.pk).values(*PROMPT_CONTENT_FIELDS).first()
                if previous is not None:
                    changed = any(previous[f] != getattr(self, f) for f in PROMPT_CONTENT_FIELDS)
                    if changed:
                        self.version = (self.version or 1) + 1
            super().save(*args, **kwargs)
            if changed:
                PromptVersion.objects.create(
                    template=self,
                    version_number=self.version,
                    system_prompt=self.system_prompt,
                    user_prompt_template=self.user_prompt_template,
                    supported_variables=self.supported_variables,
                )

    def restore_version(self, version):
        self.system_prompt = version.system_prompt
        self.user_prompt_template = version.user_prompt_template
        self.supported_variables = version.supported_variables
        self.save()


class PromptVersion(TimeStampedModel):
    template = models.ForeignKey(PromptTemplate, on_delete=models.CASCADE, related_name="versions")
    version_number = models.PositiveIntegerField()
    system_prompt = models.TextField()
    user_prompt_template = models.TextField()
    supported_variables = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ["-version_number"]
        constraints = [
            models.UniqueConstraint(fields=["template", "version_number"], name="unique_prompt_version"),
        ]
        verbose_name = "prompt version"
        verbose_name_plural = "prompt versions"

    def __str__(self):
        return f"{self.template.identifier} v{self.version_number}"


class AIFeatureConfiguration(TimeStampedModel):
    identifier = models.CharField(max_length=40, unique=True, choices=FEATURE_CHOICES)
    name = models.CharField(max_length=120)
    primary_model = models.ForeignKey(
        AIModel, on_delete=models.SET_NULL, null=True, blank=True, related_name="primary_for"
    )
    fallback_model = models.ForeignKey(
        AIModel, on_delete=models.SET_NULL, null=True, blank=True, related_name="fallback_for"
    )
    prompt_template = models.ForeignKey(PromptTemplate, on_delete=models.PROTECT, related_name="features")
    response_schema = models.ForeignKey(AIResponseSchema, on_delete=models.PROTECT, related_name="features")
    guest_usage_limit = models.PositiveSmallIntegerField(
        default=3, help_text="Successful generations per guest session per day."
    )
    registered_usage_limit = models.PositiveSmallIntegerField(
        default=20, help_text="Successful generations per registered user per day."
    )
    max_output_tokens = models.PositiveIntegerField(
        null=True, blank=True, help_text="Overrides the primary model's output limit when set."
    )
    request_timeout_seconds = models.PositiveSmallIntegerField(
        null=True, blank=True, help_text="Overrides the platform default timeout when set."
    )
    retry_limit = models.PositiveSmallIntegerField(
        default=1, validators=[MaxValueValidator(5)],
        help_text="Extra attempts on the same model before using the fallback.",
    )
    is_enabled = models.BooleanField(default=False)

    class Meta:
        ordering = ["identifier"]
        verbose_name = "AI feature configuration"
        verbose_name_plural = "AI feature configurations"

    def __str__(self):
        return self.name

    def clean(self):
        if self.primary_model_id and self.fallback_model_id and self.primary_model_id == self.fallback_model_id:
            raise ValidationError({"fallback_model": "The fallback must be a different model from the primary."})
        if self.is_enabled and not self.primary_model_id:
            raise ValidationError({"primary_model": "Assign a primary model before enabling this feature."})
        if self.is_enabled and self.primary_model_id and not self.primary_model.is_active:
            raise ValidationError({"primary_model": "The primary model is inactive. Activate it or choose another."})


class AIGenerationJob(TimeStampedModel):
    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        RUNNING = "running", "Running"
        SUCCEEDED = "succeeded", "Succeeded"
        FAILED = "failed", "Failed"

    feature_identifier = models.CharField(max_length=40, choices=FEATURE_CHOICES)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="ai_jobs"
    )
    subject_key = models.CharField(
        max_length=80, db_index=True, help_text="'user:<id>' or 'guest:<keyed hash of session>'."
    )
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.QUEUED)
    input_hash = models.CharField(max_length=64)
    input_snapshot = models.JSONField(default=dict, blank=True)
    result = models.JSONField(null=True, blank=True)
    error_category = models.CharField(max_length=30, blank=True)
    error_message = models.CharField(max_length=300, blank=True)
    prompt_template = models.ForeignKey(PromptTemplate, on_delete=models.SET_NULL, null=True, blank=True)
    prompt_version_number = models.PositiveIntegerField(null=True, blank=True)
    final_model = models.ForeignKey(AIModel, on_delete=models.SET_NULL, null=True, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True, help_text="Set for guest results only.")

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["subject_key", "feature_identifier", "input_hash", "status"]),
            models.Index(fields=["status", "created_at"]),
        ]
        verbose_name = "AI generation job"
        verbose_name_plural = "AI generation jobs"

    def __str__(self):
        return f"{self.feature_identifier} #{self.pk} ({self.status})"


class AIRequestLog(TimeStampedModel):
    class Role(models.TextChoices):
        PRIMARY = "primary", "Primary"
        FALLBACK = "fallback", "Fallback"

    class Outcome(models.TextChoices):
        SUCCESS = "success", "Success"
        VALIDATION_FAILED = "validation_failed", "Validation failed"
        ERROR = "error", "Provider error"

    job = models.ForeignKey(AIGenerationJob, on_delete=models.SET_NULL, null=True, blank=True, related_name="logs")
    feature_identifier = models.CharField(max_length=40, db_index=True)
    is_guest = models.BooleanField(default=False)
    provider_type = models.CharField(max_length=30)
    model = models.ForeignKey(AIModel, on_delete=models.SET_NULL, null=True, blank=True)
    model_id_text = models.CharField(max_length=150)
    role = models.CharField(max_length=10, choices=Role.choices)
    attempt_number = models.PositiveSmallIntegerField(default=1)
    outcome = models.CharField(max_length=20, choices=Outcome.choices)
    error_category = models.CharField(max_length=30, blank=True)
    error_detail = models.CharField(max_length=300, blank=True, help_text="Redacted provider message. No keys or prompts.")
    input_tokens = models.PositiveIntegerField(null=True, blank=True)
    output_tokens = models.PositiveIntegerField(null=True, blank=True)
    latency_ms = models.PositiveIntegerField(default=0)
    estimated_cost = models.DecimalField(max_digits=12, decimal_places=6, default=0)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["created_at", "feature_identifier"])]
        verbose_name = "AI request log"
        verbose_name_plural = "AI request logs"

    def __str__(self):
        return f"{self.feature_identifier} {self.model_id_text} {self.outcome}"


class AIUsageRecord(TimeStampedModel):
    subject_key = models.CharField(max_length=80)
    feature_identifier = models.CharField(max_length=40)
    usage_date = models.DateField()
    count = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["subject_key", "feature_identifier", "usage_date"], name="unique_daily_usage"
            ),
        ]
        indexes = [models.Index(fields=["usage_date"])]
        verbose_name = "AI usage record"
        verbose_name_plural = "AI usage records"

    def __str__(self):
        return f"{self.subject_key} {self.feature_identifier} {self.usage_date}: {self.count}"
