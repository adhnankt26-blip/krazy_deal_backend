from django.urls import path

from apps.inventory.views import (
    AdminInventoryListView,
    AdminStockAdjustView,
    AdminStockMovementListView,
)

urlpatterns = [
    path("inventory/", AdminInventoryListView.as_view(), name="admin-inventory-list"),
    path("inventory/adjust/", AdminStockAdjustView.as_view(), name="admin-inventory-adjust"),
    path("inventory/movements/", AdminStockMovementListView.as_view(), name="admin-inventory-movements"),
]
