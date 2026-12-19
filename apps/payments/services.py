import hashlib
import logging
import uuid
from decimal import Decimal

logger = logging.getLogger(__name__)

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.accounts.services import log_audit_event
from apps.core.email import send_email_async
from apps.inventory.models import StockMovement
from apps.inventory.services import (
    commit_reserved_stock,
    release_reserved_stock,
    reserve_stock_for_items,
)
from apps.notifications.models import Notification
from apps.orders.models import Order
from apps.orders.services import record_order_status_history
from apps.payments.cashfree import CashfreeClient
from apps.payments.models import Payment, Refund, RefundRequest, WebhookEvent

ALLOWED_PAYMENT_TRANSITIONS: dict[str, set[str]] = {
    Payment.Status.CREATED: {
        Payment.Status.INITIATED,
        Payment.Status.PENDING,
        Payment.Status.SUCCESS,
        Payment.Status.FAILED,
        Payment.Status.CANCELLED,
    },
    Payment.Status.INITIATED: {
        Payment.Status.PENDING,
        Payment.Status.SUCCESS,
        Payment.Status.FAILED,
        Payment.Status.CANCELLED,
    },
    Payment.Status.PENDING: {
        Payment.Status.SUCCESS,
        Payment.Status.FAILED,
        Payment.Status.CANCELLED,
    },
    Payment.Status.SUCCESS: {
        Payment.Status.PARTIALLY_REFUNDED,
        Payment.Status.REFUNDED,
    },
    Payment.Status.PARTIALLY_REFUNDED: {
        Payment.Status.PARTIALLY_REFUNDED,
        Payment.Status.REFUNDED,
    },
    Payment.Status.FAILED: set(),
    Payment.Status.CANCELLED: set(),
    Payment.Status.REFUNDED: set(),
}


def validate_payment_transition(current_status: str, target_status: str) -> None:
    """Enforce valid backend payment status transitions."""
    if current_status == target_status:
        return
    allowed = ALLOWED_PAYMENT_TRANSITIONS.get(current_status, set())
    if target_status not in allowed:
        raise ValidationError(
            f"Invalid payment status transition from '{current_status}' to '{target_status}'."
        )


@transaction.atomic
def initiate_cashfree_payment(
    *, order: Order, return_url: str, client: CashfreeClient | None = None
) -> Payment:
    """Create a Payment record and Cashfree payment session for an Order."""
    if Payment.objects.filter(order=order, status=Payment.Status.SUCCESS).exists():
        raise ValidationError("Order has already been paid.")

    existing = Payment.objects.filter(
        order=order, status__in=[Payment.Status.INITIATED, Payment.Status.PENDING]
    ).first()
    if existing and existing.payment_session_id:
        return existing

    cf_client = client or CashfreeClient()
    cf_order_id = f"cf_{order.order_number}_{uuid.uuid4().hex[:6]}"
    idempotency_key = uuid.uuid4().hex

    cf_response = cf_client.create_order(
        order_id=cf_order_id,
        order_amount=order.grand_total,
        customer_id=str(order.user_id),
        customer_email=order.user.email,
        customer_phone=order.user.phone or "9999999999",
        return_url=return_url,
        idempotency_key=idempotency_key,
    )

    payment = Payment.objects.create(
        order=order,
        customer=order.user,
        cashfree_order_id=cf_response.get("order_id", cf_order_id),
        payment_session_id=cf_response.get("payment_session_id", ""),
        idempotency_key=idempotency_key,
        amount=order.grand_total,
        currency="INR",
        status=Payment.Status.PENDING,
    )
    log_audit_event(
        actor=order.user,
        action="payment.initiated",
        target_model="Payment",
        target_id=str(payment.id),
        changes={"cashfree_order_id": payment.cashfree_order_id, "amount": str(payment.amount)},
    )
    return payment


@transaction.atomic
def mark_payment_success(
    *,
    payment: Payment,
    cf_payment_id: str,
    payment_method: str = "",
    transaction_reference: str = "",
    raw_payload: dict | None = None,
) -> Payment:
    """Idempotently mark payment as SUCCESS, confirm order, and commit reserved stock."""
    payment = Payment.objects.select_for_update().select_related("order").get(pk=payment.pk)
    if payment.status in (
        Payment.Status.SUCCESS,
        Payment.Status.PARTIALLY_REFUNDED,
        Payment.Status.REFUNDED,
    ):
        return payment

    validate_payment_transition(payment.status, Payment.Status.SUCCESS)
    payment.status = Payment.Status.SUCCESS
    payment.cashfree_payment_id = cf_payment_id or payment.cashfree_payment_id
    if payment_method:
        payment.payment_method = payment_method
    if transaction_reference:
        payment.transaction_reference = transaction_reference[:120]
    if raw_payload:
        payment.raw_webhook_payload = raw_payload
    payment.verified_at = timezone.now()
    payment.save()

    order = Order.objects.select_for_update().get(pk=payment.order_id)
    if order.payment_status != Order.PaymentStatus.PAID:
        old_status = order.status
        order.payment_status = Order.PaymentStatus.PAID
        if order.status == Order.OrderStatus.PENDING:
            order.status = Order.OrderStatus.CONFIRMED
        order.save(update_fields=["payment_status", "status", "updated_at"])

        if order.status != old_status:
            record_order_status_history(
                order=order,
                previous_status=old_status,
                new_status=order.status,
                actor=order.user,
                updated_by_label="System (Cashfree)",
                notes=f"Payment verified ({payment.cashfree_payment_id or payment.cashfree_order_id})",
            )

        items = list(order.items.values_list("variant_id", "quantity"))
        commit_reserved_stock(items=items, reference_id=order.order_number, actor=order.user)

        Notification.objects.create(
            user=order.user,
            channel=Notification.Channel.IN_APP,
            event_type="payment.success",
            title="Payment Confirmed",
            message=f"Payment received for Order {order.order_number}.",
            metadata={"order_number": order.order_number},
        )
        log_audit_event(
            actor=order.user,
            action="payment.success",
            target_model="Payment",
            target_id=str(payment.id),
            changes={
                "cashfree_order_id": payment.cashfree_order_id,
                "cashfree_payment_id": payment.cashfree_payment_id,
                "amount": str(payment.amount),
            },
        )
    return payment


@transaction.atomic
def mark_payment_failed(*, payment: Payment, raw_payload: dict | None = None) -> Payment:
    """Idempotently mark payment as FAILED and release reserved stock."""
    payment = Payment.objects.select_for_update().select_related("order").get(pk=payment.pk)
    if payment.status in (
        Payment.Status.SUCCESS,
        Payment.Status.FAILED,
        Payment.Status.CANCELLED,
        Payment.Status.PARTIALLY_REFUNDED,
        Payment.Status.REFUNDED,
    ):
        return payment

    validate_payment_transition(payment.status, Payment.Status.FAILED)
    payment.status = Payment.Status.FAILED
    if raw_payload:
        payment.raw_webhook_payload = raw_payload
    payment.save()

    order = Order.objects.select_for_update().get(pk=payment.order_id)
    if order.payment_status == Order.PaymentStatus.PENDING:
        old_status = order.status
        order.payment_status = Order.PaymentStatus.FAILED
        order.status = Order.OrderStatus.CANCELLED
        order.cancellation_reason = "Payment failed"
        order.save(update_fields=["payment_status", "status", "cancellation_reason", "updated_at"])
        record_order_status_history(
            order=order,
            previous_status=old_status,
            new_status=Order.OrderStatus.CANCELLED,
            actor=order.user,
            updated_by_label="System (Cashfree)",
            notes="Payment failed",
        )

        items = list(order.items.values_list("variant_id", "quantity"))
        release_reserved_stock(
            items=items,
            reference_id=order.order_number,
            reason=StockMovement.Reason.RELEASE,
            actor=order.user,
        )
        log_audit_event(
            actor=order.user,
            action="payment.failed",
            target_model="Payment",
            target_id=str(payment.id),
            changes={"cashfree_order_id": payment.cashfree_order_id},
        )
    return payment


@transaction.atomic
def mark_payment_cancelled(*, payment: Payment, raw_payload: dict | None = None) -> Payment:
    """Idempotently mark payment as CANCELLED (user dropped) and release reserved stock."""
    payment = Payment.objects.select_for_update().select_related("order").get(pk=payment.pk)
    if payment.status in (
        Payment.Status.SUCCESS,
        Payment.Status.FAILED,
        Payment.Status.CANCELLED,
        Payment.Status.PARTIALLY_REFUNDED,
        Payment.Status.REFUNDED,
    ):
        return payment

    validate_payment_transition(payment.status, Payment.Status.CANCELLED)
    payment.status = Payment.Status.CANCELLED
    if raw_payload:
        payment.raw_webhook_payload = raw_payload
    payment.save()

    order = Order.objects.select_for_update().get(pk=payment.order_id)
    if order.payment_status == Order.PaymentStatus.PENDING:
        old_status = order.status
        order.payment_status = Order.PaymentStatus.FAILED
        order.status = Order.OrderStatus.CANCELLED
        order.cancellation_reason = "Payment cancelled"
        order.save(update_fields=["payment_status", "status", "cancellation_reason", "updated_at"])
        record_order_status_history(
            order=order,
            previous_status=old_status,
            new_status=Order.OrderStatus.CANCELLED,
            actor=order.user,
            updated_by_label="System (Cashfree)",
            notes="Payment cancelled by user",
        )

        items = list(order.items.values_list("variant_id", "quantity"))
        release_reserved_stock(
            items=items,
            reference_id=order.order_number,
            reason=StockMovement.Reason.RELEASE,
            actor=order.user,
        )
        log_audit_event(
            actor=order.user,
            action="payment.cancelled",
            target_model="Payment",
            target_id=str(payment.id),
            changes={"cashfree_order_id": payment.cashfree_order_id},
        )
    return payment


def verify_payment_with_cashfree(
    *, cashfree_order_id: str, client: CashfreeClient | None = None
) -> Payment:
    """Verify payment status directly from Cashfree server API (never trust frontend)."""
    payment = Payment.objects.filter(cashfree_order_id=cashfree_order_id).first()
    if not payment:
        raise ValidationError("Payment record not found.")

    if payment.status in (
        Payment.Status.SUCCESS,
        Payment.Status.PARTIALLY_REFUNDED,
        Payment.Status.REFUNDED,
    ):
        return payment

    cf_client = client or CashfreeClient()
    cf_payments = cf_client.fetch_order_payments(cashfree_order_id)

    for p in cf_payments:
        if p.get("payment_status") == "SUCCESS":
            cf_amount = p.get("payment_amount") or p.get("order_amount")
            cf_currency = str(p.get("payment_currency") or payment.currency).upper()
            if cf_amount is not None and Decimal(str(cf_amount)) != payment.amount:
                raise ValidationError("Payment amount mismatch detected during verification.")
            if cf_currency != payment.currency:
                raise ValidationError("Payment currency mismatch detected during verification.")

            return mark_payment_success(
                payment=payment,
                cf_payment_id=str(p.get("cf_payment_id", "")),
                payment_method=str(p.get("payment_group", "")),
                transaction_reference=str(p.get("bank_reference", "") or ""),
                raw_payload=p,
            )

    if any(p.get("payment_status") in ("USER_DROPPED", "CANCELLED") for p in cf_payments):
        cancelled_payload = next(
            p for p in cf_payments if p.get("payment_status") in ("USER_DROPPED", "CANCELLED")
        )
        logger.info("Cashfree verify cancelled/dropped for order %s", cashfree_order_id)
        return mark_payment_cancelled(payment=payment, raw_payload=cancelled_payload)

    terminal_fail = ("FAILED", "DECLINED", "TERMINATED", "EXPIRED", "VOID")
    if any(p.get("payment_status") in terminal_fail for p in cf_payments):
        failed_payload = next(
            p for p in cf_payments if p.get("payment_status") in terminal_fail
        )
        logger.info("Cashfree verify failed for order %s", cashfree_order_id)
        return mark_payment_failed(payment=payment, raw_payload=failed_payload)

    if payment.status in (Payment.Status.CREATED, Payment.Status.INITIATED):
        payment.status = Payment.Status.PENDING
        payment.save(update_fields=["status", "updated_at"])
    logger.info("Cashfree verify pending for order %s", cashfree_order_id)
    return payment


@transaction.atomic
def retry_cashfree_payment(
    *,
    cashfree_order_id: str,
    return_url: str,
    client: CashfreeClient | None = None,
) -> Payment:
    """Create a fresh Cashfree payment session for an unpaid/failed order without duplicating it."""
    payment = (
        Payment.objects.select_for_update()
        .select_related("order__user")
        .filter(cashfree_order_id=cashfree_order_id)
        .first()
    )
    if not payment:
        raise ValidationError("Payment record not found.")

    order = Order.objects.select_for_update().get(pk=payment.order_id)
    if (
        order.payment_status == Order.PaymentStatus.PAID
        or Payment.objects.filter(order=order, status=Payment.Status.SUCCESS).exists()
    ):
        raise ValidationError("Order has already been paid.")

    cf_client = client or CashfreeClient()

    # Check if the current Cashfree order actually succeeded or failed before creating a new session
    if payment.status in (Payment.Status.INITIATED, Payment.Status.PENDING):
        try:
            verified = verify_payment_with_cashfree(
                cashfree_order_id=payment.cashfree_order_id, client=cf_client
            )
            if verified.status == Payment.Status.SUCCESS:
                return verified
            if verified.status == Payment.Status.PENDING and verified.payment_session_id:
                return verified
            payment = verified
            order.refresh_from_db()
        except Exception:
            if payment.payment_session_id:
                return payment

    if order.status == Order.OrderStatus.CANCELLED:
        if order.cancellation_reason not in ("Payment failed", "Payment cancelled"):
            raise ValidationError("Cancelled orders cannot be retried.")
        items = list(order.items.values_list("variant_id", "quantity"))
        reserve_stock_for_items(items=items, reference_id=order.order_number, actor=order.user)
        order.status = Order.OrderStatus.PENDING
        order.payment_status = Order.PaymentStatus.PENDING
        order.cancellation_reason = ""
        order.save(update_fields=["status", "payment_status", "cancellation_reason", "updated_at"])

    cf_order_id = f"cf_{order.order_number}_{uuid.uuid4().hex[:6]}"
    idempotency_key = uuid.uuid4().hex
    cf_response = cf_client.create_order(
        order_id=cf_order_id,
        order_amount=order.grand_total,
        customer_id=str(order.user_id),
        customer_email=order.user.email,
        customer_phone=order.user.phone or "9999999999",
        return_url=return_url,
        idempotency_key=idempotency_key,
    )

    payment = Payment.objects.create(
        order=order,
        customer=order.user,
        cashfree_order_id=cf_response.get("order_id", cf_order_id),
        payment_session_id=cf_response.get("payment_session_id", ""),
        idempotency_key=idempotency_key,
        amount=order.grand_total,
        currency="INR",
        status=Payment.Status.PENDING,
    )
    log_audit_event(
        actor=order.user,
        action="payment.initiated",
        target_model="Payment",
        target_id=str(payment.id),
        changes={"cashfree_order_id": payment.cashfree_order_id, "amount": str(payment.amount)},
    )
    return payment


def _notify_refund_event(*, refund: Refund, state: str) -> None:
    """Create in-app notification and send customer email on refund initiated/completed/failed."""
    order = refund.order
    user = order.user
    if state == "completed":
        title = "Refund Successful"
        msg = (
            f"Your refund of ₹{refund.amount} for Order {order.order_number} "
            f"(Ref: {refund.cashfree_refund_id}) has been completed."
        )
        event_type = "payment.refund_completed"
    elif state == "failed":
        title = "Refund Failed"
        msg = (
            f"Your refund of ₹{refund.amount} for Order {order.order_number} "
            f"(Ref: {refund.cashfree_refund_id}) failed. Our team is reviewing it."
        )
        event_type = "payment.refund_failed"
    else:
        title = "Refund Initiated"
        msg = (
            f"A refund of ₹{refund.amount} for Order {order.order_number} "
            f"(Ref: {refund.cashfree_refund_id}) has been initiated and is processing."
        )
        event_type = "payment.refund_initiated"

    Notification.objects.create(
        user=user,
        channel=Notification.Channel.IN_APP,
        event_type=event_type,
        title=title,
        message=msg,
        metadata={
            "order_number": order.order_number,
            "refund_id": refund.cashfree_refund_id,
            "amount": str(refund.amount),
            "status": refund.status,
        },
    )
    if getattr(user, "email", None):
        send_email_async(
            subject=f"CrazyDeal {title} - Order {order.order_number}",
            message=f"Hi {user.full_name},\n\n{msg}\n\nThank you,\nCrazyDeal",
            recipient_list=[user.email],
        )


def _apply_refund_outcome(
    *,
    refund: Refund,
    cf_status: str,
    raw_payload: dict | None = None,
    actor=None,
    source_label: str = "System (Cashfree)",
    is_initial: bool = False,
) -> Refund:
    """Apply Cashfree refund status atomically; only mark Order/Payment refunded on SUCCESS."""
    refund = Refund.objects.select_for_update().select_related("payment", "order").get(pk=refund.pk)
    prev_status = refund.status
    upper = str(cf_status or "").upper()

    if upper == "SUCCESS":
        refund.status = Refund.Status.SUCCESS
        refund.processed_at = refund.processed_at or timezone.now()
    elif upper in ("FAILED", "CANCELLED"):
        refund.status = Refund.Status.FAILED
    else:
        refund.status = Refund.Status.PENDING

    if raw_payload is not None:
        refund.raw_response = raw_payload
    refund.verified_at = timezone.now()
    refund.save(
        update_fields=[
            "status",
            "raw_response",
            "processed_at",
            "verified_at",
            "updated_at",
        ]
    )

    payment = Payment.objects.select_for_update().get(pk=refund.payment_id)
    order = Order.objects.select_for_update().get(pk=refund.order_id)

    total_succeeded = (
        Refund.objects.filter(payment=payment, status=Refund.Status.SUCCESS).aggregate(
            total=Sum("amount")
        )["total"]
        or Decimal("0.00")
    )

    if refund.status == Refund.Status.SUCCESS:
        if total_succeeded >= payment.amount:
            if payment.status != Payment.Status.REFUNDED:
                validate_payment_transition(payment.status, Payment.Status.REFUNDED)
                payment.status = Payment.Status.REFUNDED
            payment.refund_status = "refunded"
            payment.save(update_fields=["status", "refund_status", "updated_at"])

            if order.payment_status != Order.PaymentStatus.REFUNDED:
                order.payment_status = Order.PaymentStatus.REFUNDED
                old_order_status = order.status
                if order.status in (
                    Order.OrderStatus.CANCELLED,
                    Order.OrderStatus.RETURNED,
                    Order.OrderStatus.RETURN_APPROVED,
                    Order.OrderStatus.DELIVERED,
                ):
                    order.status = Order.OrderStatus.REFUNDED
                    order.save(update_fields=["payment_status", "status", "updated_at"])
                    record_order_status_history(
                        order=order,
                        previous_status=old_order_status,
                        new_status=Order.OrderStatus.REFUNDED,
                        actor=actor,
                        updated_by_label=source_label,
                        notes=f"Refund completed ({refund.cashfree_refund_id})",
                    )
                else:
                    order.save(update_fields=["payment_status", "updated_at"])
        elif total_succeeded > Decimal("0.00"):
            if payment.status not in (
                Payment.Status.PARTIALLY_REFUNDED,
                Payment.Status.REFUNDED,
            ):
                validate_payment_transition(payment.status, Payment.Status.PARTIALLY_REFUNDED)
                payment.status = Payment.Status.PARTIALLY_REFUNDED
            payment.refund_status = "partially_refunded"
            payment.save(update_fields=["status", "refund_status", "updated_at"])

        RefundRequest.objects.filter(refund=refund).update(
            status=RefundRequest.Status.COMPLETED
        )
        if prev_status != Refund.Status.SUCCESS or is_initial:
            _notify_refund_event(refund=refund, state="completed")
    elif refund.status == Refund.Status.FAILED:
        if total_succeeded == Decimal("0.00"):
            payment.refund_status = "failed"
            payment.save(update_fields=["refund_status", "updated_at"])
        RefundRequest.objects.filter(refund=refund).update(
            status=RefundRequest.Status.FAILED
        )
        if prev_status != Refund.Status.FAILED or is_initial:
            _notify_refund_event(refund=refund, state="failed")
    else:
        if total_succeeded == Decimal("0.00"):
            payment.refund_status = "pending"
            payment.save(update_fields=["refund_status", "updated_at"])
        RefundRequest.objects.filter(refund=refund).update(
            status=RefundRequest.Status.PROCESSING
        )
        if is_initial:
            _notify_refund_event(refund=refund, state="initiated")

    return refund


@transaction.atomic
def initiate_refund(
    *,
    payment: Payment,
    amount: Decimal,
    reason: str,
    actor=None,
    client: CashfreeClient | None = None,
) -> Refund:
    payment = Payment.objects.select_for_update().select_related("order").get(pk=payment.pk)
    if payment.status not in (Payment.Status.SUCCESS, Payment.Status.PARTIALLY_REFUNDED):
        raise ValidationError("Only successful payments can be refunded.")
    if amount <= Decimal("0.00") or amount > payment.amount:
        raise ValidationError("Invalid refund amount.")

    existing_pending = Refund.objects.filter(
        payment=payment,
        status__in=[Refund.Status.INITIATED, Refund.Status.PENDING],
    ).exists()
    if existing_pending:
        raise ValidationError("A refund is already in progress for this payment.")

    already_refunded = (
        Refund.objects.filter(
            payment=payment,
            status__in=[Refund.Status.INITIATED, Refund.Status.PENDING, Refund.Status.SUCCESS],
        ).aggregate(total=Sum("amount"))["total"]
        or Decimal("0.00")
    )
    if already_refunded + amount > payment.amount:
        remaining = payment.amount - already_refunded
        raise ValidationError(
            f"Refund exceeds remaining refundable balance (₹{remaining})."
        )

    refund_id = f"ref_{uuid.uuid4().hex[:12]}"
    cf_client = client or CashfreeClient()
    cf_resp = cf_client.create_refund(
        cashfree_order_id=payment.cashfree_order_id,
        refund_id=refund_id,
        refund_amount=amount,
        refund_note=reason,
    )

    cf_status = str(cf_resp.get("refund_status", "PENDING")).upper()
    refund = Refund.objects.create(
        payment=payment,
        order=payment.order,
        initiated_by=actor if getattr(actor, "is_authenticated", False) else None,
        cashfree_refund_id=refund_id,
        amount=amount,
        reason=reason,
        status=Refund.Status.INITIATED,
        raw_response=cf_resp,
        verified_at=timezone.now(),
    )
    actor_label = (
        f"Admin ({getattr(actor, 'full_name', '') or getattr(actor, 'email', 'Admin')})"
        if getattr(actor, "is_authenticated", False)
        else "System (Cashfree)"
    )
    return _apply_refund_outcome(
        refund=refund,
        cf_status=cf_status,
        raw_payload=cf_resp,
        actor=actor,
        source_label=actor_label,
        is_initial=True,
    )


@transaction.atomic
def sync_refund_status_with_cashfree(
    *, refund: Refund, client: CashfreeClient | None = None, actor=None
) -> Refund:
    """Verify refund status from Cashfree server API and update PostgreSQL."""
    cf_client = client or CashfreeClient()
    cf_resp = cf_client.fetch_refund(
        cashfree_order_id=refund.payment.cashfree_order_id,
        refund_id=refund.cashfree_refund_id,
    )
    cf_status = str(cf_resp.get("refund_status", "")).upper()
    return _apply_refund_outcome(
        refund=refund,
        cf_status=cf_status,
        raw_payload=cf_resp,
        actor=actor,
        source_label="System (Cashfree Sync)",
    )


@transaction.atomic
def create_refund_request_for_order(
    *,
    order: Order,
    request_type: str,
    reason: str,
    requested_amount: Decimal | None = None,
) -> RefundRequest | None:
    """Create a pending-approval RefundRequest for a paid online order (never for COD)."""
    is_cod = (
        order.payment_method == Order.PaymentMethod.COD
        or "[Payment: Cash on Delivery]" in (order.customer_note or "")
    )
    if is_cod or order.payment_status != Order.PaymentStatus.PAID:
        return None

    payment = (
        Payment.objects.filter(
            order=order,
            status__in=[Payment.Status.SUCCESS, Payment.Status.PARTIALLY_REFUNDED],
        )
        .order_by("-created_at")
        .first()
    )
    if not payment:
        return None

    existing = RefundRequest.objects.filter(
        order=order,
        request_type=request_type,
        status__in=[
            RefundRequest.Status.PENDING_APPROVAL,
            RefundRequest.Status.APPROVED,
            RefundRequest.Status.PROCESSING,
            RefundRequest.Status.COMPLETED,
        ],
    ).first()
    if existing:
        return existing

    already_refunded = (
        Refund.objects.filter(
            payment=payment,
            status__in=[Refund.Status.INITIATED, Refund.Status.PENDING, Refund.Status.SUCCESS],
        ).aggregate(total=Sum("amount"))["total"]
        or Decimal("0.00")
    )
    remaining = max(Decimal("0.00"), payment.amount - already_refunded)
    if remaining <= Decimal("0.00"):
        return None

    amt = min(requested_amount, remaining) if requested_amount else remaining
    return RefundRequest.objects.create(
        order=order,
        payment=payment,
        request_type=request_type,
        requested_amount=amt,
        reason=reason,
        status=RefundRequest.Status.PENDING_APPROVAL,
    )


@transaction.atomic
def process_cashfree_webhook(*, payload: dict, raw_body: bytes) -> str:
    """Idempotently process a verified Cashfree webhook event."""
    data = payload.get("data", {})
    event_type = str(payload.get("type", ""))
    order_info = data.get("order", {})
    payment_info = data.get("payment", {})
    refund_info = data.get("refund", {})

    cf_order_id = str(
        order_info.get("order_id") or refund_info.get("order_id") or ""
    ).strip()

    explicit_event_id = str(payload.get("event_id") or data.get("event_id") or "").strip()
    event_id = explicit_event_id or hashlib.sha256(raw_body).hexdigest()

    if WebhookEvent.objects.filter(event_id=event_id).exists():
        return "duplicate"

    # Handle Refund Webhooks
    if event_type == "REFUND_STATUS_WEBHOOK" or refund_info:
        cf_refund_id = str(refund_info.get("refund_id", "")).strip()
        refund = Refund.objects.filter(cashfree_refund_id=cf_refund_id).first()
        if refund:
            r_status = str(refund_info.get("refund_status", "")).upper()
            _apply_refund_outcome(
                refund=refund,
                cf_status=r_status,
                raw_payload=payload,
                source_label="Webhook (Cashfree)",
            )
        WebhookEvent.objects.create(
            event_id=event_id,
            event_type=event_type or "REFUND_STATUS_WEBHOOK",
            cashfree_order_id=cf_order_id,
            status=WebhookEvent.ProcessingStatus.PROCESSED if refund else WebhookEvent.ProcessingStatus.IGNORED,
            payload=payload,
        )
        return "processed" if refund else "ignored"

    if not cf_order_id:
        WebhookEvent.objects.create(
            event_id=event_id,
            event_type=event_type,
            status=WebhookEvent.ProcessingStatus.FAILED,
            payload=payload,
            error_message="Missing order_id",
        )
        raise ValidationError("Missing order_id.")

    payment = Payment.objects.filter(cashfree_order_id=cf_order_id).first()
    if not payment:
        WebhookEvent.objects.create(
            event_id=event_id,
            event_type=event_type,
            cashfree_order_id=cf_order_id,
            status=WebhookEvent.ProcessingStatus.IGNORED,
            payload=payload,
            error_message="Payment not found",
        )
        return "not_found"

    pay_status = str(payment_info.get("payment_status", "")).upper()

    if event_type == "PAYMENT_SUCCESS_WEBHOOK" or pay_status == "SUCCESS":
        cf_amount = payment_info.get("payment_amount") or order_info.get("order_amount")
        cf_currency = str(payment_info.get("payment_currency") or order_info.get("order_currency") or payment.currency).upper()
        if cf_amount is not None and Decimal(str(cf_amount)) != payment.amount:
            WebhookEvent.objects.create(
                event_id=event_id,
                event_type=event_type,
                cashfree_order_id=cf_order_id,
                status=WebhookEvent.ProcessingStatus.FAILED,
                payload=payload,
                error_message="Amount mismatch",
            )
            raise ValidationError("Amount mismatch.")
        if cf_currency != payment.currency:
            WebhookEvent.objects.create(
                event_id=event_id,
                event_type=event_type,
                cashfree_order_id=cf_order_id,
                status=WebhookEvent.ProcessingStatus.FAILED,
                payload=payload,
                error_message="Currency mismatch",
            )
            raise ValidationError("Currency mismatch.")

        mark_payment_success(
            payment=payment,
            cf_payment_id=str(payment_info.get("cf_payment_id", "")),
            payment_method=str(payment_info.get("payment_group", "")),
            transaction_reference=str(payment_info.get("bank_reference", "") or ""),
            raw_payload=payload,
        )
    elif event_type == "PAYMENT_USER_DROPPED_WEBHOOK" or pay_status in (
        "USER_DROPPED",
        "CANCELLED",
    ):
        logger.info("Cashfree webhook user dropped/cancelled: %s", cf_order_id)
        mark_payment_cancelled(payment=payment, raw_payload=payload)
    elif event_type == "PAYMENT_FAILED_WEBHOOK" or pay_status in (
        "FAILED",
        "DECLINED",
        "TERMINATED",
        "EXPIRED",
        "VOID",
    ):
        logger.info("Cashfree webhook payment failed (%s): %s", pay_status, cf_order_id)
        mark_payment_failed(payment=payment, raw_payload=payload)

    WebhookEvent.objects.create(
        event_id=event_id,
        event_type=event_type or pay_status,
        cashfree_order_id=cf_order_id,
        status=WebhookEvent.ProcessingStatus.PROCESSED,
        payload=payload,
    )
    return "processed"
