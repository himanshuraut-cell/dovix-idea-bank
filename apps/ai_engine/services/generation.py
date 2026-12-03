"""The generation workflow: limits, prompt rendering, provider calls, validation, retry and fallback.

Synchronous entry point: run_feature(). Roadmap phases wrap this in Celery tasks in Step 5.
"""
import hashlib
import json
import logging
import time
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from apps.core.models import PlatformSettings

from ..models import AIFeatureConfiguration, AIGenerationJob, AIRequestLog
from ..providers.base import RETRYABLE, UNKNOWN, USER_MESSAGES, AIProviderError, AIRequest
from ..providers.adapters import get_adapter
from .limits import check_limits, record_success
from .templating import render_user_prompt
from .validation import ResponseInvalid, parse_and_validate, response_instructions

logger = logging.getLogger(__name__)


class FeatureUnavailable(Exception):
    """The feature is disabled or not fully configured. The message is safe to show users."""


def _input_hash(feature_identifier, variables, prompt_identifier, prompt_version):
    payload = json.dumps(
        {"feature": feature_identifier, "variables": variables, "prompt": prompt_identifier, "version": prompt_version},
        sort_keys=True,
        default=str,
    )
    return hashlib.sha256(payload.encode()).hexdigest()


def _backoff(attempt):
    delay = getattr(settings, "AI_RETRY_BACKOFF_SECONDS", 1)
    if delay:
        time.sleep(delay * attempt)


def _log_attempt(job, feature, subject, model, role, attempt, outcome, latency_ms,
                 category="", detail="", response=None):
    input_tokens = getattr(response, "input_tokens", None)
    output_tokens = getattr(response, "output_tokens", None)
    cost = model.estimate_cost(input_tokens, output_tokens) if response is not None else 0
    AIRequestLog.objects.create(
        job=job,
        feature_identifier=feature.identifier,
        is_guest=subject.is_guest,
        provider_type=model.provider.provider_type,
        model=model,
        model_id_text=model.api_model_id[:150],
        role=role,
        attempt_number=attempt,
        outcome=outcome,
        error_category=category,
        error_detail=(detail or "")[:300],
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        latency_ms=latency_ms,
        estimated_cost=cost,
    )


def run_feature(feature_identifier, variables, subject, *, owner=None, enforce_limits=True, require_enabled=True):
    """Run one AI feature and return a finished AIGenerationJob.

    Raises GenerationBlocked (limits) or FeatureUnavailable (configuration). Provider failures
    do not raise; they return a job with status 'failed' and a user-safe message.
    Admin tests pass enforce_limits=False and require_enabled=False.
    """
    feature = (
        AIFeatureConfiguration.objects.select_related(
            "primary_model__provider", "fallback_model__provider", "prompt_template", "response_schema"
        )
        .filter(identifier=feature_identifier)
        .first()
    )
    if feature is None or (require_enabled and not feature.is_enabled):
        raise FeatureUnavailable("This feature is currently unavailable.")

    primary = feature.primary_model
    if primary is None or not primary.is_active or not primary.provider.is_active:
        raise FeatureUnavailable("This feature is not fully configured yet.")

    prompt = feature.prompt_template
    if not prompt.is_active:
        raise FeatureUnavailable("This feature is not fully configured yet.")

    if enforce_limits:
        check_limits(subject, feature)

    platform = PlatformSettings.load()
    user_prompt = render_user_prompt(prompt.user_prompt_template, variables, prompt.supported_variables)
    input_hash = _input_hash(feature.identifier, variables, prompt.identifier, prompt.version)

    in_flight = AIGenerationJob.objects.filter(
        subject_key=subject.key,
        feature_identifier=feature.identifier,
        input_hash=input_hash,
        status__in=[AIGenerationJob.Status.QUEUED, AIGenerationJob.Status.RUNNING],
    ).first()
    if in_flight is not None:
        return in_flight

    now = timezone.now()
    job = AIGenerationJob.objects.create(
        feature_identifier=feature.identifier,
        owner=getattr(subject, "user", None) or owner,
        subject_key=subject.key,
        status=AIGenerationJob.Status.RUNNING,
        input_hash=input_hash,
        input_snapshot={k: str(v)[:4000] for k, v in variables.items()},
        prompt_template=prompt,
        prompt_version_number=prompt.version,
        started_at=now,
        expires_at=now + timedelta(hours=platform.guest_result_expiry_hours) if subject.is_guest else None,
    )

    timeout = feature.request_timeout_seconds or platform.ai_request_timeout_seconds
    candidates = [(primary, AIRequestLog.Role.PRIMARY)]
    fallback = feature.fallback_model
    if (fallback is not None and fallback.pk != primary.pk
            and fallback.is_active and fallback.provider.is_active):
        candidates.append((fallback, AIRequestLog.Role.FALLBACK))

    result = None
    final_model = None
    last_category = ""
    last_detail = ""
    attempt_no = 0
    correction = ""  # Set after a rejected answer, so the next attempt can fix exactly what was wrong.
    field_names = response_instructions(feature.response_schema.json_schema)

    for model, role in candidates:
        adapter = get_adapter(model.provider)
        for _ in range(feature.retry_limit + 1):
            attempt_no += 1
            request = AIRequest(
                system_prompt=prompt.system_prompt,
                user_prompt=user_prompt + "\n\n" + field_names + correction,
                max_output_tokens=feature.max_output_tokens or model.max_output_tokens,
                temperature=model.temperature,
                timeout=timeout,
                expect_json=True,
            )
            started = time.monotonic()
            try:
                response = adapter.generate(model, request)
            except AIProviderError as exc:
                latency = int((time.monotonic() - started) * 1000)
                _log_attempt(job, feature, subject, model, role, attempt_no,
                             AIRequestLog.Outcome.ERROR, latency, exc.category, exc.detail)
                last_category, last_detail = exc.category, exc.detail
                if exc.category not in RETRYABLE:
                    break
                _backoff(attempt_no)
                continue

            try:
                data = parse_and_validate(response.text, feature.response_schema.json_schema)
            except ResponseInvalid as exc:
                finish = response.finish_reason or "none"
                _log_attempt(job, feature, subject, model, role, attempt_no,
                             AIRequestLog.Outcome.VALIDATION_FAILED, response.latency_ms,
                             "validation", f"{exc} (finish reason: {finish})", response)
                last_category, last_detail = "validation", str(exc)
                correction = (
                    "\n\nYour previous answer was rejected because: " + str(exc)[:800] + ". "
                    "Return the complete JSON object again. Include every required field, use JSON arrays "
                    "for every list field, and return nothing except the JSON object."
                )
                continue

            _log_attempt(job, feature, subject, model, role, attempt_no,
                         AIRequestLog.Outcome.SUCCESS, response.latency_ms, response=response)
            result, final_model = data, model
            break

        if result is not None:
            break
        if last_category not in RETRYABLE:
            break

    job.attempts = attempt_no
    job.finished_at = timezone.now()
    if result is not None:
        job.status = AIGenerationJob.Status.SUCCEEDED
        job.result = result
        job.final_model = final_model
        job.error_category = ""
        job.error_message = ""
        if enforce_limits:
            record_success(subject, feature)
    else:
        category = last_category or UNKNOWN
        job.status = AIGenerationJob.Status.FAILED
        job.error_category = category
        job.error_message = USER_MESSAGES.get(category, USER_MESSAGES[UNKNOWN])
        logger.warning("AI feature %s failed after %s attempt(s): %s", feature.identifier, attempt_no, category)
        if last_detail:
            logger.info("AI feature %s failure detail: %s", feature.identifier, last_detail[:300])
    job.save()
    return job
