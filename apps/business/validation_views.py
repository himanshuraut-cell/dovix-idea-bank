from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST, require_http_methods

from apps.ai_engine import features as F
from apps.ai_engine.models import AIGenerationJob
from apps.ai_engine.services.generation import FeatureUnavailable, run_feature
from apps.ai_engine.services.limits import GenerationBlocked
from apps.ai_engine.services.subjects import subject_for_request
from apps.core.seo import seo_context

from .handoff import HANDOFF_SESSION_KEY, read_handoff, roadmap_handoff, store_handoff
from .models import BusinessValidation
from .ownership import owned_job
from .report import build_sections, final_assessment, summary_for_roadmap
from .signals import GUEST_SUBJECT_SESSION_KEY
from .validation_forms import ValidationForm, initial_from_names

VALIDATION_FEATURE = F.IDEA_VALIDATION


def _report_url(job_id):
    return reverse("business:validation_report", args=[job_id])


@require_http_methods(["GET", "POST"])
def validate(request):
    notice = ""
    if request.method == "POST":
        form = ValidationForm(request.POST)
        if form.is_valid():
            subject = subject_for_request(request)
            try:
                job = run_feature(VALIDATION_FEATURE, form.to_variables(), subject)
            except (GenerationBlocked, FeatureUnavailable) as exc:
                messages.error(request, str(exc))
            else:
                if job.status == AIGenerationJob.Status.FAILED:
                    messages.error(request, job.error_message)
                else:
                    if subject.is_guest:
                        request.session[GUEST_SUBJECT_SESSION_KEY] = subject.key
                    return redirect("business:validation_report", job_id=job.pk)
    else:
        if request.GET.get("blank"):
            request.session.pop(HANDOFF_SESSION_KEY, None)
        initial = {}
        refine = request.GET.get("refine", "")
        if refine.isdigit():
            job = owned_job(request, int(refine), VALIDATION_FEATURE)
            initial = initial_from_names(job.input_snapshot or {})
            notice = "Editing the inputs for this report. Change anything, then generate the report again."
        else:
            handoff = read_handoff(request)
            if handoff:
                initial = initial_from_names(handoff)
                notice = (f"Pre-filled from your idea “{handoff.get('business_name', '')}”. "
                          "Check the details, then generate the report.")
        form = ValidationForm(initial=initial)

    context = {
        "form": form,
        "advanced_fields": ValidationForm.ADVANCED_FIELDS,
        "notice": notice,
        "has_handoff": bool(read_handoff(request)) and not notice.startswith("Editing"),
        **seo_context("Validate a business idea",
                      "Check whether your business idea is worth pursuing, with market, competitor, risk and "
                      "validation analysis."),
    }
    return render(request, "business/validate.html", context)


def validation_report(request, job_id):
    job = owned_job(request, job_id, VALIDATION_FEATURE)
    report = job.result or {}
    user = request.user
    context = {
        "job": job,
        "report": report,
        "sections": build_sections(report),
        "sources": report.get("sources") or [],
        "final": final_assessment(report),
        "inputs": job.input_snapshot or {},
        "is_guest": subject_for_request(request).is_guest,
        "saved": user.is_authenticated and BusinessValidation.objects.filter(owner=user, source_job=job).exists(),
        **seo_context("Validation report", noindex=True),
    }
    return render(request, "business/validation_report.html", context)


@require_POST
def save_validation(request, job_id):
    job = owned_job(request, job_id, VALIDATION_FEATURE)
    report_url = _report_url(job.pk)
    if not request.user.is_authenticated:
        messages.info(request, "Log in or create a free account to save this report. Your results will be kept.")
        return redirect(f"{reverse('accounts:login')}?{urlencode({'next': report_url})}")
    name = (job.input_snapshot or {}).get("business_name") or "Business idea"
    saved, created = BusinessValidation.objects.get_or_create(
        owner=request.user,
        source_job=job,
        defaults={
            "title": f"Validation: {name}"[:200],
            "report": job.result,
            "input_context": job.input_snapshot or {},
        },
    )
    messages.success(request, "Report saved." if created else "This report is already saved.")
    return redirect("business:saved_validation_detail", pk=saved.pk)


@require_POST
def regenerate_validation(request, job_id):
    job = owned_job(request, job_id, VALIDATION_FEATURE)
    subject = subject_for_request(request)
    try:
        new_job = run_feature(VALIDATION_FEATURE, dict(job.input_snapshot or {}), subject)
    except (GenerationBlocked, FeatureUnavailable) as exc:
        messages.error(request, str(exc))
        return redirect(_report_url(job.pk))
    if new_job.status == AIGenerationJob.Status.FAILED:
        messages.error(request, new_job.error_message)
        return redirect(_report_url(job.pk))
    if subject.is_guest:
        request.session[GUEST_SUBJECT_SESSION_KEY] = subject.key
    messages.success(request, "A new report has been generated.")
    return redirect(_report_url(new_job.pk))


def validation_roadmap(request, job_id):
    job = owned_job(request, job_id, VALIDATION_FEATURE)
    summary = summary_for_roadmap(job.result or {})
    store_handoff(request, roadmap_handoff(job.input_snapshot, summary, source="validation", source_job_id=job.pk))
    return redirect("business:roadmap_form")


@login_required
def saved_validations(request):
    return render(request, "business/saved_validations.html", {
        "reports": BusinessValidation.objects.filter(owner=request.user),
        **seo_context("Saved validation reports", noindex=True),
    })


@login_required
def saved_validation_detail(request, pk):
    saved = get_object_or_404(BusinessValidation, pk=pk, owner=request.user)
    report = saved.report or {}
    context = {
        "saved": saved,
        "report": report,
        "sections": build_sections(report),
        "sources": report.get("sources") or [],
        "final": final_assessment(report),
        "inputs": saved.input_context or {},
        **seo_context(saved.title, noindex=True),
    }
    return render(request, "business/saved_validation_detail.html", context)


@login_required
def saved_validation_roadmap(request, pk):
    saved = get_object_or_404(BusinessValidation, pk=pk, owner=request.user)
    summary = summary_for_roadmap(saved.report or {})
    store_handoff(request, roadmap_handoff(saved.input_context, summary, source="validation",
                                           source_job_id=saved.source_job_id))
    return redirect("business:roadmap_form")
