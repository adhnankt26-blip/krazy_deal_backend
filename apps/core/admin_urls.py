from django.urls import path

from apps.core.admin_views import AdminWebsiteSettingsView

urlpatterns = [
    path("settings/", AdminWebsiteSettingsView.as_view(), name="admin-settings"),
]
