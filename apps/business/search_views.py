"""Search across the signed-in user's own businesses and tasks. Owner-only; nothing from other users is returned."""
from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from django.views.decorators.http import require_http_methods

from apps.core.seo import seo_context

from .models import BusinessExecution, Task

MAX_RESULTS = 25


@login_required
@require_http_methods(["GET"])
def search(request):
    query = " ".join(request.GET.get("q", "").split())[:120]
    businesses, tasks = [], []
    if query:
        businesses = list(BusinessExecution.objects.filter(owner=request.user, roadmap__title__icontains=query)
                          .select_related("roadmap")[:MAX_RESULTS])
        tasks = list(Task.objects.filter(execution__owner=request.user, title__icontains=query, archived=False)
                     .exclude(status=Task.Status.DRAFT).select_related("execution")[:MAX_RESULTS])
    context = {
        "query": query,
        "businesses": businesses,
        "tasks": tasks,
        **seo_context("Search", noindex=True),
    }
    return render(request, "business/search.html", context)
