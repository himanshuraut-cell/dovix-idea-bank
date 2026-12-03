import logging

from django.conf import settings
from django.contrib import messages
from django.core.mail import send_mail
from django.http import Http404, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_GET, require_http_methods

from .forms import ContactForm
from .models import FAQ, StaticPage, WebsiteSection, WebsiteSettings
from .seo import seo_context

logger = logging.getLogger(__name__)


def _active_sections():
    return {s.section_key: s for s in WebsiteSection.objects.filter(is_active=True)}


def home(request):
    context = {
        "sections": _active_sections(),
        "faqs": FAQ.objects.filter(is_active=True),
        **seo_context(description=WebsiteSettings.load().seo_description),
    }
    return render(request, "core/home.html", context)


def static_page(request, slug):
    page = StaticPage.objects.filter(slug=slug, is_active=True).first()
    if page is None:
        raise Http404("Page not found.")
    context = {
        "page": page,
        **seo_context(page.title, page.meta_description or None),
    }
    return render(request, "core/static_page.html", context)


@require_http_methods(["GET", "POST"])
def contact(request):
    site = WebsiteSettings.load()
    if request.method == "POST":
        form = ContactForm(request.POST)
        if form.is_valid():
            data = form.cleaned_data
            recipient = site.contact_email or settings.DEFAULT_FROM_EMAIL
            try:
                send_mail(
                    subject=f"[Contact] {data['subject']}",
                    message=f"From: {data['name']} <{data['email']}>\n\n{data['message']}",
                    from_email=settings.DEFAULT_FROM_EMAIL,
                    recipient_list=[recipient],
                    fail_silently=False,
                )
            except Exception:  # noqa: BLE001 - email failures must not expose details to users
                logger.exception("Contact form email could not be sent.")
                messages.error(request, "Your message could not be sent right now. Please try again later.")
            else:
                messages.success(request, "Thank you. Your message has been sent.")
                return redirect("core:contact")
    else:
        form = ContactForm()
    context = {"form": form, "website": site, **seo_context("Contact", "Contact the Dovix Idea Bank team.")}
    return render(request, "core/contact.html", context)


def feature_coming_soon(title, description):
    """Temporary landing for features built in later development steps."""

    def view(request):
        return render(request, "core/feature_placeholder.html", {
            "feature_title": title,
            "feature_description": description,
            **seo_context(title, description),
        })

    return view


@require_GET
def robots_txt(request):
    lines = [
        "User-agent: *",
        "Allow: /",
        "Disallow: /admin/",
        "Disallow: /dashboard/",
        "Disallow: /profile/",
        "Disallow: /account/",
        "Disallow: /login/",
        "Disallow: /register/",
        "Disallow: /password-reset/",
        "Disallow: /reset/",
        "Disallow: /my-businesses/",
        "Disallow: /results/",
        "",
        f"Sitemap: {settings.SITE_BASE_URL}{reverse('sitemap')}",
    ]
    return HttpResponse("\n".join(lines) + "\n", content_type="text/plain")
