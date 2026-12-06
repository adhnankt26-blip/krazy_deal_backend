import uuid
from decimal import Decimal

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.inventory.models import StockMovement
from apps.inventory.services import commit_reserved_stock, release_reserved_stock
from apps.notifications.models import Notification
from apps.orders.models import Order
from apps.payments.cashfree import CashfreeClient
from apps.payments.models import Payment, Refund


@transaction.atomic
def initiate_cashfree_payment(*, order: Order, return_url: str, client: CashfreeClient | None = None) -> Payment:
    """Create a Payment record and Cashfree payment session for an Order."""
    existing = Payment.objects.filter(
        order=order, status__in=[Payment.Status.INITIATED, Payment.Status.PENDING]
    ).first()
    if existing:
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

    return Payment.objects.create(
        order=order,
        cashfree_order_id=cf_response.get("order_id", cf_order_id),
        payment_session_id=cf_response.get("payment_session_id", ""),
        idempotency_key=idempotency_key,
        amount=order.grand_total,
        status=Payment.Status.PENDING,
    )


@transaction.atomic
def mark_payment_success(
    *,
    payment: Payment,
    cf_payment_id: str,
    payment_method: str = "",
    raw_payload: dict | None = None,
) -> Payment:
    """Idempotently mark payment as SUCCESS, confirm order, and commit reserved stock."""
    payment = Payment.objects.select_for_update().select_related("order").get(pk=payment.pk)
    if payment.status == Payment.Status.SUCCESS:
        return payment

    payment.status = Payment.Status.SUCCESS
    payment.cashfree_payment_id = cf_payment_id or payment.cashfree_payment_id
    if payment_method:
        payment.payment_method = payment_method
    if raw_payload:
        payment.raw_webhook_payload = raw_payload
    payment.verified_at = timezone.now()
    payment.save()

    order = Order.objects.select_for_update().get(pk=payment.order_id)
    if order.payment_status != Order.PaymentStatus.PAID:
        order.payment_status = Order.PaymentStatus.PAID
        if order.status == Order.OrderStatus.PENDING:
            order.status = Order.OrderStatus.CONFIRMED
        order.save(update_fields=["payment_status", "status", "updated_at"])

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
    return payment


@transaction.atomic
def mark_payment_failed(*, payment: Payment, raw_payload: dict | None = None) -> Payment:
    """Idempotently mark payment as FAILED and release reserved stock."""
    payment = Payment.objects.select_for_update().select_related("order").get(pk=payment.pk)
    if payment.status in (Payment.Status.SUCCESS, Payment.Status.FAILED):
        return payment

    payment.status = Payment.Status.FAILED
    if raw_payload:
        payment.raw_webhook_payload = raw_payload
    payment.save()

    order = Order.objects.select_for_update().get(pk=payment.order_id)
    if order.payment_status == Order.PaymentStatus.PENDING:
        order.payment_status = Order.PaymentStatus.FAILED
        order.status = Order.OrderStatus.CANCELLED
        order.cancellation_reason = "Payment failed"
        order.save(update_fields=["payment_status", "status", "cancellation_reason", "updated_at"])

        items = list(order.items.values_list("variant_id", "quantity"))
        release_reserved_stock(
            items=items,
            reference_id=order.order_number,
            reason=StockMovement.Reason.RELEASE,
            actor=order.user,
        )
    return payment


def verify_payment_with_cashfree(
    *, cashfree_order_id: str, client: CashfreeClient | None = None
) -> Payment:
    """Verify payment status directly from Cashfree server API (never trust frontend)."""
    payment = Payment.objects.filter(cashfree_order_id=cashfree_order_id).first()
    if not payment:
        raise ValidationError("Payment record not found.")

    cf_client = client or CashfreeClient()
    cf_payments = cf_client.fetch_order_payments(cashfree_order_id)

    for p in cf_payments:
        if p.get("payment_status") == "SUCCESS":
            return mark_payment_success(
                payment=payment,
                cf_payment_id=str(p.get("cf_payment_id", "")),
                payment_method=str(p.get("payment_group", "")),
                raw_payload=p,
            )

    if any(p.get("payment_status") == "FAILED" for p in cf_payments):
        return mark_payment_failed(payment=payment, raw_payload=cf_payments[0])

    return payment


@transaction.atomic
def initiate_refund(
    *, payment: Payment, amount: Decimal, reason: str, client: CashfreeClient | None = None
) -> Refund:
    if payment.status != Payment.Status.SUCCESS:
        raise ValidationError("Only successful payments can be refunded.")
    if amount <= Decimal("0.00") or amount > payment.amount:
        raise ValidationError("Invalid refund amount.")

    refund_id = f"ref_{uuid.uuid4().hex[:12]}"
    cf_client = client or CashfreeClient()
    cf_client.create_refund(
        cashfree_order_id=payment.cashfree_order_id,
        refund_id=refund_id,
        refund_amount=amount,
        refund_note=reason,
    )

    refund = Refund.objects.create(
        payment=payment,
        order=payment.order,
        cashfree_refund_id=refund_id,
        amount=amount,
        reason=reason,
        status=Refund.Status.INITIATED,
    )
    if amount == payment.amount:
        payment.status = Payment.Status.REFUNDED
        payment.save(update_fields=["status", "updated_at"])
        payment.order.payment_status = Order.PaymentStatus.REFUNDED
        payment.order.save(update_fields=["payment_status", "updated_at"])
    return refund
