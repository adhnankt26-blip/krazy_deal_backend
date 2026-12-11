import os

from apps.accounts.models import AuditLog, User


def get_client_ip(request) -> str | None:
    if request is None:
        return None
    xff = request.META.get("HTTP_X_FORWARDED_FOR")
    if xff:
        return xff.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR")


def log_audit_event(
    *,
    actor,
    action: str,
    target_model: str,
    target_id: str = "",
    changes: dict | None = None,
    request=None,
) -> AuditLog:
    """Create an append-only audit log entry."""
    user_agent = request.META.get("HTTP_USER_AGENT", "")[:512] if request else ""
    return AuditLog.objects.create(
        actor=actor if (actor and getattr(actor, "is_authenticated", False)) else None,
        action=action,
        target_model=target_model,
        target_id=str(target_id),
        changes=changes or {},
        ip_address=get_client_ip(request),
        user_agent=user_agent,
    )


def ensure_admin_from_env() -> str | None:
    """Create or update an initial superuser from ADMIN_EMAIL / ADMIN_PASSWORD env vars."""
    email = (os.environ.get("ADMIN_EMAIL") or os.environ.get("DJANGO_SUPERUSER_EMAIL") or "").strip()
    password = os.environ.get("ADMIN_PASSWORD") or os.environ.get("DJANGO_SUPERUSER_PASSWORD") or ""
    full_name = os.environ.get("ADMIN_NAME", "KrazyDeal Admin").strip() or "KrazyDeal Admin"

    if not email or not password:
        return None

    user = User.objects.filter(email__iexact=email).first()
    if user:
        user.is_staff = True
        user.is_superuser = True
        user.is_active = True
        user.user_type = User.UserType.ADMIN
        user.failed_login_attempts = 0
        user.locked_until = None
        user.set_password(password)
        user.save()
        return f"Updated superuser: {email}"

    User.objects.create_superuser(email=email, password=password, full_name=full_name)
    return f"Created superuser: {email}"
