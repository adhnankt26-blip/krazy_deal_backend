"""Non-blocking email helper so HTTP requests never hang on slow/unreachable SMTP."""

from __future__ import annotations

import logging
import threading

from django.conf import settings
from django.core.mail import send_mail

logger = logging.getLogger(__name__)

_SYNC_BACKENDS = {
    "django.core.mail.backends.locmem.EmailBackend",
    "django.core.mail.backends.console.EmailBackend",
    "django.core.mail.backends.dummy.EmailBackend",
    "django.core.mail.backends.filebased.EmailBackend",
}


def send_email_async(
    *,
    subject: str,
    message: str,
    recipient_list: list[str],
    from_email: str | None = None,
    html_message: str | None = None,
) -> None:
    """Send an email without blocking the HTTP request in production SMTP mode.

    Runs synchronously for local/test backends (locmem, console, dummy, filebased)
    so test suites (e.g. pytest mailoutbox) and dev console output remain deterministic.
    """
    resolved_from = from_email or getattr(
        settings, "DEFAULT_FROM_EMAIL", "noreply@krazydeal.in"
    )
    backend = getattr(settings, "EMAIL_BACKEND", "")

    def _deliver() -> None:
        try:
            send_mail(
                subject=subject,
                message=message,
                from_email=resolved_from,
                recipient_list=recipient_list,
                html_message=html_message,
                fail_silently=False,
            )
        except Exception:
            logger.exception("Failed to send email to %s", recipient_list)

    if backend in _SYNC_BACKENDS:
        _deliver()
        return

    if (
        backend == "django.core.mail.backends.smtp.EmailBackend"
        and not getattr(settings, "EMAIL_HOST_USER", "")
        and getattr(settings, "EMAIL_HOST", "") == "smtp.gmail.com"
    ):
        logger.warning(
            "Skipping SMTP email to %s because EMAIL_HOST_USER is not configured.",
            recipient_list,
        )
        return

    thread = threading.Thread(target=_deliver, daemon=True)
    thread.start()
