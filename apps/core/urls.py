from django.urls import path

from . import notification_views, views

app_name = "core"

urlpatterns = [
    path("", views.home, name="home"),
    path("about/", views.static_page, {"slug": "about"}, name="about"),
    path("privacy-policy/", views.static_page, {"slug": "privacy-policy"}, name="privacy"),
    path("terms/", views.static_page, {"slug": "terms-and-conditions"}, name="terms"),
    path("ai-disclaimer/", views.static_page, {"slug": "ai-disclaimer"}, name="ai_disclaimer"),
    path("contact/", views.contact, name="contact"),
    path("pages/<slug:slug>/", views.static_page, name="static_page"),
    path("notifications/", notification_views.notifications_page, name="notifications"),
    path("notifications/read-all/", notification_views.notifications_read_all, name="notifications_read_all"),
    path("notifications/<int:pk>/read/", notification_views.notification_read, name="notification_read"),
]
