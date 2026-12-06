from django.urls import path

from apps.orders.views import CheckoutCreateOrderView

urlpatterns = [
    path("create-order/", CheckoutCreateOrderView.as_view(), name="checkout-create-order"),
]
