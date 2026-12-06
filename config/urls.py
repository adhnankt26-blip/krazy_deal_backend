"""Root URL configuration for KrazyDeal."""
from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

urlpatterns = [
    path("django-admin/", admin.site.urls),
    path("api/v1/", include("apps.core.urls")),
    path("api/v1/auth/", include("apps.accounts.urls")),
    path("api/v1/customers/", include("apps.customers.urls")),
    path("api/v1/categories/", include("apps.categories.urls")),
    path("api/v1/products/", include("apps.products.urls")),
    path("api/v1/cart/", include("apps.cart.urls")),
    path("api/v1/checkout/", include("apps.orders.checkout_urls")),
    path("api/v1/orders/", include("apps.orders.urls")),
    path("api/v1/payments/", include("apps.payments.urls")),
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
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
