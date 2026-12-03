"""Shared access rule for AI results: only the visitor who created a result (guest session or user) can open it."""
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone

from apps.ai_engine.models import AIGenerationJob
from apps.ai_engine.services.subjects import subject_for_request


def owned_job(request, job_id, feature_identifier):
    job = get_object_or_404(
        AIGenerationJob,
        pk=job_id,
        feature_identifier=feature_identifier,
        status=AIGenerationJob.Status.SUCCEEDED,
    )
    if job.subject_key != subject_for_request(request).key:
        raise Http404
    if job.expires_at and job.expires_at <= timezone.now():
        raise Http404
    return job


def owned_roadmap(request, pk):
    from .models import Roadmap

    roadmap = get_object_or_404(Roadmap, pk=pk)
    if roadmap.subject_key != subject_for_request(request).key:
        raise Http404
    if roadmap.expires_at and roadmap.expires_at <= timezone.now():
        raise Http404
    return roadmap


def item_or_404(items, index):
    if not 0 <= index < len(items):
        raise Http404
    return items[index]
