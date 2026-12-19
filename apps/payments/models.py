import base64
import hashlib
import hmac
import os
from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q

from apps.core.models import TimeStampedUUIDModel


def _derive_encryption_keys() -> tuple[bytes, bytes]:
    secret = str(getattr(settings, "SECRET_KEY", "fallback-dev-key")).encode("utf-8")
    enc_key = hashlib.sha256(b"krazydeal-pg-enc:" + secret).digest()
    mac_key = hashlib.sha256(b"krazydeal-pg-mac:" + secret).digest()
    return enc_key, mac_key


def encrypt_secret(plaintext: str) -> str:
    """Encrypt a gateway secret using authenticated keystream (stdlib-only)."""
    if not plaintext:
        return ""
    enc_key, mac_key = _derive_encryption_keys()
    nonce = os.urandom(16)
    data = plaintext.encode("utf-8")
    keystream = bytearray()
    counter = 0
    while len(keystream) < len(data):
        block = hmac.new(
            enc_key, nonce + counter.to_bytes(4, "big"), hashlib.sha256
        ).digest()
        keystream.extend(block)
        counter += 1
    ciphertext = bytes(a ^ b for a, b in zip(data, keystream[: len(data)]))
    tag = hmac.new(mac_key, nonce + ciphertext, hashlib.sha256).digest()
    token = base64.urlsafe_b64encode(nonce + tag + ciphertext).decode("ascii")
    return f"enc_v1:{token}"


def decrypt_secret(token: str) -> str:
    """Decrypt a secret previously encrypted with encrypt_secret."""
    if not token:
        return ""
    if not token.startswith("enc_v1:"):
        return token
    raw = base64.urlsafe_b64decode(token[7:].encode("ascii"))
    if len(raw) < 48:
        raise ValueError("Invalid encrypted secret payload.")
    nonce, tag, ciphertext = raw[:16], raw[16:48], raw[48:]
    enc_key, mac_key = _derive_encryption_keys()
    expected_tag = hmac.new(mac_key, nonce + ciphertext, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, expected_tag):
        raise ValueError("Encrypted secret integrity check failed.")
    keystream = bytearray()
    counter = 0
    while len(keystream) < len(ciphertext):
        block = hmac.new(
            enc_key, nonce + counter.to_bytes(4, "big"), hashlib.sha256
        ).digest()
        keystream.extend(block)
        counter += 1
    plaintext = bytes(a ^ b for a, b in zip(ciphertext, keystream[: len(ciphertext)]))
    return plaintext.decode("utf-8")


def mask_secret(value: str) -> str:
    """Return a masked representation that never reveals the full secret."""
    if not value:
        return ""
    if len(value) <= 4:
        return "••••"
    return f"{'•' * 12}{value[-4:]}"


class Payment(TimeStampedUUIDModel):
    """Cashfree payment transaction record with idempotency and webhook audit."""

    class Status(models.TextChoices):
        CREATED = "created", "Created"
        INITIATED = "initiated", "Initiated"
        PENDING = "pending", "Pending"
        SUCCESS = "success", "Success"
        FAILED = "failed", "Failed"
        CANCELLED = "cancelled", "Cancelled"
        PARTIALLY_REFUNDED = "partially_refunded", "Partially Refunded"
        REFUNDED = "refunded", "Refunded"

    order = models.ForeignKey(
        "orders.Order", on_delete=models.PROTECT, related_name="payments"
    )
    customer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="payments",
        null=True,
        blank=True,
    )
    cashfree_order_id = models.CharField(max_length=120, unique=True, db_index=True)
    cashfree_payment_id = models.CharField(
        max_length=120, unique=True, null=True, blank=True, db_index=True
    )
    transaction_reference = models.CharField(max_length=120, blank=True, db_index=True)
    payment_session_id = models.CharField(max_length=255, blank=True)
    idempotency_key = models.CharField(max_length=120, unique=True, db_index=True)
    amount = models.DecimalField(
        max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))]
    )
    currency = models.CharField(max_length=10, default="INR")
    status = models.CharField(
        max_length=24, choices=Status.choices, default=Status.CREATED, db_index=True
    )
    refund_status = models.CharField(max_length=30, blank=True, default="", db_index=True)
    payment_method = models.CharField(max_length=60, blank=True)
    raw_webhook_payload = models.JSONField(default=dict, blank=True)
    verified_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["order"],
                condition=Q(status__in=["success", "partially_refunded", "refunded"]),
                name="uniq_success_payment_per_order",
            )
        ]

    def __str__(self):
        return f"{self.cashfree_order_id} ({self.status})"


class Refund(TimeStampedUUIDModel):
    """Refund transaction linked to a Payment and Order."""

    class Status(models.TextChoices):
        INITIATED = "initiated", "Initiated"
        PENDING = "pending", "Pending"
        SUCCESS = "success", "Success"
        FAILED = "failed", "Failed"

    payment = models.ForeignKey(Payment, on_delete=models.PROTECT, related_name="refunds")
    order = models.ForeignKey("orders.Order", on_delete=models.PROTECT, related_name="refunds")
    initiated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="initiated_refunds",
    )
    cashfree_refund_id = models.CharField(max_length=120, unique=True, db_index=True)
    amount = models.DecimalField(
        max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))]
    )
    reason = models.CharField(max_length=255)
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.INITIATED, db_index=True
    )
    raw_response = models.JSONField(default=dict, blank=True)
    processed_at = models.DateTimeField(null=True, blank=True)
    verified_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Refund {self.cashfree_refund_id} ({self.amount})"


class RefundRequest(TimeStampedUUIDModel):
    """Customer cancellation/return refund request requiring admin approval before Cashfree payout."""

    class RequestType(models.TextChoices):
        CANCELLATION = "cancellation", "Cancellation"
        RETURN_REQUEST = "return_request", "Return"

    class Status(models.TextChoices):
        PENDING_APPROVAL = "pending_approval", "Pending Approval"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        PROCESSING = "processing", "Processing"
        COMPLETED = "completed", "Completed"
        FAILED = "failed", "Failed"

    order = models.ForeignKey(
        "orders.Order", on_delete=models.PROTECT, related_name="refund_requests"
    )
    payment = models.ForeignKey(
        Payment, on_delete=models.PROTECT, related_name="refund_requests"
    )
    refund = models.OneToOneField(
        Refund,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="refund_request",
    )
    request_type = models.CharField(max_length=24, choices=RequestType.choices)
    requested_amount = models.DecimalField(
        max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))]
    )
    approved_amount = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True
    )
    reason = models.TextField()
    admin_notes = models.TextField(blank=True)
    status = models.CharField(
        max_length=24,
        choices=Status.choices,
        default=Status.PENDING_APPROVAL,
        db_index=True,
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reviewed_refund_requests",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["order", "request_type"],
                condition=Q(
                    status__in=["pending_approval", "approved", "processing", "completed"]
                ),
                name="uniq_active_refund_req_per_order_type",
            )
        ]

    def __str__(self):
        return f"{self.order.order_number} ({self.request_type}: {self.status})"


class WebhookEvent(TimeStampedUUIDModel):
    """Idempotent audit log of processed Cashfree webhook events to prevent replay."""

    class ProcessingStatus(models.TextChoices):
        PROCESSED = "processed", "Processed"
        IGNORED = "ignored", "Ignored"
        FAILED = "failed", "Failed"

    event_id = models.CharField(max_length=160, unique=True, db_index=True)
    event_type = models.CharField(max_length=80, db_index=True)
    cashfree_order_id = models.CharField(max_length=120, blank=True, db_index=True)
    status = models.CharField(
        max_length=20,
        choices=ProcessingStatus.choices,
        default=ProcessingStatus.PROCESSED,
    )
    payload = models.JSONField(default=dict, blank=True)
    error_message = models.CharField(max_length=255, blank=True)
    processed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.event_type} ({self.event_id})"


class PaymentGatewayConfig(TimeStampedUUIDModel):
    """Admin-managed payment gateway configuration with encrypted secrets."""

    class Provider(models.TextChoices):
        CASHFREE = "cashfree", "Cashfree"

    class Environment(models.TextChoices):
        SANDBOX = "SANDBOX", "Sandbox"
        PRODUCTION = "PRODUCTION", "Production"

    provider = models.CharField(
        max_length=32, choices=Provider.choices, unique=True, default=Provider.CASHFREE
    )
    is_enabled = models.BooleanField(default=True, db_index=True)
    environment = models.CharField(
        max_length=16, choices=Environment.choices, default=Environment.SANDBOX
    )
    api_version = models.CharField(max_length=20, default="2025-01-01")
    app_id = models.CharField(max_length=180, blank=True, default="")
    encrypted_secret_key = models.TextField(blank=True, default="")
    encrypted_webhook_secret = models.TextField(blank=True, default="")
    last_tested_at = models.DateTimeField(null=True, blank=True)
    last_test_status = models.CharField(max_length=20, blank=True, default="")
    last_test_message = models.CharField(max_length=255, blank=True, default="")
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="updated_gateway_configs",
    )

    class Meta:
        verbose_name = "Payment Gateway Configuration"
        verbose_name_plural = "Payment Gateway Configurations"

    def set_secret_key(self, raw_secret: str) -> None:
        self.encrypted_secret_key = encrypt_secret(raw_secret.strip()) if raw_secret.strip() else ""

    def get_secret_key(self) -> str:
        if not self.encrypted_secret_key:
            return ""
        try:
            return decrypt_secret(self.encrypted_secret_key)
        except ValueError:
            return ""

    def get_masked_secret_key(self) -> str:
        return mask_secret(self.get_secret_key())

    def set_webhook_secret(self, raw_secret: str) -> None:
        self.encrypted_webhook_secret = encrypt_secret(raw_secret.strip()) if raw_secret.strip() else ""

    def get_webhook_secret(self) -> str:
        if not self.encrypted_webhook_secret:
            return ""
        try:
            return decrypt_secret(self.encrypted_webhook_secret)
        except ValueError:
            return ""

    def get_masked_webhook_secret(self) -> str:
        return mask_secret(self.get_webhook_secret())

    def __str__(self):
        return f"{self.get_provider_display()} ({self.environment})"
