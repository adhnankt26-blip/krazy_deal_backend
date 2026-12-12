from django.urls import include, path
from rest_framework.routers import DefaultRouter

from apps.core.admin_views import (
    AdminHeroBannerViewSet,
    AdminLandingConfigView,
    AdminLandingSectionViewSet,
    AdminPolicyAttachmentUploadView,
    AdminPolicyPageViewSet,
    AdminWebsiteSettingsView,
)

router = DefaultRouter()
router.register("banners", AdminHeroBannerViewSet, basename="admin-banners")
router.register("landing/sections", AdminLandingSectionViewSet, basename="admin-landing-sections")
router.register("policies", AdminPolicyPageViewSet, basename="admin-policies")

urlpatterns = [
    path("settings/", AdminWebsiteSettingsView.as_view(), name="admin-settings"),
    path("landing/config/", AdminLandingConfigView.as_view(), name="admin-landing-config"),
    path("policies/upload/", AdminPolicyAttachmentUploadView.as_view(), name="admin-policy-upload"),
    path("", include(router.urls)),
]
