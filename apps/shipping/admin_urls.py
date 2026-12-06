from django.urls import path

from apps.shipping.views import AdminCreateShipmentView, AdminUpdateShipmentView

urlpatterns = [
    path("orders/<uuid:order_id>/shipment/", AdminCreateShipmentView.as_view(), name="admin-create-shipment"),
    path("shipments/<uuid:pk>/", AdminUpdateShipmentView.as_view(), name="admin-update-shipment"),
]
