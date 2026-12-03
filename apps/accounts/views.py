from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import (
    LoginView,
    LogoutView,
    PasswordChangeView,
    PasswordResetCompleteView,
    PasswordResetConfirmView,
    PasswordResetDoneView,
    PasswordResetView,
)
from django.shortcuts import redirect, render
from django.urls import reverse_lazy
from django.views.decorators.http import require_http_methods

from apps.core.seo import seo_context

from .forms import EmailLoginForm, ProfileForm, RegistrationForm, StyledSetPasswordForm


class SiteLoginView(LoginView):
    template_name = "accounts/login.html"
    authentication_form = EmailLoginForm
    redirect_authenticated_user = True

    def get_context_data(self, **kwargs):
        return {**super().get_context_data(**kwargs), **seo_context("Log in", "Log in to your Dovix Idea Bank account.")}


class SiteLogoutView(LogoutView):
    # Logout changes state, so it is POST-only (CSRF-protected).
    http_method_names = ["post", "options"]


def register(request):
    if request.user.is_authenticated:
        return redirect("accounts:dashboard")
    if request.method == "POST":
        form = RegistrationForm(request.POST)
        if form.is_valid():
            user = form.save()
            login(request, user, backend="django.contrib.auth.backends.ModelBackend")
            messages.success(request, "Your account has been created.")
            return redirect("accounts:dashboard")
    else:
        form = RegistrationForm()
    context = {"form": form, **seo_context("Create account", "Create a free Dovix Idea Bank account.")}
    return render(request, "accounts/register.html", context)


@login_required
def dashboard(request):
    from apps.business.dashboard import build_dashboard

    context = {**build_dashboard(request.user), **seo_context("Dashboard", noindex=True)}
    return render(request, "accounts/dashboard.html", context)


@login_required
@require_http_methods(["GET", "POST"])
def profile(request):
    profile_obj = request.user.profile
    if request.method == "POST":
        form = ProfileForm(request.POST, instance=profile_obj)
        if form.is_valid():
            form.save()
            messages.success(request, "Your profile has been updated.")
            return redirect("accounts:profile")
    else:
        form = ProfileForm(instance=profile_obj)
    context = {"form": form, **seo_context("Profile", noindex=True)}
    return render(request, "accounts/profile.html", context)


class SitePasswordChangeView(PasswordChangeView):
    template_name = "accounts/password_change.html"
    success_url = reverse_lazy("accounts:password_change_done")

    def get_context_data(self, **kwargs):
        return {**super().get_context_data(**kwargs), **seo_context("Change password", noindex=True)}


def password_change_done(request):
    return render(request, "accounts/password_change_done.html", seo_context("Password changed", noindex=True))


class SitePasswordResetView(PasswordResetView):
    template_name = "accounts/password_reset_form.html"
    email_template_name = "accounts/emails/password_reset_email.txt"
    subject_template_name = "accounts/emails/password_reset_subject.txt"
    success_url = reverse_lazy("accounts:password_reset_done")

    def get_context_data(self, **kwargs):
        return {**super().get_context_data(**kwargs), **seo_context("Reset password", "Reset your account password.")}


class SitePasswordResetDoneView(PasswordResetDoneView):
    template_name = "accounts/password_reset_done.html"

    def get_context_data(self, **kwargs):
        return {**super().get_context_data(**kwargs), **seo_context("Check your email", noindex=True)}


class SitePasswordResetConfirmView(PasswordResetConfirmView):
    template_name = "accounts/password_reset_confirm.html"
    form_class = StyledSetPasswordForm
    success_url = reverse_lazy("accounts:password_reset_complete")

    def get_context_data(self, **kwargs):
        return {**super().get_context_data(**kwargs), **seo_context("Set new password", noindex=True)}


class SitePasswordResetCompleteView(PasswordResetCompleteView):
    template_name = "accounts/password_reset_complete.html"

    def get_context_data(self, **kwargs):
        return {**super().get_context_data(**kwargs), **seo_context("Password reset complete", noindex=True)}
