from .models import Notification, NavigationItem, WebsiteSettings
from .seo import canonical_for


def site_context(request):
    """Site-wide values available to every template.

    Navigation and branding come from the database so administrators can edit
    them in Django Admin without a deployment.
    """
    site = WebsiteSettings.load()
    navigation = NavigationItem.objects.filter(is_active=True)
    return {
        # Named "website" (not "site") because django.contrib.auth views put their own
        # "site" object into the template context, which would shadow this value.
        "website": site,
        "header_nav": [item for item in navigation if item.location == NavigationItem.Location.HEADER],
        "footer_nav": [item for item in navigation if item.location == NavigationItem.Location.FOOTER],
        "canonical_url": canonical_for(request),
    }


def notifications(request):
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {}
    return {"unread_notifications": Notification.objects.filter(user=user, is_read=False).count()}


def page_layout(request):
    """Which base template a page extends: the sidebar workspace layout for signed-in users, the public one otherwise."""
    user = getattr(request, "user", None)
    signed_in = user is not None and user.is_authenticated
    return {"app_layout": "app_base.html" if signed_in else "base.html"}
