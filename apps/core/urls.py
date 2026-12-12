from django.urls import path

from .views import (
    HealthCheckView,
    PublicHeroBannerImageView,
    PublicHeroBannersView,
    PublicLandingPageView,
    PublicWebsiteSettingsView,
)

urlpatterns = [
    path("health/", HealthCheckView.as_view(), name="health-check"),
    path("settings/public/", PublicWebsiteSettingsView.as_view(), name="public-settings"),
    path("settings/banners/", PublicHeroBannersView.as_view(), name="public-banners"),
    path("settings/banners/<uuid:pk>/image/", PublicHeroBannerImageView.as_view(), name="public-banner-image"),
    path("settings/landing/", PublicLandingPageView.as_view(), name="public-landing"),
]
