from django.conf import settings


def absolute_url(path):
    return f"{settings.SITE_BASE_URL}{path}"


def seo_context(title=None, description=None, noindex=False, request=None):
    """Build per-page SEO values. Views pass the result into their template context.

    Pages without a description fall back to the site-wide SEO description
    managed in Django Admin (WebsiteSettings).
    """
    from .models import WebsiteSettings

    site = WebsiteSettings.load()
    page_title = f"{title} | {site.site_name}" if title else site.seo_title
    return {
        "page_title": page_title,
        "meta_description": description or site.seo_description,
        "noindex": noindex,
    }


def canonical_for(request):
    return absolute_url(request.path)
