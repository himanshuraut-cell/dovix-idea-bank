from types import SimpleNamespace
from urllib.parse import urlparse

from django.conf import settings
from django.contrib.sitemaps import Sitemap
from django.urls import reverse


class StaticViewSitemap(Sitemap):
    """Public, indexable pages only. Private reports, roadmaps and guest results are excluded.

    URLs are built from SITE_BASE_URL (the same base used for canonical tags),
    not from the incoming request host, so sitemap entries are consistent.
    """

    changefreq = "weekly"
    priority = 0.8

    def get_urls(self, page=1, site=None, protocol=None):
        base = urlparse(settings.SITE_BASE_URL)
        fixed_site = SimpleNamespace(domain=base.netloc)
        return super().get_urls(page=page, site=fixed_site, protocol=base.scheme or "https")

    def items(self):
        return [
            "core:home",
            "business:discover",
            "business:validate",
            "business:roadmap_form",
            "core:about",
            "core:contact",
            "core:privacy",
            "core:terms",
            "core:ai_disclaimer",
        ]

    def location(self, item):
        return reverse(item)
