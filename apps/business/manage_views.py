from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.views.decorators.http import require_POST

from .dashboard import SAVED_KINDS

MAX_TITLE = 200


def _saved_item(request, kind, pk):
    model = SAVED_KINDS.get(kind)
    if model is None:
        raise Http404
    # Owner-only: other users' items are a 404, never a permission hint.
    return get_object_or_404(model, pk=pk, owner=request.user)


@login_required
@require_POST
def rename_item(request, kind, pk):
    item = _saved_item(request, kind, pk)
    title = request.POST.get("title", "").strip()
    if not title:
        messages.error(request, "Enter a name for this item.")
    elif len(title) > MAX_TITLE:
        messages.error(request, f"Keep the name under {MAX_TITLE} characters.")
    else:
        item.title = title
        item.save(update_fields=["title", "updated_at"])
        messages.success(request, "Name updated.")
    return redirect(reverse("accounts:dashboard"))


@login_required
@require_POST
def delete_item(request, kind, pk):
    item = _saved_item(request, kind, pk)
    name = item.title
    item.delete()
    messages.success(request, f"“{name}” was deleted.")
    return redirect(reverse("accounts:dashboard"))
