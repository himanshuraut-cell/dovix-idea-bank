from django.core.cache import cache
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from django.urls import reverse


class TimeStampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class WebsiteSettings(TimeStampedModel):
    """Singleton holding site-wide settings. Exactly one row (pk=1) exists."""

    CACHE_KEY = "website_settings"

    site_name = models.CharField(max_length=120, default="Dovix Idea Bank")
    tagline = models.CharField(max_length=255, blank=True, default="AI-powered business planning")
    logo = models.ImageField(upload_to="branding/", blank=True)
    favicon = models.ImageField(upload_to="branding/", blank=True)

    contact_email = models.EmailField(blank=True)
    contact_phone = models.CharField(max_length=40, blank=True)
    contact_address = models.TextField(blank=True)

    footer_text = models.TextField(blank=True, help_text="Short paragraph shown in the footer.")
    ai_disclaimer_short = models.CharField(
        max_length=400,
        blank=True,
        default="AI-generated content is for planning purposes only. Verify legal, tax and financial "
        "details with official sources or a qualified professional.",
    )

    social_facebook = models.URLField(blank=True)
    social_x = models.URLField(blank=True, verbose_name="X (Twitter) URL")
    social_linkedin = models.URLField(blank=True)
    social_instagram = models.URLField(blank=True)

    seo_title = models.CharField(max_length=70, default="Dovix Idea Bank | Discover, Validate and Plan Your Business")
    seo_description = models.CharField(
        max_length=160,
        default="Discover business ideas, validate them and generate a five-phase business roadmap with AI.",
    )

    maintenance_mode = models.BooleanField(default=False, help_text="When on, public pages show a maintenance notice.")
    maintenance_message = models.CharField(
        max_length=300,
        blank=True,
        default="We are performing scheduled maintenance. Please check back shortly.",
    )

    class Meta:
        verbose_name = "website settings"
        verbose_name_plural = "website settings"

    def __str__(self):
        return "Website settings"

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)
        cache.delete(self.CACHE_KEY)

    def delete(self, *args, **kwargs):
        # The singleton must not be deleted.
        return None

    @classmethod
    def load(cls):
        cached = cache.get(cls.CACHE_KEY)
        if cached is not None:
            return cached
        obj, _ = cls.objects.get_or_create(pk=1)
        cache.set(cls.CACHE_KEY, obj, 300)
        return obj


class WebsiteSection(TimeStampedModel):
    """Editable homepage content block, identified by a stable section_key."""

    section_key = models.SlugField(
        max_length=60,
        unique=True,
        help_text="Stable identifier used by templates, e.g. hero, option_discover. Do not change once in use.",
    )
    title = models.CharField(max_length=200, blank=True)
    subtitle = models.TextField(blank=True)
    body = models.TextField(
        blank=True,
        help_text="Plain text. For list-style sections, put one item per line.",
    )
    icon_class = models.CharField(
        max_length=80,
        blank=True,
        help_text="Font Awesome class, e.g. 'fa-solid fa-lightbulb'.",
    )
    button_label = models.CharField(max_length=60, blank=True)
    button_url = models.CharField(max_length=300, blank=True, help_text="Relative path such as /validate-business-idea/")
    display_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["display_order", "id"]
        verbose_name = "website section"
        verbose_name_plural = "website sections"

    def __str__(self):
        return self.title or self.section_key

    @property
    def body_items(self):
        return [line.strip() for line in self.body.splitlines() if line.strip()]


class NavigationItem(TimeStampedModel):
    class Location(models.TextChoices):
        HEADER = "header", "Header"
        FOOTER = "footer", "Footer"

    label = models.CharField(max_length=60)
    url = models.CharField(max_length=300, help_text="Relative path such as / or /about/, or a full https URL.")
    location = models.CharField(max_length=10, choices=Location.choices, default=Location.HEADER)
    open_in_new_tab = models.BooleanField(default=False)
    display_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["location", "display_order", "id"]
        verbose_name = "navigation item"
        verbose_name_plural = "navigation items"

    def __str__(self):
        return f"{self.get_location_display()}: {self.label}"


class FAQ(TimeStampedModel):
    question = models.CharField(max_length=300)
    answer = models.TextField()
    display_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["display_order", "id"]
        verbose_name = "FAQ"
        verbose_name_plural = "FAQs"

    def __str__(self):
        return self.question


class StaticPage(TimeStampedModel):
    """Plain-text content pages such as About Us, Privacy Policy and Terms."""

    slug = models.SlugField(max_length=80, unique=True)
    title = models.CharField(max_length=200)
    body = models.TextField(help_text="Plain text. Blank lines create new paragraphs.")
    meta_description = models.CharField(max_length=160, blank=True)
    last_reviewed_on = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["title"]
        verbose_name = "static page"
        verbose_name_plural = "static pages"

    def __str__(self):
        return self.title

    def get_absolute_url(self):
        return reverse("core:static_page", kwargs={"slug": self.slug})


class PlatformSettings(TimeStampedModel):
    """Singleton for platform-wide AI and usage controls (pk=1)."""

    ai_enabled = models.BooleanField(
        default=True,
        help_text="Master switch. When off, no AI feature can generate anything.",
    )
    max_daily_ai_requests = models.PositiveIntegerField(
        default=0,
        help_text="Maximum successful AI generations per day across all users. 0 means no cap.",
    )
    monthly_ai_spend_cap_usd = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=0,
        help_text="Stop generating when the estimated spend this calendar month reaches this amount. 0 means no cap. "
        "Costs are estimates from configured model prices, not provider invoices.",
    )
    guest_result_expiry_hours = models.PositiveIntegerField(
        default=72,
        help_text="How long guest-generated results are kept before they are removed.",
    )
    discovery_idea_count = models.PositiveSmallIntegerField(
        default=5,
        validators=[MinValueValidator(1), MaxValueValidator(10)],
        help_text="How many business ideas Idea Discovery generates per request.",
    )
    daily_action_count = models.PositiveSmallIntegerField(
        default=5, validators=[MinValueValidator(1), MaxValueValidator(10)],
        help_text="How many actions a daily plan recommends by default.")
    daily_action_max = models.PositiveSmallIntegerField(
        default=8, validators=[MinValueValidator(1), MaxValueValidator(15)],
        help_text="The most actions any daily plan may contain.")
    daily_plan_refreshes_per_day = models.PositiveSmallIntegerField(
        default=3, validators=[MaxValueValidator(20)],
        help_text="How many times a user can refresh today's plan manually.")
    ai_request_timeout_seconds = models.PositiveIntegerField(
        default=60,
        help_text="Default timeout for AI requests when a feature does not set its own.",
    )

    class Meta:
        verbose_name = "platform settings"
        verbose_name_plural = "platform settings"

    def __str__(self):
        return "Platform settings"

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        return None

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class FeatureFlag(TimeStampedModel):
    """Turns a platform feature on or off without redeployment. Checked in views and services,
    so a disabled feature cannot be reached through a direct URL."""

    key = models.CharField(
        max_length=60,
        unique=True,
        validators=[RegexValidator(r"^[A-Z][A-Z0-9_]*$", "Use upper-case letters, digits and underscores.")],
        help_text="Stable identifier used in code, for example BUSINESS_EXECUTION. Do not rename.",
    )
    name = models.CharField(max_length=120)
    description = models.CharField(max_length=300, blank=True)
    is_enabled = models.BooleanField(default=False)

    class Meta:
        ordering = ["key"]
        verbose_name = "feature flag"
        verbose_name_plural = "feature flags"

    def __str__(self):
        return f"{self.key} ({'on' if self.is_enabled else 'off'})"


class Notification(TimeStampedModel):
    """An in-app message for one user. A dedupe key stops the same event from notifying twice."""

    user = models.ForeignKey("accounts.User", on_delete=models.CASCADE, related_name="notifications")
    kind = models.CharField(max_length=40)
    title = models.CharField(max_length=200)
    body = models.CharField(max_length=500, blank=True)
    link = models.CharField(max_length=300, blank=True, help_text="A path inside the site.")
    dedupe_key = models.CharField(max_length=120, blank=True)
    is_read = models.BooleanField(default=False)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["user", "is_read", "created_at"])]
        constraints = [
            models.UniqueConstraint(fields=["user", "dedupe_key"], condition=~models.Q(dedupe_key=""),
                                    name="unique_notification_per_event"),
        ]
        verbose_name = "notification"
        verbose_name_plural = "notifications"

    def __str__(self):
        return self.title
