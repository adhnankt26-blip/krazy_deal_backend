from django.urls import path

from apps.payments.views import (
    AdminCashfreeSettingsView,
    AdminCashfreeTestConnectionView,
    AdminPaymentListView,
    AdminPaymentVerifyView,
    AdminRefundRequestActionView,
    AdminRefundRequestListView,
    AdminRefundVerifyView,
    AdminRefundView,
)

urlpatterns = [
    path("payments/", AdminPaymentListView.as_view(), name="admin-payment-list"),
    path("payments/<uuid:pk>/verify/", AdminPaymentVerifyView.as_view(), name="admin-payment-verify"),
    path("payments/<uuid:pk>/refund/", AdminRefundView.as_view(), name="admin-payment-refund"),
    path("payments/refunds/<uuid:pk>/verify/", AdminRefundVerifyView.as_view(), name="admin-refund-verify"),
    path("payments/refund-requests/", AdminRefundRequestListView.as_view(), name="admin-refund-request-list"),
    path(
        "payments/refund-requests/<uuid:pk>/action/",
        AdminRefundRequestActionView.as_view(),
        name="admin-refund-request-action",
    ),
    path(
        "settings/payment-gateway/cashfree/",
        AdminCashfreeSettingsView.as_view(),
        name="admin-cashfree-settings",
    ),
    path(
        "settings/payment-gateway/cashfree/test/",
        AdminCashfreeTestConnectionView.as_view(),
        name="admin-cashfree-test",
    ),
]
