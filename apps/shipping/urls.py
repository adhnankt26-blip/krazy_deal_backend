from django.urls import path

from apps.shipping.views import ShiprocketWebhookView

urlpatterns = [
    path("shiprocket/webhook/", ShiprocketWebhookView.as_view(), name="shiprocket-webhook"),
]
