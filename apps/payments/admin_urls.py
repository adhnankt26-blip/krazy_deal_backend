from django.urls import path

from apps.payments.views import AdminPaymentListView, AdminRefundView

urlpatterns = [
    path("payments/", AdminPaymentListView.as_view(), name="admin-payment-list"),
    path("payments/<uuid:pk>/refund/", AdminRefundView.as_view(), name="admin-payment-refund"),
]
