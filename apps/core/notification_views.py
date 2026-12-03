from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.core.seo import seo_context

from .models import Notification


@login_required
def notifications_page(request):
    qs = Notification.objects.filter(user=request.user)
    page = Paginator(qs, 25).get_page(request.GET.get("page"))
    return render(request, "core/notifications.html", {
        "page": page,
        "unread": qs.filter(is_read=False).count(),
        **seo_context("Notifications", noindex=True),
    })


@login_required
@require_POST
def notification_read(request, pk):
    note = get_object_or_404(Notification, pk=pk, user=request.user)
    if not note.is_read:
        note.is_read = True
        note.save(update_fields=["is_read", "updated_at"])
    if note.link.startswith("/"):
        return redirect(note.link)
    return redirect("core:notifications")


@login_required
@require_POST
def notifications_read_all(request):
    Notification.objects.filter(user=request.user, is_read=False).update(is_read=True)
    return redirect("core:notifications")
