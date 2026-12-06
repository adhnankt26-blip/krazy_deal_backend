from django.urls import path

from apps.cart.views import (
    CartAddItemView,
    CartApplyCouponView,
    CartDetailView,
    CartItemDetailView,
    CartRemoveCouponView,
)

urlpatterns = [
    path("", CartDetailView.as_view(), name="cart-detail"),
    path("items/", CartAddItemView.as_view(), name="cart-add-item"),
    path("items/<uuid:item_id>/", CartItemDetailView.as_view(), name="cart-item-detail"),
    path("apply-coupon/", CartApplyCouponView.as_view(), name="cart-apply-coupon"),
    path("remove-coupon/", CartRemoveCouponView.as_view(), name="cart-remove-coupon"),
]
