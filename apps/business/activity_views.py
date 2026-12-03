from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_http_methods

from apps.core.flags import require_feature
from apps.core.seo import seo_context

from .models import BusinessExecution, BusinessGapActivity, TaskActivity

PAGE_SIZE = 30


@login_required
@require_feature("BUSINESS_EXECUTION")
@require_http_methods(["GET"])
def activity_page(request, pk):
    """One time-ordered history for a business: task, dependency, plan, gap and money changes."""
    execution = get_object_or_404(BusinessExecution, pk=pk, owner=request.user)
    entries = []
    for item in TaskActivity.objects.filter(execution=execution).select_related("actor")[:500]:
        entries.append({"when": item.created_at, "who": item.actor, "what": item.detail or item.action,
                        "kind": item.action.replace("_", " ")})
    for item in BusinessGapActivity.objects.filter(gap__execution=execution).select_related("actor", "gap")[:500]:
        entries.append({"when": item.created_at, "who": item.actor, "what": f"{item.gap.title}: {item.detail}",
                        "kind": "gap " + item.action.replace("_", " ")})
    entries.sort(key=lambda entry: entry["when"], reverse=True)
    page = Paginator(entries, PAGE_SIZE).get_page(request.GET.get("page"))
    return render(request, "business/activity.html", {
        "execution": execution,
        "page": page,
        **seo_context("Activity", noindex=True),
    })
