from decimal import Decimal

from apps.core.models import WebsiteSettings
from apps.coupons.services import quantize_money, validate_and_calculate_coupon_discount


def calculate_cart_totals(
    cart, *, shipping_state: str = "", delivery_type: str = "normal"
) -> dict:
    """Compute Decimal subtotal, coupon discount, GST breakdown, shipping, and grand total."""
    items = list(cart.items.select_related("variant__product__category", "variant__inventory").all())
    subtotal = Decimal("0.00")
    raw_tax_by_item = []

    for item in items:
        unit_price = item.variant.effective_price
        line_sub = quantize_money(unit_price * item.quantity)
        subtotal += line_sub
        raw_tax_by_item.append((item, line_sub))

    discount_total = Decimal("0.00")
    coupon_error = None
    if cart.coupon and items:
        try:
            discount_total = validate_and_calculate_coupon_discount(
                coupon=cart.coupon, cart_items=items, subtotal=subtotal
            )
        except Exception as exc:
            coupon_error = str(exc)

    # Calculate GST proportionally after discount
    tax_total = Decimal("0.00")
    if subtotal > Decimal("0.00"):
        discount_ratio = (subtotal - discount_total) / subtotal
        for item, line_sub in raw_tax_by_item:
            taxable = line_sub * discount_ratio
            gst_rate = item.variant.product.gst_rate
            item_tax = quantize_money((taxable * gst_rate) / Decimal("100"))
            tax_total += item_tax

    # Intra-state (Karnataka default warehouse) -> CGST + SGST; Inter-state -> IGST
    is_intra_state = shipping_state.strip().lower() in ("", "karnataka")
    if is_intra_state:
        cgst_total = quantize_money(tax_total / Decimal("2"))
        sgst_total = quantize_money(tax_total - cgst_total)
        igst_total = Decimal("0.00")
    else:
        cgst_total = Decimal("0.00")
        sgst_total = Decimal("0.00")
        igst_total = tax_total

    settings_obj = WebsiteSettings.objects.filter(is_active=True).first()
    default_shipping = settings_obj.default_shipping_fee if settings_obj else Decimal("49.00")
    free_threshold = settings_obj.free_shipping_threshold if settings_obj else Decimal("499.00")

    net_merchandise = subtotal - discount_total
    normal_available = all(item.variant.product.allow_normal_delivery for item in items) if items else True
    express_available = all(item.variant.product.allow_express_delivery for item in items) if items else False
    express_fee = (
        max((item.variant.product.express_delivery_fee for item in items), default=Decimal("0.00"))
        if express_available
        else Decimal("0.00")
    )

    selected_delivery = "express" if (
        (delivery_type == "express" and express_available)
        or (not normal_available and express_available)
    ) else "normal"

    if not items:
        shipping_fee = Decimal("0.00")
    elif selected_delivery == "express":
        shipping_fee = express_fee
    elif net_merchandise >= free_threshold:
        shipping_fee = Decimal("0.00")
    else:
        shipping_fee = default_shipping

    grand_total = quantize_money(net_merchandise + tax_total + shipping_fee)

    return {
        "subtotal": str(quantize_money(subtotal)),
        "discount_total": str(quantize_money(discount_total)),
        "cgst_total": str(cgst_total),
        "sgst_total": str(sgst_total),
        "igst_total": str(igst_total),
        "tax_total": str(quantize_money(tax_total)),
        "shipping_fee": str(quantize_money(shipping_fee)),
        "grand_total": str(grand_total),
        "coupon_code": cart.coupon.code if cart.coupon else None,
        "coupon_error": coupon_error,
        "delivery_options": {
            "normal_available": normal_available,
            "express_available": express_available,
            "express_fee": str(quantize_money(express_fee)),
            "normal_fee": str(
                Decimal("0.00") if (not items or net_merchandise >= free_threshold) else quantize_money(default_shipping)
            ),
            "selected_delivery_type": selected_delivery,
        },
    }
