"""Friendly page for a business that no longer exists (for example, deleted after a notification was sent).

Only applies when the business does not exist at all. A business that exists but belongs to someone else keeps the
normal 404, so the page never reveals whether another user's business exists.
"""
import re

from django.shortcuts import render

from .models import BusinessExecution

EXECUTION_PATH = re.compile(r"^/execution/(\d+)(/|$)")


class DeletedBusinessMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if response.status_code != 404:
            return response
        match = EXECUTION_PATH.match(request.path)
        if not match or BusinessExecution.objects.filter(pk=int(match.group(1))).exists():
            return response
        user = getattr(request, "user", None)
        signed_in = bool(user and user.is_authenticated)
        return render(request, "business/business_deleted.html", {
            "base_template": "app_base.html" if signed_in else "base.html",
        }, status=404)
