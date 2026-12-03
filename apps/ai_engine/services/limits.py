"""Usage limits and cost controls. Checked before a generation starts; usage is recorded on success."""
from django.db.models import F, Sum
from django.utils import timezone

from apps.core.models import PlatformSettings

from ..models import AIRequestLog, AIUsageRecord


class GenerationBlocked(Exception):
    """Raised when a limit or switch prevents generation. The message is safe to show users."""


def check_limits(subject, feature, when=None):
    when = when or timezone.localdate()
    platform = PlatformSettings.load()

    if not platform.ai_enabled:
        raise GenerationBlocked("AI generation is paused right now. Please try again later.")

    if platform.max_daily_ai_requests:
        used_today = AIUsageRecord.objects.filter(usage_date=when).aggregate(total=Sum("count"))["total"] or 0
        if used_today >= platform.max_daily_ai_requests:
            raise GenerationBlocked("Today's AI capacity has been reached. Please try again tomorrow.")

    if platform.monthly_ai_spend_cap_usd:
        month_start = when.replace(day=1)
        spent = (
            AIRequestLog.objects.filter(created_at__date__gte=month_start)
            .aggregate(total=Sum("estimated_cost"))["total"]
            or 0
        )
        if spent >= platform.monthly_ai_spend_cap_usd:
            raise GenerationBlocked("The monthly AI usage budget has been reached. Please try again next month.")

    limit = feature.guest_usage_limit if subject.is_guest else feature.registered_usage_limit
    used = (
        AIUsageRecord.objects.filter(
            subject_key=subject.key, feature_identifier=feature.identifier, usage_date=when
        )
        .values_list("count", flat=True)
        .first()
        or 0
    )
    if used >= limit:
        message = f"You have reached today's limit of {limit} for this feature. Please try again tomorrow."
        if subject.is_guest:
            message += " Create a free account to get a higher limit."
        raise GenerationBlocked(message)


def record_success(subject, feature, when=None):
    when = when or timezone.localdate()
    record, _ = AIUsageRecord.objects.get_or_create(
        subject_key=subject.key, feature_identifier=feature.identifier, usage_date=when
    )
    AIUsageRecord.objects.filter(pk=record.pk).update(count=F("count") + 1)
