import logging

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST, require_GET, require_http_methods

from apps.ai_engine.services.limits import GenerationBlocked, check_limits, record_success
from apps.ai_engine.services.subjects import subject_for_request
from apps.core.models import PlatformSettings
from apps.core.seo import seo_context

from .handoff import read_handoff
from apps.core.flags import is_enabled

from .models import BusinessExecution, Roadmap, RoadmapPhase
from .ownership import owned_roadmap
from .roadmap_forms import RoadmapForm, initial_from_handoff
from .roadmap_logic import (
    PHASE_NUMBERS,
    PHASE_TITLES,
    create_roadmap,
    phase_feature,
    readiness_problem,
    status_payload,
)
from .signals import GUEST_SUBJECT_SESSION_KEY
from .tasks import generate_roadmap

logger = logging.getLogger(__name__)
WORKER_UNAVAILABLE = ("The background generator is not running. Start the Celery worker "
                      "(or enable CELERY_TASK_ALWAYS_EAGER for local use) and try again.")


def _start(roadmap, phase_numbers=None, enforce_limits=False):
    """Queue generation. Returns True when the task was accepted by the broker (or ran inline)."""
    try:
        if phase_numbers is None:
            generate_roadmap.delay(roadmap.pk)
        else:
            generate_roadmap.delay(roadmap.pk, phase_numbers, enforce_limits)
    except Exception:  # noqa: BLE001 - broker or worker not reachable
        logger.exception("Could not queue roadmap %s", roadmap.pk)
        return False
    return True


@require_http_methods(["GET", "POST"])
def roadmap_form(request):
    notice = ""
    if request.method == "POST":
        form = RoadmapForm(request.POST)
        if form.is_valid():
            problem = readiness_problem()
            subject = subject_for_request(request)
            if problem is None:
                try:
                    check_limits(subject, _phase_one_feature())
                except GenerationBlocked as exc:
                    problem = str(exc)
            if problem:
                messages.error(request, problem)
            else:
                handoff = read_handoff(request) or {}
                roadmap = create_roadmap(
                    form.to_inputs(),
                    subject,
                    validation_summary=handoff.get("validation_summary"),
                    guest_ttl_hours=PlatformSettings.load().guest_result_expiry_hours,
                )
                record_success(subject, _phase_one_feature())
                if subject.is_guest:
                    request.session[GUEST_SUBJECT_SESSION_KEY] = subject.key
                if not _start(roadmap):
                    roadmap.status = Roadmap.Status.FAILED
                    roadmap.current_stage = "Background generator not running"
                    roadmap.save(update_fields=["status", "current_stage", "updated_at"])
                    messages.error(request, WORKER_UNAVAILABLE)
                return redirect("business:roadmap_detail", pk=roadmap.pk)
    else:
        handoff = read_handoff(request)
        initial = initial_from_handoff(handoff) if handoff else {}
        if handoff:
            notice = f"Pre-filled from “{handoff.get('business_name', '')}”. Check the details, then generate."
        form = RoadmapForm(initial=initial)

    context = {
        "form": form,
        "advanced_fields": RoadmapForm.ADVANCED_FIELDS,
        "notice": notice,
        **seo_context("Generate business roadmap",
                      "Create a five-phase business roadmap from validation to scaling, tailored to your business."),
    }
    return render(request, "business/roadmap_form.html", context)


def _phase_one_feature():
    from apps.ai_engine.models import AIFeatureConfiguration
    from apps.ai_engine import features as F

    return AIFeatureConfiguration.objects.get(identifier=F.ROADMAP_PHASE_1)


def roadmap_detail(request, pk):
    roadmap = owned_roadmap(request, pk)
    phases = {p.phase_number: p for p in roadmap.phases.all()}
    rows = []
    for number in PHASE_NUMBERS:
        phase = phases.get(number)
        content = (phase.content or {}) if phase else {}
        rows.append({
            "number": number,
            "title": PHASE_TITLES[number],
            "phase": phase,
            "content": content,
            "sections": content.get("sections") or [],
            "checklist": content.get("action_checklist") or [],
        })
    done = [r for r in rows if r["phase"] and r["phase"].status == RoadmapPhase.Status.SUCCEEDED]
    finance = (phases[2].content or {}).get("financial_calculations") if 2 in phases and phases[2].content else None
    context = {
        "roadmap": roadmap,
        "rows": rows,
        "is_running": roadmap.is_running or any(
            r["phase"] and r["phase"].status == RoadmapPhase.Status.RUNNING for r in rows),
        "is_guest": subject_for_request(request).is_guest,
        "finance": finance,
        "investment": ((phases[2].content or {}).get("financial_model") or {}).get("initial_investment")
        if 2 in phases and phases[2].content else None,
        "timeline": next((r["content"].get("estimated_timeline") for r in rows
                          if r["number"] == 4 and r["content"].get("estimated_timeline")), ""),
        "all_risks": [(r["title"], risk) for r in done for risk in (r["content"].get("risks") or [])],
        "ready_count": len(done),
        "execution": BusinessExecution.objects.filter(roadmap=roadmap).first() if roadmap.owner_id == request.user.pk and request.user.is_authenticated else None,
        "execution_enabled": is_enabled("BUSINESS_EXECUTION"),
        **seo_context(roadmap.title, noindex=True),
    }
    return render(request, "business/roadmap_detail.html", context)


@require_GET
def roadmap_status(request, pk):
    roadmap = owned_roadmap(request, pk)
    return JsonResponse(status_payload(roadmap))


@require_POST
def roadmap_phase_generate(request, pk, number):
    if number not in PHASE_NUMBERS:
        return redirect("business:roadmap_detail", pk=pk)
    roadmap = owned_roadmap(request, pk)
    detail_url = reverse("business:roadmap_detail", args=[roadmap.pk])
    phase = get_object_or_404(RoadmapPhase, roadmap=roadmap, phase_number=number)

    if roadmap.is_running or phase.status == RoadmapPhase.Status.RUNNING:
        messages.info(request, "This roadmap is already generating. Wait for it to finish.")
        return redirect(detail_url)

    problem = readiness_problem()
    subject = subject_for_request(request)
    regenerate = phase.status == RoadmapPhase.Status.SUCCEEDED
    if problem is None and regenerate:
        try:
            check_limits(subject, _feature_for(number))
        except GenerationBlocked as exc:
            problem = str(exc)
    if problem:
        messages.error(request, problem)
        return redirect(detail_url)

    phase.status = RoadmapPhase.Status.PENDING
    phase.save(update_fields=["status", "updated_at"])
    if not _start(roadmap, [number], enforce_limits=regenerate):
        messages.error(request, WORKER_UNAVAILABLE)
        return redirect(detail_url)
    messages.success(request, f"Phase {number} is being {'regenerated' if regenerate else 'generated again'}.")
    return redirect(detail_url)


def _feature_for(number):
    from apps.ai_engine.models import AIFeatureConfiguration

    return AIFeatureConfiguration.objects.get(identifier=phase_feature(number))


@login_required
def saved_roadmaps(request):
    return render(request, "business/saved_roadmaps.html", {
        "roadmaps": Roadmap.objects.filter(owner=request.user),
        **seo_context("Saved roadmaps", noindex=True),
    })
