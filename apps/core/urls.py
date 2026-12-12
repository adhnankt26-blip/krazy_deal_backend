from django.urls import path

from .views import (
    HealthCheckView,
    PublicHeroBannerImageView,
    PublicHeroBannerVideoView,
    PublicHeroBannersView,
    PublicLandingPageView,
    PublicPolicyAttachmentView,
    PublicPolicyDetailView,
    PublicPolicyListView,
    PublicWebsiteSettingsView,
)

urlpatterns = [
    path("health/", HealthCheckView.as_view(), name="health-check"),
    path("settings/public/", PublicWebsiteSettingsView.as_view(), name="public-settings"),
    path("settings/banners/", PublicHeroBannersView.as_view(), name="public-banners"),
    path("settings/banners/<uuid:pk>/image/", PublicHeroBannerImageView.as_view(), name="public-banner-image"),
    path("settings/banners/<uuid:pk>/video/", PublicHeroBannerVideoView.as_view(), name="public-banner-video"),
    path("settings/landing/", PublicLandingPageView.as_view(), name="public-landing"),
    path("policies/", PublicPolicyListView.as_view(), name="public-policy-list"),
    path("policies/attachments/<uuid:pk>/", PublicPolicyAttachmentView.as_view(), name="public-policy-attachment"),
    path("policies/<slug:slug>/", PublicPolicyDetailView.as_view(), name="public-policy-detail"),
]
