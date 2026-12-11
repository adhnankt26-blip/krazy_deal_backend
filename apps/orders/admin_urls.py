from django.urls import path

from apps.orders.invoice_views import AdminOrderInvoiceView
from apps.orders.views import (
    AdminOrderExportCSVView,
    AdminOrderListView,
    AdminOrderStatusUpdateView,
)

urlpatterns = [
    path("orders/", AdminOrderListView.as_view(), name="admin-order-list"),
    path("orders/export/", AdminOrderExportCSVView.as_view(), name="admin-order-export"),
    path("orders/<uuid:pk>/status/", AdminOrderStatusUpdateView.as_view(), name="admin-order-status"),
    path("orders/<uuid:pk>/invoice/", AdminOrderInvoiceView.as_view(), name="admin-order-invoice"),
]
