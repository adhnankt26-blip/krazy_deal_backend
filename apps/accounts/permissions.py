from rest_framework.permissions import BasePermission

from apps.accounts.models import User


class IsCustomer(BasePermission):
    """Allows access only to authenticated customer accounts."""

    def has_permission(self, request, view):
        return bool(
            request.user
            and request.user.is_authenticated
            and request.user.user_type == User.UserType.CUSTOMER
        )


class IsAdminStaff(BasePermission):
    """Allows access only to authenticated active admin staff."""

    def has_permission(self, request, view):
        return bool(
            request.user
            and request.user.is_authenticated
            and request.user.is_active
            and request.user.is_staff
            and request.user.user_type == User.UserType.ADMIN
        )


def require_admin_permission(permission_code: str):
    """Factory returning a DRF permission class that enforces a specific RBAC code."""

    class _AdminPermission(IsAdminStaff):
        def has_permission(self, request, view):
            if not super().has_permission(request, view):
                return False
            if request.user.is_superuser:
                return True
            admin_profile = getattr(request.user, "admin_profile", None)
            if not admin_profile:
                return False
            if admin_profile.is_super_admin:
                return True
            if not admin_profile.role:
                return False
            return permission_code in (admin_profile.role.permissions or [])

    _AdminPermission.__name__ = f"Require_{permission_code.replace('.', '_')}"
    return _AdminPermission
