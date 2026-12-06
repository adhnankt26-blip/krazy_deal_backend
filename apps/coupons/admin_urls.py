from django.urls import include, path
from rest_framework.routers import DefaultRouter

from apps.coupons.views import AdminCouponViewSet

router = DefaultRouter()
router.register("coupons", AdminCouponViewSet, basename="admin-coupons")

urlpatterns = [path("", include(router.urls))]
