"""Root URL configuration for KrazyDeal."""
from django.conf import settings
from django.contrib import admin
from django.http import JsonResponse
from django.urls import include, path, re_path
from django.views.static import serve
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

from apps.core.media_views import serve_media_with_range
from apps.payments.views import CashfreeWebhookView

urlpatterns = [
    path(
        "",
        lambda request: JsonResponse({"status": "ok", "service": "KrazyDeal API", "docs": "/api/docs/"}),
        name="api-root",
    ),
    path("django-admin/", admin.site.urls),
    path("api/payments/cashfree/webhook", CashfreeWebhookView.as_view(), name="cashfree-webhook-alias"),
    path("api/payments/cashfree/webhook/", CashfreeWebhookView.as_view(), name="cashfree-webhook-alias-slash"),
    path("api/v1/", include("apps.core.urls")),
    path("api/v1/auth/", include("apps.accounts.urls")),
    path("api/v1/customers/", include("apps.customers.urls")),
    path("api/v1/categories/", include("apps.categories.urls")),
    path("api/v1/products/", include("apps.products.urls")),
    path("api/v1/cart/", include("apps.cart.urls")),
    path("api/v1/coupons/", include("apps.coupons.urls")),
    path("api/v1/checkout/", include("apps.orders.checkout_urls")),
    path("api/v1/orders/", include("apps.orders.urls")),
    path("api/v1/payments/", include("apps.payments.urls")),
    path("api/v1/shipping/", include("apps.shipping.urls")),
    path("api/v1/admin/", include("apps.accounts.admin_urls")),
    path("api/v1/admin/", include("apps.categories.admin_urls")),
    path("api/v1/admin/", include("apps.products.admin_urls")),
    path("api/v1/admin/", include("apps.inventory.admin_urls")),
    path("api/v1/admin/", include("apps.coupons.admin_urls")),
    path("api/v1/admin/", include("apps.orders.admin_urls")),
    path("api/v1/admin/", include("apps.payments.admin_urls")),
    path("api/v1/admin/", include("apps.shipping.admin_urls")),
    path("api/v1/admin/", include("apps.reports.admin_urls")),
    path("api/v1/admin/", include("apps.core.admin_urls")),
    path("api/v1/admin/", include("apps.customers.admin_urls")),
    path("api/schema/", SpectacularAPIView.as_view(), name="api-schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="api-schema"), name="api-docs"),
    re_path(r"^media/(?P<path>.*)$", serve_media_with_range),
]
