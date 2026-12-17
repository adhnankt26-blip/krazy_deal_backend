from django.urls import path

from apps.payments.views import (
    CashfreeGatewayStatusView,
    CashfreeRetryView,
    CashfreeVerifyView,
    CashfreeWebhookView,
)

urlpatterns = [
    path("cashfree/status/", CashfreeGatewayStatusView.as_view(), name="cashfree-status"),
    path("cashfree/verify/", CashfreeVerifyView.as_view(), name="cashfree-verify"),
    path("cashfree/retry/", CashfreeRetryView.as_view(), name="cashfree-retry"),
    path("cashfree/webhook/", CashfreeWebhookView.as_view(), name="cashfree-webhook"),
]
