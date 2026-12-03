from django.urls import path

from . import views

app_name = "accounts"

urlpatterns = [
    path("login/", views.SiteLoginView.as_view(), name="login"),
    path("logout/", views.SiteLogoutView.as_view(), name="logout"),
    path("register/", views.register, name="register"),
    path("dashboard/", views.dashboard, name="dashboard"),
    path("profile/", views.profile, name="profile"),
    path("account/password/", views.SitePasswordChangeView.as_view(), name="password_change"),
    path("account/password/done/", views.password_change_done, name="password_change_done"),
    path("password-reset/", views.SitePasswordResetView.as_view(), name="password_reset"),
    path("password-reset/done/", views.SitePasswordResetDoneView.as_view(), name="password_reset_done"),
    path("reset/<uidb64>/<token>/", views.SitePasswordResetConfirmView.as_view(), name="password_reset_confirm"),
    path("reset/done/", views.SitePasswordResetCompleteView.as_view(), name="password_reset_complete"),
]
