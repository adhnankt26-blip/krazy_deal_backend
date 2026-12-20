from django.urls import path

from apps.coupons.views import PublicCouponListView

urlpatterns = [
    path("", PublicCouponListView.as_view(), name="public-coupon-list"),
]
