from decimal import ROUND_HALF_UP, Decimal

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.coupons.models import Coupon


def quantize_money(amount: Decimal) -> Decimal:
    return amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def validate_and_calculate_coupon_discount(
    *, coupon: Coupon, cart_items, subtotal: Decimal
) -> Decimal:
    """Validate coupon eligibility and compute Decimal discount."""
    now = timezone.now()
    if not coupon.is_active:
        raise ValidationError("This coupon is inactive.")
    if coupon.valid_from > now or coupon.valid_to < now:
        raise ValidationError("This coupon has expired or is not yet active.")
    if coupon.usage_limit is not None and coupon.used_count >= coupon.usage_limit:
        raise ValidationError("This coupon has reached its usage limit.")
    if subtotal < coupon.min_order_value:
        raise ValidationError(
            f"Minimum order value of ₹{coupon.min_order_value} required for this coupon."
        )

    applicable_products = set(coupon.applicable_products.values_list("id", flat=True))
    applicable_categories = set(coupon.applicable_categories.values_list("id", flat=True))

    if applicable_products or applicable_categories:
        eligible_subtotal = Decimal("0.00")
        for item in cart_items:
            prod = item.variant.product
            if prod.id in applicable_products or prod.category_id in applicable_categories:
                eligible_subtotal += item.variant.effective_price * item.quantity
        if eligible_subtotal <= Decimal("0.00"):
            raise ValidationError("This coupon is not applicable to items in your cart.")
    else:
        eligible_subtotal = subtotal

    if coupon.discount_type == Coupon.DiscountType.PERCENTAGE:
        discount = (eligible_subtotal * coupon.discount_value) / Decimal("100")
    else:
        discount = coupon.discount_value

    if coupon.max_discount is not None:
        discount = min(discount, coupon.max_discount)

    return quantize_money(min(discount, eligible_subtotal))
