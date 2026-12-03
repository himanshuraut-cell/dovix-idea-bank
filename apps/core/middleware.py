from django.shortcuts import render

from .models import WebsiteSettings


class MaintenanceModeMiddleware:
    """Shows a maintenance page to anonymous visitors when maintenance mode is on.

    Staff members and the Django admin remain accessible so the site can be fixed.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not request.path.startswith("/admin/") and not (request.user.is_authenticated and request.user.is_staff):
            site = WebsiteSettings.load()
            if site.maintenance_mode:
                return render(request, "core/maintenance.html", {"website": site}, status=503)
        return self.get_response(request)
