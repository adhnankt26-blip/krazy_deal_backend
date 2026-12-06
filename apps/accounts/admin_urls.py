from django.urls import include, path
from rest_framework.routers import DefaultRouter

from apps.accounts.views import AuditLogListView, RoleViewSet

router = DefaultRouter()
router.register("roles", RoleViewSet, basename="admin-roles")

urlpatterns = [
    path("", include(router.urls)),
    path("audit-logs/", AuditLogListView.as_view(), name="admin-audit-logs"),
]
