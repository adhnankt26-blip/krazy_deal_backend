from django.urls import path

from apps.orders.invoice_views import CustomerOrderInvoiceView
from apps.orders.views import (
    CustomerOrderCancelView,
    CustomerOrderDetailView,
    CustomerOrderListView,
    CustomerOrderReturnView,
    CustomerOrderStreamView,
)
from apps.shipping.views import CustomerOrderTrackingView

urlpatterns = [
    path("", CustomerOrderListView.as_view(), name="order-list"),
    path("stream/", CustomerOrderStreamView.as_view(), name="order-stream"),
    path("<str:order_number>/", CustomerOrderDetailView.as_view(), name="order-detail"),
    path("<str:order_number>/cancel/", CustomerOrderCancelView.as_view(), name="order-cancel"),
    path("<str:order_number>/return/", CustomerOrderReturnView.as_view(), name="order-return"),
    path("<str:order_number>/tracking/", CustomerOrderTrackingView.as_view(), name="order-tracking"),
    path("<str:order_number>/invoice/", CustomerOrderInvoiceView.as_view(), name="order-invoice"),
]
