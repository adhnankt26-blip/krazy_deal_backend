from django.urls import include, path
from rest_framework.routers import DefaultRouter

from apps.products.views import (
    AdminProductImageViewSet,
    AdminProductVariantViewSet,
    AdminProductVideoViewSet,
    AdminProductViewSet,
)

router = DefaultRouter()
router.register("products", AdminProductViewSet, basename="admin-products")
router.register("variants", AdminProductVariantViewSet, basename="admin-variants")
router.register("product-images", AdminProductImageViewSet, basename="admin-product-images")
router.register("product-videos", AdminProductVideoViewSet, basename="admin-product-videos")

urlpatterns = [path("", include(router.urls))]
