"""Background generation for business roadmaps (Celery).

Phases run in order, because each phase uses the summaries of earlier phases. Every phase is saved as
soon as it finishes. A failed phase is recorded on its own and does not stop the others.
"""
import logging

from celery import shared_task
from django.utils import timezone

from apps.ai_engine import features as F
from apps.ai_engine.models import AIGenerationJob
from apps.ai_engine.services.generation import FeatureUnavailable, run_feature
from apps.ai_engine.services.limits import GenerationBlocked
from apps.ai_engine.services.subjects import subject_from_key

from .models import Roadmap, RoadmapPhase
from .roadmap_logic import (
    PHASE_NUMBERS,
    PHASE_TITLES,
    finalize_status,
    finance_block,
    normalize_content,
    phase_feature,
    phase_variables,
)

logger = logging.getLogger(__name__)
GENERIC_FAILURE = "Something went wrong while generating this phase. Please try again."


def _fail(phase, message):
    phase.status = RoadmapPhase.Status.FAILED
    phase.error_message = message[:300]
    phase.attempts += 1
    phase.save(update_fields=["status", "error_message", "attempts", "updated_at"])


@shared_task(name="business.generate_roadmap")
def generate_roadmap(roadmap_id, phase_numbers=None, enforce_limits=False):
    """Generate the given phases (all five by default), in order."""
    roadmap = Roadmap.objects.get(pk=roadmap_id)
    numbers = sorted(phase_numbers or PHASE_NUMBERS)
    subject = subject_from_key(roadmap.subject_key)

    if roadmap.started_at is None:
        roadmap.started_at = timezone.now()
    roadmap.status = Roadmap.Status.GENERATING
    roadmap.finished_at = None
    roadmap.current_stage = ("Analysing business requirements" if phase_numbers is None
                             else f"Regenerating Phase {numbers[0]}")
    roadmap.save()

    for number in numbers:
        phase = roadmap.phases.get(phase_number=number)
        roadmap.current_stage = f"Generating Phase {number}: {PHASE_TITLES[number]}"
        roadmap.save(update_fields=["current_stage", "updated_at"])

        phase.status = RoadmapPhase.Status.RUNNING
        phase.error_message = ""
        phase.save(update_fields=["status", "error_message", "updated_at"])

        try:
            job = run_feature(phase_feature(number), phase_variables(roadmap, number), subject,
                              enforce_limits=enforce_limits)
        except (FeatureUnavailable, GenerationBlocked) as exc:
            _fail(phase, str(exc))
            continue
        except Exception:  # noqa: BLE001 - one phase must not stop the roadmap; details go to the log
            logger.exception("Roadmap %s phase %s failed unexpectedly", roadmap.pk, number)
            _fail(phase, GENERIC_FAILURE)
            continue

        phase.job = job
        phase.attempts += 1
        if job.status == AIGenerationJob.Status.SUCCEEDED:
            content = normalize_content(job.result)
            if number == 2:
                content = finance_block(content)
            phase.content = content
            phase.status = RoadmapPhase.Status.SUCCEEDED
            phase.error_message = ""
        else:
            phase.status = RoadmapPhase.Status.FAILED
            phase.error_message = job.error_message[:300]
        phase.save()

    roadmap.current_stage = "Preparing final roadmap"
    roadmap.save(update_fields=["current_stage", "updated_at"])
    finalize_status(roadmap)
    return roadmap.status


@shared_task(name="business.generate_phase_tasks")
def generate_phase_tasks(job_id):
    """Generate draft tasks for one roadmap phase. Retrying a job is safe: the job records its own outcome."""
    from .models import TaskGenerationJob
    from .task_generation import run_phase_generation

    job = TaskGenerationJob.objects.select_related("execution__owner", "execution__roadmap").get(pk=job_id)
    if job.status == TaskGenerationJob.Status.SUCCEEDED:
        return job.status
    return run_phase_generation(job).status


@shared_task(name="business.run_business_audit")
def run_business_audit(audit_id):
    """Run one business gap audit. Retrying a finished audit does nothing."""
    from .gap_service import run_audit
    from .models import BusinessAudit

    audit = BusinessAudit.objects.select_related("execution__owner", "execution__roadmap").get(pk=audit_id)
    if audit.status == BusinessAudit.Status.SUCCEEDED:
        return audit.status
    return run_audit(audit).status


@shared_task(name="business.run_due_audits")
def run_due_audits():
    """Scheduled by Celery Beat every 10 minutes. Queues audits that are due and whose data has changed."""
    from .gap_service import schedule_due_audits

    queued = schedule_due_audits()
    for audit in queued:
        run_business_audit.delay(audit.pk)
    return len(queued)


@shared_task(name="business.generate_daily_plan")
def generate_daily_plan(plan_id):
    """Fill in one daily plan. A plan that is already ready is left alone."""
    from .daily_plan import generate_plan
    from .models import DailyActionPlan

    plan = DailyActionPlan.objects.select_related("execution__owner", "execution__roadmap").get(pk=plan_id)
    if plan.status == DailyActionPlan.Status.READY:
        return plan.status
    return generate_plan(plan).status


@shared_task(name="business.generate_due_daily_plans")
def generate_due_daily_plans():
    """Scheduled every 10 minutes. Creates today's automatic plan for businesses that are due."""
    from .daily_plan import due_plans

    plans = due_plans()
    for plan in plans:
        generate_daily_plan.delay(plan.pk)
    return len(plans)


@shared_task(name="business.notify_due_tasks")
def notify_due_tasks():
    """Scheduled every 10 minutes. Tells owners about tasks due tomorrow or already overdue. Once per day per task."""
    from datetime import timedelta

    from django.utils import timezone

    from . import notify
    from .models import Task

    today = timezone.localdate()
    due = (Task.objects.filter(archived=False, due_date__isnull=False, due_date__lte=today + timedelta(days=1))
           .exclude(status__in=["completed", "not_applicable", "draft"])
           .select_related("execution__owner"))
    count = 0
    for task in due:
        notify.due_soon(task, today)
        count += 1
    return count


@shared_task(name="business.run_due_competitor_checks")
def run_due_competitor_checks():
    """Scheduled every 10 minutes. Reads the competitor websites that are due, when monitoring is on."""
    from apps.core.flags import is_enabled

    from .competitor_service import run_due_checks

    if not is_enabled("COMPETITOR_MONITORING"):
        return 0
    return run_due_checks()
