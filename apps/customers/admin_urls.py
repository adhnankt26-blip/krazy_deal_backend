from django.urls import path

from apps.customers.admin_views import AdminCustomerListView, AdminCustomerStatusView

urlpatterns = [
    path("customers/", AdminCustomerListView.as_view(), name="admin-customer-list"),
    path("customers/<uuid:pk>/status/", AdminCustomerStatusView.as_view(), name="admin-customer-status"),
]
