import base64
import hashlib
import hmac
import json
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.categories.models import Category
from apps.coupons.models import Coupon
from apps.customers.models import Address
from apps.inventory.models import Inventory
from apps.orders.models import Order
from apps.payments.models import Payment
from apps.products.models import Product, ProductVariant


def _sign_cashfree_webhook(secret: str, timestamp: str, raw_body: bytes) -> str:
    digest = hmac.new(
        secret.encode("utf-8"), timestamp.encode("utf-8") + raw_body, hashlib.sha256
    ).digest()
    return base64.b64encode(digest).decode("utf-8")


@pytest.mark.django_db
@override_settings(CASHFREE_WEBHOOK_SECRET="test_webhook_secret_123")
def test_cart_checkout_cashfree_webhook_and_stock_commit():
    user = User.objects.create_user(
        email="checkout@krazydeal.in", password="Password!123", full_name="Buyer One"
    )
    addr = Address.objects.create(
        user=user,
        full_name="Buyer One",
        phone="9876543210",
        address_line_1="100 Church St",
        city="Bengaluru",
        state="Karnataka",
        pincode="560001",
    )
    cat = Category.objects.create(name="Audio", slug="audio")
    prod = Product.objects.create(
        category=cat,
        name="Studio Headphones",
        slug="studio-headphones",
        gst_rate=Decimal("18.00"),
        status=Product.Status.ACTIVE,
    )
    variant = ProductVariant.objects.create(
        product=prod, sku="SH-001", name="Black", selling_price=Decimal("1000.00")
    )
    inv = Inventory.objects.create(variant=variant, quantity_on_hand=10)
    Coupon.objects.create(
        code="SAVE10",
        discount_type=Coupon.DiscountType.PERCENTAGE,
        discount_value=Decimal("10.00"),
        valid_from=timezone.now() - timedelta(days=1),
        valid_to=timezone.now() + timedelta(days=5),
        is_active=True,
    )

    client = APIClient()
    client.force_authenticate(user=user)

    # Add 2 items to cart
    add_res = client.post(
        reverse("cart-add-item"), {"variant_id": str(variant.id), "quantity": 2}, format="json"
    )
    assert add_res.status_code == 201
    assert add_res.data["summary"]["subtotal"] == "2000.00"

    # Apply SAVE10 coupon -> subtotal 2000, discount 200, taxable 1800, 18% GST = 324, free shipping >= 499
    coup_res = client.post(reverse("cart-apply-coupon"), {"code": "SAVE10"}, format="json")
    assert coup_res.status_code == 200
    assert coup_res.data["summary"]["discount_total"] == "200.00"
    assert coup_res.data["summary"]["tax_total"] == "324.00"
    assert coup_res.data["summary"]["grand_total"] == "2124.00"

    # Checkout (mocking Cashfree HTTP call)
    with patch("apps.payments.cashfree.CashfreeClient.create_order") as mock_cf:
        mock_cf.return_value = {
            "order_id": "cf_KD_TEST_1",
            "payment_session_id": "session_abc123",
        }
        chk_res = client.post(
            reverse("checkout-create-order"),
            {"shipping_address_id": str(addr.id)},
            format="json",
        )
    assert chk_res.status_code == 201
    order_num = chk_res.data["order"]["order_number"]
    cf_order_id = chk_res.data["payment"]["cashfree_order_id"]

    inv.refresh_from_db()
    assert inv.quantity_on_hand == 10
    assert inv.reserved_quantity == 2
    assert inv.available_quantity == 8

    # Invalid webhook signature -> 401
    anon_client = APIClient()
    webhook_payload = {
        "type": "PAYMENT_SUCCESS_WEBHOOK",
        "data": {
            "order": {"order_id": cf_order_id},
            "payment": {"cf_payment_id": "99887766", "payment_status": "SUCCESS", "payment_group": "upi"},
        },
    }
    raw_body = json.dumps(webhook_payload).encode("utf-8")
    bad_wh = anon_client.post(
        reverse("cashfree-webhook"),
        data=raw_body,
        content_type="application/json",
        HTTP_X_WEBHOOK_TIMESTAMP="1700000000",
        HTTP_X_WEBHOOK_SIGNATURE="invalid_sig",
    )
    assert bad_wh.status_code == 401

    # Valid webhook -> confirms order & commits stock
    sig = _sign_cashfree_webhook("test_webhook_secret_123", "1700000000", raw_body)
    ok_wh = anon_client.post(
        reverse("cashfree-webhook"),
        data=raw_body,
        content_type="application/json",
        HTTP_X_WEBHOOK_TIMESTAMP="1700000000",
        HTTP_X_WEBHOOK_SIGNATURE=sig,
    )
    assert ok_wh.status_code == 200

    # Duplicate webhook is idempotent (stock not double-deducted)
    dup_wh = anon_client.post(
        reverse("cashfree-webhook"),
        data=raw_body,
        content_type="application/json",
        HTTP_X_WEBHOOK_TIMESTAMP="1700000000",
        HTTP_X_WEBHOOK_SIGNATURE=sig,
    )
    assert dup_wh.status_code == 200

    inv.refresh_from_db()
    order = Order.objects.get(order_number=order_num)
    payment = Payment.objects.get(cashfree_order_id=cf_order_id)
    assert order.status == Order.OrderStatus.CONFIRMED
    assert order.payment_status == Order.PaymentStatus.PAID
    assert payment.status == Payment.Status.SUCCESS
    assert inv.quantity_on_hand == 8
    assert inv.reserved_quantity == 0

    # Customer cancellation restores stock
    cancel_res = client.post(
        reverse("order-cancel", args=[order_num]), {"reason": "Changed mind"}, format="json"
    )
    assert cancel_res.status_code == 200
    inv.refresh_from_db()
    assert inv.quantity_on_hand == 10
