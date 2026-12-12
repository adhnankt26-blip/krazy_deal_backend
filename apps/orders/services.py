import uuid
from decimal import Decimal

from django.db import transaction
from django.db.models import F
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.cart.models import Cart
from apps.cart.services import calculate_cart_totals
from apps.coupons.models import Coupon
from apps.coupons.services import quantize_money
from apps.inventory.models import StockMovement
from apps.inventory.services import (
    adjust_stock,
    release_reserved_stock,
    reserve_stock_for_items,
)
from apps.notifications.models import Notification
from apps.orders.models import Order, OrderItem


def _generate_order_number() -> str:
    stamp = timezone.now().strftime("%Y%m%d")
    short = uuid.uuid4().hex[:6].upper()
    return f"KD-{stamp}-{short}"


@transaction.atomic
def create_order_from_cart(
    *,
    user,
    shipping_address: dict,
    billing_address: dict,
    customer_note: str = "",
    delivery_type: str = "normal",
) -> Order:
    """
    Atomically lock inventory, snapshot cart prices/GST/addresses,
    create Order + OrderItems, and clear active cart.
    """
    cart = (
        Cart.objects.select_for_update()
        .filter(user=user, is_active=True)
        .first()
    )
    if not cart:
        raise ValidationError("No active cart found.")

    items = list(cart.items.select_related("variant__product").all())
    if not items:
        raise ValidationError("Your cart is empty.")

    totals = calculate_cart_totals(
        cart,
        shipping_state=shipping_address.get("state", ""),
        delivery_type=delivery_type,
    )
    if totals.get("coupon_error"):
        raise ValidationError(totals["coupon_error"])

    order_number = _generate_order_number()

    # Reserve stock atomically with row-level lock (prevents overselling)
    stock_pairs = [(item.variant_id, item.quantity) for item in items]
    reserve_stock_for_items(items=stock_pairs, reference_id=order_number, actor=user)

    order = Order.objects.create(
        order_number=order_number,
        user=user,
        status=Order.OrderStatus.PENDING,
        payment_status=Order.PaymentStatus.PENDING,
        coupon=cart.coupon,
        coupon_code_snapshot=cart.coupon.code if cart.coupon else "",
        subtotal=Decimal(totals["subtotal"]),
        discount_total=Decimal(totals["discount_total"]),
        cgst_total=Decimal(totals["cgst_total"]),
        sgst_total=Decimal(totals["sgst_total"]),
        igst_total=Decimal(totals["igst_total"]),
        tax_total=Decimal(totals["tax_total"]),
        shipping_fee=Decimal(totals["shipping_fee"]),
        grand_total=Decimal(totals["grand_total"]),
        shipping_address_snapshot=shipping_address,
        billing_address_snapshot=billing_address,
        customer_note=customer_note,
    )

    for item in items:
        unit_price = item.variant.effective_price
        line_sub = quantize_money(unit_price * item.quantity)
        gst_rate = item.variant.product.gst_rate
        line_tax = quantize_money((line_sub * gst_rate) / Decimal("100"))
        OrderItem.objects.create(
            order=order,
            variant=item.variant,
            product_name_snapshot=item.variant.product.name,
            variant_name_snapshot=item.variant.name,
            sku_snapshot=item.variant.sku,
            hsn_snapshot=item.variant.product.hsn_code,
            gst_rate_snapshot=gst_rate,
            unit_price=unit_price,
            quantity=item.quantity,
            tax_amount=line_tax,
            line_total=quantize_money(line_sub + line_tax),
        )

    if cart.coupon:
        Coupon.objects.filter(pk=cart.coupon_id).update(used_count=F("used_count") + 1)

    cart.is_active = False
    cart.save(update_fields=["is_active", "updated_at"])

    Notification.objects.create(
        user=user,
        channel=Notification.Channel.IN_APP,
        event_type="order.created",
        title="Order Placed",
        message=f"Order {order.order_number} placed. Complete payment to confirm.",
        metadata={"order_number": order.order_number},
    )
    return order


@transaction.atomic
def cancel_order(*, order: Order, reason: str, actor) -> Order:
    """Cancel an eligible order and release/restore stock atomically."""
    order = Order.objects.select_for_update().get(pk=order.pk)
    cancellable = {Order.OrderStatus.PENDING, Order.OrderStatus.CONFIRMED, Order.OrderStatus.PROCESSING}
    if order.status not in cancellable:
        raise ValidationError(f"Order in status '{order.status}' cannot be cancelled.")

    items = list(order.items.values_list("variant_id", "quantity"))
    if order.payment_status == Order.PaymentStatus.PENDING:
        release_reserved_stock(
            items=items,
            reference_id=order.order_number,
            reason=StockMovement.Reason.CANCEL,
            actor=actor,
        )
    elif order.payment_status == Order.PaymentStatus.PAID:
        for variant_id, qty in items:
            adjust_stock(
                variant_id=variant_id,
                delta=qty,
                reason=StockMovement.Reason.CANCEL,
                reference_id=order.order_number,
                note=f"Order cancelled: {reason}",
                actor=actor,
            )

    order.status = Order.OrderStatus.CANCELLED
    order.cancellation_reason = reason
    order.save(update_fields=["status", "cancellation_reason", "updated_at"])

    Notification.objects.create(
        user=order.user,
        channel=Notification.Channel.IN_APP,
        event_type="order.cancelled",
        title="Order Cancelled",
        message=f"Order {order.order_number} has been cancelled.",
        metadata={"order_number": order.order_number},
    )
    return order


@transaction.atomic
def request_order_return(*, order: Order, reason: str, actor) -> Order:
    """Mark a delivered order as returned and restore stock."""
    order = Order.objects.select_for_update().get(pk=order.pk)
    if order.status != Order.OrderStatus.DELIVERED:
        raise ValidationError("Only delivered orders are eligible for return/replacement.")

    items = list(order.items.values_list("variant_id", "quantity"))
    for variant_id, qty in items:
        adjust_stock(
            variant_id=variant_id,
            delta=qty,
            reason=StockMovement.Reason.RETURN,
            reference_id=order.order_number,
            note=f"Return requested: {reason}",
            actor=actor,
        )

    order.status = Order.OrderStatus.RETURNED
    order.cancellation_reason = reason
    order.save(update_fields=["status", "cancellation_reason", "updated_at"])

    Notification.objects.create(
        user=order.user,
        channel=Notification.Channel.IN_APP,
        event_type="order.returned",
        title="Return Request Submitted",
        message=f"Return request for Order {order.order_number} has been recorded.",
        metadata={"order_number": order.order_number},
    )
    return order
