from django.urls import include, path
from rest_framework.routers import DefaultRouter

from apps.customers.views import (
    AddressViewSet,
    CustomerAvatarPublicView,
    CustomerAvatarUploadView,
    CustomerProfileView,
    WishlistDeleteView,
    WishlistListCreateView,
)
from apps.notifications.views import (
    CustomerNotificationListView,
    CustomerNotificationReadView,
)

router = DefaultRouter()
router.register("addresses", AddressViewSet, basename="customer-addresses")

urlpatterns = [
    path("me/", CustomerProfileView.as_view(), name="customer-profile"),
    path("me/avatar/", CustomerAvatarUploadView.as_view(), name="customer-avatar-upload"),
    path("avatar/<uuid:profile_id>/", CustomerAvatarPublicView.as_view(), name="customer-avatar-public"),
    path("wishlist/", WishlistListCreateView.as_view(), name="customer-wishlist"),
    path("wishlist/<uuid:product_id>/", WishlistDeleteView.as_view(), name="customer-wishlist-delete"),
    path("notifications/", CustomerNotificationListView.as_view(), name="customer-notifications"),
    path("notifications/<uuid:pk>/read/", CustomerNotificationReadView.as_view(), name="customer-notification-read"),
    path("", include(router.urls)),
]
