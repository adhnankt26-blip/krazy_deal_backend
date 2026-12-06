from django.urls import path

from apps.payments.views import CashfreeVerifyView, CashfreeWebhookView

urlpatterns = [
    path("cashfree/verify/", CashfreeVerifyView.as_view(), name="cashfree-verify"),
    path("cashfree/webhook/", CashfreeWebhookView.as_view(), name="cashfree-webhook"),
]
