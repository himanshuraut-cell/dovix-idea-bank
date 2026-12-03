from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST, require_http_methods

from apps.ai_engine import features as F
from apps.ai_engine.models import AIGenerationJob
from apps.ai_engine.services.generation import FeatureUnavailable, run_feature
from apps.ai_engine.services.limits import GenerationBlocked
from apps.ai_engine.services.subjects import subject_for_request
from apps.core.seo import seo_context

from .forms import DiscoveryForm
from .handoff import HANDOFF_TARGETS, build_handoff, store_handoff
from .models import BusinessIdea
from .ownership import item_or_404, owned_job
from .signals import GUEST_SUBJECT_SESSION_KEY


def _owned_discovery_job(request, job_id):
    """Return a successful discovery job that belongs to this visitor (guest session or user)."""
    return owned_job(request, job_id, F.IDEA_DISCOVERY)


def _idea_or_404(ideas, index):
    return item_or_404(ideas, index)


@require_http_methods(["GET", "POST"])
def discover(request):
    if request.method == "POST":
        form = DiscoveryForm(request.POST)
        if form.is_valid():
            subject = subject_for_request(request)
            try:
                job = run_feature(F.IDEA_DISCOVERY, form.to_variables(), subject)
            except (GenerationBlocked, FeatureUnavailable) as exc:
                messages.error(request, str(exc))
            else:
                if job.status == AIGenerationJob.Status.FAILED:
                    messages.error(request, job.error_message)
                else:
                    if subject.is_guest:
                        request.session[GUEST_SUBJECT_SESSION_KEY] = subject.key
                    return redirect("business:results", job_id=job.pk)
    else:
        form = DiscoveryForm()
    context = {
        "form": form,
        "advanced_fields": DiscoveryForm.ADVANCED_FIELDS,
        **seo_context("Discover Business Ideas",
                      "Find personalised business ideas based on your sector, budget and skills."),
    }
    return render(request, "business/discover.html", context)


def results(request, job_id):
    job = _owned_discovery_job(request, job_id)
    ideas = (job.result or {}).get("ideas", [])
    context = {
        "job": job,
        "cards": list(enumerate(ideas)),
        "inputs": job.input_snapshot or {},
        "is_guest": subject_for_request(request).is_guest,
        **seo_context("Your business ideas", noindex=True),
    }
    return render(request, "business/results.html", context)


def idea_detail(request, job_id, index):
    job = _owned_discovery_job(request, job_id)
    idea = _idea_or_404(job.result.get("ideas", []), index)
    context = {
        "idea": idea,
        "job": job,
        "index": index,
        "inputs": job.input_snapshot or {},
        "is_guest": subject_for_request(request).is_guest,
        "saved": request.user.is_authenticated and BusinessIdea.objects.filter(
            owner=request.user, source_job=job, source_index=index).exists(),
        **seo_context(idea.get("business_name", "Business idea"), noindex=True),
    }
    return render(request, "business/idea_detail.html", context)


@require_POST
def save_idea(request, job_id, index):
    job = _owned_discovery_job(request, job_id)
    idea = _idea_or_404(job.result.get("ideas", []), index)
    detail_url = reverse("business:idea_detail", args=[job.pk, index])
    if not request.user.is_authenticated:
        messages.info(request, "Log in or create a free account to save this idea. Your results will be kept.")
        return redirect(f"{reverse('accounts:login')}?{urlencode({'next': detail_url})}")

    saved, created = BusinessIdea.objects.get_or_create(
        owner=request.user,
        source_job=job,
        source_index=index,
        defaults={
            "title": idea.get("business_name", "Business idea")[:200],
            "idea_data": idea,
            "input_context": job.input_snapshot or {},
        },
    )
    messages.success(request, "Idea saved." if created else "This idea is already in your saved ideas.")
    return redirect("business:saved_idea_detail", pk=saved.pk)


def handoff(request, job_id, index, target):
    if target not in HANDOFF_TARGETS:
        raise Http404
    job = _owned_discovery_job(request, job_id)
    idea = _idea_or_404(job.result.get("ideas", []), index)
    store_handoff(request, build_handoff(idea, job.input_snapshot, source_job_id=job.pk, source_index=index))
    return redirect(_target_url(target))


@login_required
def saved_ideas(request):
    ideas = BusinessIdea.objects.filter(owner=request.user)
    return render(request, "business/saved_ideas.html", {
        "ideas": ideas,
        **seo_context("Saved ideas", noindex=True),
    })


@login_required
def saved_idea_detail(request, pk):
    saved = get_object_or_404(BusinessIdea, pk=pk, owner=request.user)
    return render(request, "business/saved_idea_detail.html", {
        "saved": saved,
        "idea": saved.idea_data,
        "inputs": saved.input_context,
        **seo_context(saved.title, noindex=True),
    })


@login_required
def saved_idea_handoff(request, pk, target):
    if target not in HANDOFF_TARGETS:
        raise Http404
    saved = get_object_or_404(BusinessIdea, pk=pk, owner=request.user)
    store_handoff(request, build_handoff(saved.idea_data, saved.input_context,
                                         source_job_id=saved.source_job_id, source_index=saved.source_index))
    return redirect(_target_url(target))


def _target_url(target):
    return reverse("business:validate") if target == "validate" else reverse("business:roadmap_form")


@login_required
def my_businesses(request):
    from .models import BusinessExecution, Roadmap
    from .progress import readiness

    executions = list(BusinessExecution.objects.filter(owner=request.user).select_related("roadmap")
                      .order_by("-created_at"))
    rows = [{"execution": e, "readiness": readiness(e)} for e in executions]
    started = [e.roadmap_id for e in executions]
    not_started = Roadmap.objects.filter(owner=request.user).exclude(pk__in=started).order_by("-created_at")
    return render(request, "business/my_businesses.html", {
        "rows": rows,
        "not_started": not_started,
        **seo_context("My businesses", noindex=True),
    })
