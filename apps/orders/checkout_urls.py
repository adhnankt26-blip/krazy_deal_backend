from django.urls import path

from apps.orders.views import (
    BuyNowCreateOrderView,
    BuyNowPreviewView,
    CheckoutCreateOrderView,
)

urlpatterns = [
    path("create-order/", CheckoutCreateOrderView.as_view(), name="checkout-create-order"),
    path("buy-now/preview/", BuyNowPreviewView.as_view(), name="checkout-buy-now-preview"),
    path("buy-now/create-order/", BuyNowCreateOrderView.as_view(), name="checkout-buy-now-create-order"),
]
