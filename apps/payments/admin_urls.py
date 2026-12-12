from django.urls import path

from apps.payments.views import (
    AdminPaymentListView,
    AdminPaymentVerifyView,
    AdminRefundVerifyView,
    AdminRefundView,
)

urlpatterns = [
    path("payments/", AdminPaymentListView.as_view(), name="admin-payment-list"),
    path("payments/<uuid:pk>/verify/", AdminPaymentVerifyView.as_view(), name="admin-payment-verify"),
    path("payments/<uuid:pk>/refund/", AdminRefundView.as_view(), name="admin-payment-refund"),
    path("payments/refunds/<uuid:pk>/verify/", AdminRefundVerifyView.as_view(), name="admin-refund-verify"),
]
