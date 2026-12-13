"""Non-blocking email helper supporting HTTP email APIs (Brevo/Resend) and SMTP."""

from __future__ import annotations

import json
import logging
import os
import threading
import urllib.request

from django.conf import settings
from django.core.mail import send_mail

logger = logging.getLogger(__name__)

_SYNC_BACKENDS = {
    "django.core.mail.backends.locmem.EmailBackend",
    "django.core.mail.backends.console.EmailBackend",
    "django.core.mail.backends.dummy.EmailBackend",
    "django.core.mail.backends.filebased.EmailBackend",
}


def _send_via_brevo(
    *,
    api_key: str,
    subject: str,
    message: str,
    from_email: str,
    recipient_list: list[str],
    html_message: str | None = None,
) -> None:
    payload = {
        "sender": {"name": "KrazyDeal", "email": from_email},
        "to": [{"email": addr} for addr in recipient_list],
        "subject": subject,
        "textContent": message,
    }
    if html_message:
        payload["htmlContent"] = html_message

    req = urllib.request.Request(
        "https://api.brevo.com/v3/smtp/email",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "accept": "application/json",
            "content-type": "application/json",
            "api-key": api_key,
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        if resp.status >= 400:
            raise RuntimeError(f"Brevo API error: {resp.status}")


def _send_via_resend(
    *,
    api_key: str,
    subject: str,
    message: str,
    from_email: str,
    recipient_list: list[str],
    html_message: str | None = None,
) -> None:
    payload: dict[str, object] = {
        "from": from_email,
        "to": recipient_list,
        "subject": subject,
        "text": message,
    }
    if html_message:
        payload["html"] = html_message

    req = urllib.request.Request(
        "https://api.resend.com/emails",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        if resp.status >= 400:
            raise RuntimeError(f"Resend API error: {resp.status}")


def send_email_async(
    *,
    subject: str,
    message: str,
    recipient_list: list[str],
    from_email: str | None = None,
    html_message: str | None = None,
) -> None:
    """Send an email without blocking the HTTP request in production.

    Runs synchronously for local/test backends (locmem, console, dummy, filebased)
    so test suites (e.g. pytest mailoutbox) and dev console output remain deterministic.
    Uses Brevo or Resend HTTPS API when BREVO_API_KEY / RESEND_API_KEY is configured
    (avoids Render free-tier outbound SMTP port blocks).
    """
    resolved_from = (
        from_email
        or os.environ.get("DEFAULT_FROM_EMAIL")
        or getattr(settings, "DEFAULT_FROM_EMAIL", "noreply@krazydeal.in")
    )
    backend = getattr(settings, "EMAIL_BACKEND", "")
    brevo_key = os.environ.get("BREVO_API_KEY", "").strip()
    resend_key = os.environ.get("RESEND_API_KEY", "").strip()

    def _deliver() -> None:
        try:
            if backend not in _SYNC_BACKENDS:
                if brevo_key:
                    _send_via_brevo(
                        api_key=brevo_key,
                        subject=subject,
                        message=message,
                        from_email=resolved_from,
                        recipient_list=recipient_list,
                        html_message=html_message,
                    )
                    return
                if resend_key:
                    _send_via_resend(
                        api_key=resend_key,
                        subject=subject,
                        message=message,
                        from_email=resolved_from,
                        recipient_list=recipient_list,
                        html_message=html_message,
                    )
                    return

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
        not brevo_key
        and not resend_key
        and backend == "django.core.mail.backends.smtp.EmailBackend"
        and not getattr(settings, "EMAIL_HOST_USER", "")
        and getattr(settings, "EMAIL_HOST", "") == "smtp.gmail.com"
    ):
        logger.warning(
            "Skipping SMTP email to %s because EMAIL_HOST_USER / BREVO_API_KEY is not configured.",
            recipient_list,
        )
        return

    thread = threading.Thread(target=_deliver, daemon=True)
    thread.start()
