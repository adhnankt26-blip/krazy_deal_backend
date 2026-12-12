from django.urls import include, path
from rest_framework.routers import DefaultRouter

from apps.core.admin_views import (
    AdminHeroBannerViewSet,
    AdminLandingConfigView,
    AdminLandingSectionViewSet,
    AdminWebsiteSettingsView,
)

router = DefaultRouter()
router.register("banners", AdminHeroBannerViewSet, basename="admin-banners")
router.register("landing/sections", AdminLandingSectionViewSet, basename="admin-landing-sections")

urlpatterns = [
    path("settings/", AdminWebsiteSettingsView.as_view(), name="admin-settings"),
    path("landing/config/", AdminLandingConfigView.as_view(), name="admin-landing-config"),
    path("", include(router.urls)),
]
