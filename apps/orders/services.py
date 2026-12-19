import uuid
from decimal import Decimal

from django.db import transaction
from django.db.models import F
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.accounts.services import log_audit_event
from apps.cart.models import Cart
from apps.cart.services import calculate_cart_totals, calculate_pricing_totals
from apps.coupons.models import Coupon
from apps.coupons.services import quantize_money
from apps.inventory.models import StockMovement
from apps.inventory.services import (
    adjust_stock,
    release_reserved_stock,
    reserve_stock_for_items,
)
from apps.notifications.models import Notification
from apps.orders.models import Order, OrderItem, OrderStatusHistory
from apps.products.models import Product, ProductVariant
from apps.shipping.models import Shipment, TrackingEvent


ALLOWED_ORDER_TRANSITIONS: dict[str, set[str]] = {
    Order.OrderStatus.PENDING: {
        Order.OrderStatus.CONFIRMED,
        Order.OrderStatus.PROCESSING,
        Order.OrderStatus.CANCELLED,
    },
    Order.OrderStatus.CONFIRMED: {
        Order.OrderStatus.PROCESSING,
        Order.OrderStatus.PACKED,
        Order.OrderStatus.SHIPPED,
        Order.OrderStatus.CANCELLED,
    },
    Order.OrderStatus.PROCESSING: {
        Order.OrderStatus.PACKED,
        Order.OrderStatus.SHIPPED,
        Order.OrderStatus.CANCELLED,
    },
    Order.OrderStatus.PACKED: {
        Order.OrderStatus.SHIPPED,
        Order.OrderStatus.OUT_FOR_DELIVERY,
        Order.OrderStatus.CANCELLED,
    },
    Order.OrderStatus.SHIPPED: {
        Order.OrderStatus.OUT_FOR_DELIVERY,
        Order.OrderStatus.DELIVERED,
        Order.OrderStatus.CANCELLED,
    },
    Order.OrderStatus.OUT_FOR_DELIVERY: {
        Order.OrderStatus.DELIVERED,
        Order.OrderStatus.SHIPPED,
        Order.OrderStatus.CANCELLED,
    },
    Order.OrderStatus.DELIVERED: {
        Order.OrderStatus.RETURN_REQUESTED,
        Order.OrderStatus.RETURNED,
        Order.OrderStatus.REFUNDED,
    },
    Order.OrderStatus.RETURN_REQUESTED: {
        Order.OrderStatus.RETURN_APPROVED,
        Order.OrderStatus.RETURNED,
        Order.OrderStatus.DELIVERED,
        Order.OrderStatus.REFUNDED,
    },
    Order.OrderStatus.RETURN_APPROVED: {
        Order.OrderStatus.RETURNED,
        Order.OrderStatus.REFUNDED,
    },
    Order.OrderStatus.RETURNED: {
        Order.OrderStatus.REFUNDED,
    },
    Order.OrderStatus.CANCELLED: {
        Order.OrderStatus.REFUNDED,
    },
    Order.OrderStatus.REFUNDED: set(),
}


def record_order_status_history(
    *,
    order: Order,
    previous_status: str,
    new_status: str,
    actor=None,
    updated_by_label: str = "System",
    notes: str = "",
) -> OrderStatusHistory:
    """Append an immutable OrderStatusHistory entry."""
    return OrderStatusHistory.objects.create(
        order=order,
        previous_status=previous_status or "",
        new_status=new_status,
        changed_by=actor if getattr(actor, "is_authenticated", False) else None,
        updated_by_label=updated_by_label[:120],
        notes=notes or "",
    )


_STATUS_NOTIFICATION_COPY: dict[str, tuple[str, str]] = {
    Order.OrderStatus.CONFIRMED: (
        "Payment Confirmed",
        "Your order {order_number} is confirmed and will be processed shortly.",
    ),
    Order.OrderStatus.PROCESSING: (
        "Order Processing",
        "Your order {order_number} is now being processed.",
    ),
    Order.OrderStatus.PACKED: (
        "Order Packed",
        "Your order {order_number} has been packed and is ready for dispatch.",
    ),
    Order.OrderStatus.SHIPPED: (
        "Order Shipped",
        "Your order {order_number} has been shipped.",
    ),
    Order.OrderStatus.OUT_FOR_DELIVERY: (
        "Out for Delivery",
        "Your order {order_number} is out for delivery today.",
    ),
    Order.OrderStatus.DELIVERED: (
        "Order Delivered",
        "Your order {order_number} has been delivered. Thank you for shopping with CrazyDeal!",
    ),
    Order.OrderStatus.CANCELLED: (
        "Order Cancelled",
        "Your order {order_number} has been cancelled.",
    ),
    Order.OrderStatus.RETURN_REQUESTED: (
        "Return Requested",
        "Your return request for order {order_number} has been submitted.",
    ),
    Order.OrderStatus.RETURN_APPROVED: (
        "Return Approved",
        "Your return request for order {order_number} has been approved.",
    ),
    Order.OrderStatus.RETURNED: (
        "Order Returned",
        "Your order {order_number} return has been completed.",
    ),
    Order.OrderStatus.REFUNDED: (
        "Order Refunded",
        "Refund for order {order_number} has been processed.",
    ),
}


def notify_order_status_change(
    *, order: Order, new_status: str, notes: str = "", extra_message: str = ""
) -> None:
    """Create an in-app Notification for customer-facing order status updates."""
    copy = _STATUS_NOTIFICATION_COPY.get(new_status)
    if not copy:
        return
    title, template = copy
    message = template.format(order_number=order.order_number)
    if extra_message:
        message = f"{message} {extra_message}"
    elif notes:
        message = f"{message} Note: {notes}"
    Notification.objects.create(
        user=order.user,
        channel=Notification.Channel.IN_APP,
        event_type=f"order.{new_status}",
        title=title,
        message=message,
        metadata={"order_number": order.order_number, "status": new_status},
    )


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
    payment_method: str = Order.PaymentMethod.CASHFREE,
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
        payment_method=payment_method,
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
        divisor = Decimal("100") + gst_rate
        line_tax = (
            quantize_money((line_sub * gst_rate) / divisor)
            if divisor > Decimal("0")
            else Decimal("0.00")
        )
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
            line_total=line_sub,
        )

    if cart.coupon:
        Coupon.objects.filter(pk=cart.coupon_id).update(used_count=F("used_count") + 1)

    cart.is_active = False
    cart.save(update_fields=["is_active", "updated_at"])

    record_order_status_history(
        order=order,
        previous_status="",
        new_status=Order.OrderStatus.PENDING,
        actor=user,
        updated_by_label="Customer",
        notes="Order placed",
    )

    Notification.objects.create(
        user=user,
        channel=Notification.Channel.IN_APP,
        event_type="order.created",
        title="Order Placed",
        message=f"Order {order.order_number} placed. Complete payment to confirm.",
        metadata={"order_number": order.order_number},
    )
    return order


class _DirectLineItem:
    def __init__(self, variant: ProductVariant, quantity: int):
        self.variant = variant
        self.quantity = quantity


def preview_buy_now(
    *,
    variant_id,
    quantity: int,
    coupon_code: str = "",
    shipping_state: str = "",
    delivery_type: str = "normal",
) -> dict:
    """Compute server-side Buy Now item summary and GST-inclusive totals without modifying Cart."""
    if quantity < 1:
        raise ValidationError("Quantity must be at least 1.")

    variant = (
        ProductVariant.objects.select_related("product__category", "inventory")
        .filter(pk=variant_id, is_active=True, product__status=Product.Status.ACTIVE)
        .first()
    )
    if not variant:
        raise ValidationError("Selected product option is unavailable.")

    inv = getattr(variant, "inventory", None)
    available = inv.available_quantity if inv else 0
    if available < quantity:
        raise ValidationError(f"Only {available} unit(s) available in stock.")

    coupon = None
    if coupon_code.strip():
        coupon = Coupon.objects.filter(code__iexact=coupon_code.strip()).first()
        if not coupon:
            raise ValidationError("Invalid coupon code.")

    line_item = _DirectLineItem(variant=variant, quantity=quantity)
    totals = calculate_pricing_totals(
        [line_item],
        coupon=coupon,
        shipping_state=shipping_state,
        delivery_type=delivery_type,
    )
    if totals.get("coupon_error"):
        raise ValidationError(totals["coupon_error"])

    unit_price = variant.effective_price
    return {
        "item": {
            "variant_id": str(variant.id),
            "product_id": str(variant.product_id),
            "product_name": variant.product.name,
            "product_slug": variant.product.slug,
            "variant_name": variant.name,
            "unit_price": str(unit_price),
            "quantity": quantity,
            "available_quantity": available,
            "line_subtotal": str(quantize_money(unit_price * quantity)),
        },
        "summary": totals,
    }


@transaction.atomic
def create_buy_now_order(
    *,
    user,
    variant_id,
    quantity: int,
    shipping_address: dict,
    billing_address: dict,
    customer_note: str = "",
    coupon_code: str = "",
    delivery_type: str = "normal",
    payment_method: str = Order.PaymentMethod.CASHFREE,
) -> Order:
    """Atomically create an Order for a single Buy Now item while preserving the user's Cart."""
    preview = preview_buy_now(
        variant_id=variant_id,
        quantity=quantity,
        coupon_code=coupon_code,
        shipping_state=shipping_address.get("state", ""),
        delivery_type=delivery_type,
    )
    variant = ProductVariant.objects.select_related("product").get(pk=variant_id)
    totals = preview["summary"]
    coupon = (
        Coupon.objects.filter(code__iexact=coupon_code.strip()).first()
        if coupon_code.strip()
        else None
    )

    order_number = _generate_order_number()
    reserve_stock_for_items(items=[(variant.id, quantity)], reference_id=order_number, actor=user)

    order = Order.objects.create(
        order_number=order_number,
        user=user,
        status=Order.OrderStatus.PENDING,
        payment_method=payment_method,
        payment_status=Order.PaymentStatus.PENDING,
        coupon=coupon,
        coupon_code_snapshot=coupon.code if coupon else "",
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

    unit_price = variant.effective_price
    line_sub = quantize_money(unit_price * quantity)
    gst_rate = variant.product.gst_rate
    divisor = Decimal("100") + gst_rate
    line_tax = (
        quantize_money((line_sub * gst_rate) / divisor)
        if divisor > Decimal("0")
        else Decimal("0.00")
    )
    OrderItem.objects.create(
        order=order,
        variant=variant,
        product_name_snapshot=variant.product.name,
        variant_name_snapshot=variant.name,
        sku_snapshot=variant.sku,
        hsn_snapshot=variant.product.hsn_code,
        gst_rate_snapshot=gst_rate,
        unit_price=unit_price,
        quantity=quantity,
        tax_amount=line_tax,
        line_total=line_sub,
    )

    if coupon:
        Coupon.objects.filter(pk=coupon.pk).update(used_count=F("used_count") + 1)

    record_order_status_history(
        order=order,
        previous_status="",
        new_status=Order.OrderStatus.PENDING,
        actor=user,
        updated_by_label="Customer",
        notes="Order placed (Buy Now)",
    )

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
def cancel_order(
    *,
    order: Order,
    reason: str,
    actor,
    updated_by_label: str | None = None,
    allow_shipped: bool = False,
) -> Order:
    """Cancel an eligible order and release/restore stock atomically."""
    order = Order.objects.select_for_update().get(pk=order.pk)
    if order.status == Order.OrderStatus.CANCELLED:
        return order

    cancellable = {
        Order.OrderStatus.PENDING,
        Order.OrderStatus.CONFIRMED,
        Order.OrderStatus.PROCESSING,
    }
    if allow_shipped:
        cancellable |= {
            Order.OrderStatus.PACKED,
            Order.OrderStatus.SHIPPED,
            Order.OrderStatus.OUT_FOR_DELIVERY,
        }
    if order.status not in cancellable:
        raise ValidationError(f"Order in status '{order.status}' cannot be cancelled.")

    old_status = order.status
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

    if order.payment_status == Order.PaymentStatus.PAID:
        from apps.payments.services import create_refund_request_for_order

        create_refund_request_for_order(
            order=order,
            request_type="cancellation",
            reason=reason,
        )

    label = updated_by_label or (
        "Customer" if actor and actor.id == order.user_id else "System"
    )
    record_order_status_history(
        order=order,
        previous_status=old_status,
        new_status=Order.OrderStatus.CANCELLED,
        actor=actor,
        updated_by_label=label,
        notes=reason,
    )
    notify_order_status_change(
        order=order,
        new_status=Order.OrderStatus.CANCELLED,
        notes=reason,
    )
    return order


@transaction.atomic
def request_order_return(*, order: Order, reason: str, actor) -> Order:
    """Mark a delivered order as return_requested for admin review."""
    order = Order.objects.select_for_update().get(pk=order.pk)
    if order.status != Order.OrderStatus.DELIVERED:
        raise ValidationError("Only delivered orders are eligible for return/replacement.")

    old_status = order.status
    order.status = Order.OrderStatus.RETURN_REQUESTED
    order.cancellation_reason = reason
    order.save(update_fields=["status", "cancellation_reason", "updated_at"])

    if order.payment_status == Order.PaymentStatus.PAID:
        from apps.payments.services import create_refund_request_for_order

        create_refund_request_for_order(
            order=order,
            request_type="return_request",
            reason=reason,
        )

    record_order_status_history(
        order=order,
        previous_status=old_status,
        new_status=Order.OrderStatus.RETURN_REQUESTED,
        actor=actor,
        updated_by_label="Customer",
        notes=reason,
    )
    notify_order_status_change(
        order=order,
        new_status=Order.OrderStatus.RETURN_REQUESTED,
        notes=reason,
    )
    return order


@transaction.atomic
def transition_order_status(
    *,
    order: Order,
    new_status: str,
    actor=None,
    updated_by_label: str = "System",
    notes: str = "",
    request=None,
    shipping_data: dict | None = None,
) -> Order:
    """Validate and apply an order status transition with immutable history and notifications."""
    if new_status not in dict(Order.OrderStatus.choices):
        raise ValidationError(f"Invalid order status '{new_status}'.")

    order = Order.objects.select_for_update().get(pk=order.pk)
    old_status = order.status

    if old_status == new_status:
        return order

    is_cod = "[Payment: Cash on Delivery]" in (order.customer_note or "")
    if (
        old_status == Order.OrderStatus.PENDING
        and new_status != Order.OrderStatus.CANCELLED
        and order.payment_status != Order.PaymentStatus.PAID
        and not is_cod
    ):
        raise ValidationError(
            "Cannot confirm or process an order before Cashfree payment is verified."
        )

    allowed = ALLOWED_ORDER_TRANSITIONS.get(old_status, set())
    if new_status not in allowed:
        raise ValidationError(
            f"Cannot transition order from '{old_status}' to '{new_status}'."
        )

    if new_status == Order.OrderStatus.CANCELLED:
        order = cancel_order(
            order=order,
            reason=notes or "Cancelled",
            actor=actor,
            updated_by_label=updated_by_label,
            allow_shipped=True,
        )
        if request is not None:
            log_audit_event(
                actor=actor,
                action="order.status_updated",
                target_model="Order",
                target_id=str(order.id),
                changes={"from": old_status, "to": new_status, "notes": notes},
                request=request,
            )
        return order

    if new_status == Order.OrderStatus.RETURNED and old_status != Order.OrderStatus.RETURNED:
        items = list(order.items.values_list("variant_id", "quantity"))
        for variant_id, qty in items:
            adjust_stock(
                variant_id=variant_id,
                delta=qty,
                reason=StockMovement.Reason.RETURN,
                reference_id=order.order_number,
                note=f"Order returned: {notes}" if notes else "Order returned",
                actor=actor,
            )

    extra_msg = ""
    now = timezone.now()
    if new_status == Order.OrderStatus.SHIPPED and shipping_data:
        courier_name = str(shipping_data.get("courier_name", "")).strip()
        tracking_id = str(shipping_data.get("tracking_id", "")).strip()
        tracking_url = str(shipping_data.get("tracking_url", "")).strip()
        shipped_at = shipping_data.get("shipped_at") or now
        estimated_delivery_date = shipping_data.get("estimated_delivery_date") or None
        if courier_name and tracking_id:
            shipment, _ = Shipment.objects.update_or_create(
                order=order,
                defaults={
                    "courier_name": courier_name,
                    "tracking_id": tracking_id,
                    "tracking_url": tracking_url,
                    "status": Shipment.Status.SHIPPED,
                    "shipped_at": shipped_at,
                    "estimated_delivery_date": estimated_delivery_date,
                },
            )
            TrackingEvent.objects.create(
                shipment=shipment,
                status="Shipped",
                description=f"Dispatched via {courier_name} (AWB: {tracking_id})",
                event_time=now,
            )
            extra_msg = f"Courier: {courier_name}, Tracking ID: {tracking_id}."

    shipment = getattr(order, "shipment", None)
    if shipment:
        if new_status == Order.OrderStatus.OUT_FOR_DELIVERY:
            shipment.status = Shipment.Status.OUT_FOR_DELIVERY
            shipment.save(update_fields=["status", "updated_at"])
            TrackingEvent.objects.create(
                shipment=shipment,
                status="Out for Delivery",
                description=notes or "Shipment is out for delivery.",
                event_time=now,
            )
        elif new_status == Order.OrderStatus.DELIVERED:
            shipment.status = Shipment.Status.DELIVERED
            shipment.delivered_at = shipment.delivered_at or now
            shipment.save(update_fields=["status", "delivered_at", "updated_at"])
            TrackingEvent.objects.create(
                shipment=shipment,
                status="Delivered",
                description=notes or "Shipment delivered.",
                event_time=now,
            )

    order.status = new_status
    order.save(update_fields=["status", "updated_at"])

    record_order_status_history(
        order=order,
        previous_status=old_status,
        new_status=new_status,
        actor=actor,
        updated_by_label=updated_by_label,
        notes=notes,
    )
    notify_order_status_change(
        order=order,
        new_status=new_status,
        notes=notes,
        extra_message=extra_msg,
    )
    if request is not None:
        log_audit_event(
            actor=actor,
            action="order.status_updated",
            target_model="Order",
            target_id=str(order.id),
            changes={"from": old_status, "to": new_status, "notes": notes},
            request=request,
        )
    return order


@transaction.atomic
def mark_cod_order_paid(
    *,
    order: Order,
    actor,
    notes: str = "",
    request=None,
) -> Order:
    """Mark a Cash on Delivery order as PAID only after cash collection is confirmed."""
    order = Order.objects.select_for_update().get(pk=order.pk)
    is_cod = (
        order.payment_method == Order.PaymentMethod.COD
        or "[Payment: Cash on Delivery]" in (order.customer_note or "")
    )
    if not is_cod:
        raise ValidationError(
            "Only Cash on Delivery orders can be marked paid via cash collection."
        )
    if order.status == Order.OrderStatus.CANCELLED:
        raise ValidationError("Cancelled orders cannot be marked as paid.")
    if order.payment_status == Order.PaymentStatus.PAID:
        return order

    order.payment_status = Order.PaymentStatus.PAID
    order.save(update_fields=["payment_status", "updated_at"])

    actor_name = getattr(actor, "full_name", "") or getattr(actor, "email", "Admin")
    record_order_status_history(
        order=order,
        previous_status=order.status,
        new_status=order.status,
        actor=actor,
        updated_by_label=f"Admin ({actor_name})",
        notes=notes or "Cash on Delivery payment collected",
    )
    Notification.objects.create(
        user=order.user,
        channel=Notification.Channel.IN_APP,
        event_type="payment.cod_collected",
        title="COD Payment Collected",
        message=f"Payment of {order.grand_total} collected for COD Order {order.order_number}.",
        metadata={"order_number": order.order_number},
    )
    if request is not None:
        log_audit_event(
            actor=actor,
            action="order.cod_paid",
            target_model="Order",
            target_id=str(order.id),
            changes={"payment_status": "paid", "notes": notes},
            request=request,
        )
    return order
