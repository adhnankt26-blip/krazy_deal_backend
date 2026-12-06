from django.urls import path

from .views import HealthCheckView, PublicWebsiteSettingsView

urlpatterns = [
    path("health/", HealthCheckView.as_view(), name="health-check"),
    path("settings/public/", PublicWebsiteSettingsView.as_view(), name="public-settings"),
]
