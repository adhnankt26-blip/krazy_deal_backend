from apps.accounts.models import AuditLog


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
