import base64
import hashlib
import hmac
import json
import time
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

    # Apply SAVE10 coupon -> subtotal 2000, discount 200, GST-inclusive total = 1800, internal tax = 274.58
    coup_res = client.post(reverse("cart-apply-coupon"), {"code": "SAVE10"}, format="json")
    assert coup_res.status_code == 200
    assert coup_res.data["summary"]["discount_total"] == "200.00"
    assert coup_res.data["summary"]["tax_total"] == "274.58"
    assert coup_res.data["summary"]["grand_total"] == "1800.00"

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
    now_ts = str(int(time.time()))
    sig = _sign_cashfree_webhook("test_webhook_secret_123", now_ts, raw_body)
    ok_wh = anon_client.post(
        reverse("cashfree-webhook"),
        data=raw_body,
        content_type="application/json",
        HTTP_X_WEBHOOK_TIMESTAMP=now_ts,
        HTTP_X_WEBHOOK_SIGNATURE=sig,
    )
    assert ok_wh.status_code == 200

    # Duplicate webhook is idempotent (stock not double-deducted)
    dup_wh = anon_client.post(
        reverse("cashfree-webhook"),
        data=raw_body,
        content_type="application/json",
        HTTP_X_WEBHOOK_TIMESTAMP=now_ts,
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


@pytest.mark.django_db
def test_buy_now_direct_checkout_preserves_cart_and_gst_inclusive():
    user = User.objects.create_user(
        email="buynow@krazydeal.in", password="Password!123", full_name="BuyNow User"
    )
    addr = Address.objects.create(
        user=user,
        full_name="BuyNow User",
        phone="9876543210",
        address_line_1="10 MG Road",
        city="Bengaluru",
        state="Karnataka",
        pincode="560001",
    )
    cat = Category.objects.create(name="Watches", slug="watches")
    cart_prod = Product.objects.create(
        category=cat, name="Cart Watch", slug="cart-watch", gst_rate=Decimal("18.00"), status=Product.Status.ACTIVE
    )
    cart_var = ProductVariant.objects.create(
        product=cart_prod, sku="CW-1", name="Standard", selling_price=Decimal("800.00")
    )
    Inventory.objects.create(variant=cart_var, quantity_on_hand=5)

    buy_prod = Product.objects.create(
        category=cat, name="Direct Watch", slug="direct-watch", gst_rate=Decimal("18.00"), status=Product.Status.ACTIVE
    )
    buy_var = ProductVariant.objects.create(
        product=buy_prod, sku="DW-1", name="Standard", selling_price=Decimal("1250.00")
    )
    buy_inv = Inventory.objects.create(variant=buy_var, quantity_on_hand=5)

    client = APIClient()
    client.force_authenticate(user=user)

    # User already has Cart Watch in their cart
    assert client.post(reverse("cart-add-item"), {"variant_id": str(cart_var.id), "quantity": 1}, format="json").status_code == 201

    # Preview Buy Now for Direct Watch (₹1,250 GST-inclusive, free shipping >= 499)
    prev_res = client.post(
        reverse("checkout-buy-now-preview"),
        {"variant_id": str(buy_var.id), "quantity": 1},
        format="json",
    )
    assert prev_res.status_code == 200
    assert prev_res.data["summary"]["subtotal"] == "1250.00"
    assert prev_res.data["summary"]["grand_total"] == "1250.00"

    # Place Buy Now order (COD) -> creates order for Direct Watch ONLY and leaves Cart Watch in Cart
    order_res = client.post(
        reverse("checkout-buy-now-create-order"),
        {
            "variant_id": str(buy_var.id),
            "quantity": 1,
            "shipping_address_id": str(addr.id),
            "payment_method": "cod",
        },
        format="json",
    )
    assert order_res.status_code == 201
    assert order_res.data["order"]["grand_total"] == "1250.00"
    assert len(order_res.data["order"]["items"]) == 1
    assert order_res.data["order"]["items"][0]["sku_snapshot"] == "DW-1"

    # Cart still contains Cart Watch untouched
    cart_res = client.get(reverse("cart-detail"))
    assert cart_res.status_code == 200
    assert len(cart_res.data["items"]) == 1
    assert cart_res.data["items"][0]["variant_id"] == str(cart_var.id)

    buy_inv.refresh_from_db()
    assert buy_inv.quantity_on_hand == 4


@pytest.mark.django_db
def test_end_to_end_order_lifecycle_cashfree_admin_shipping_history_and_rbac(settings):
    settings.CASHFREE_WEBHOOK_SECRET = "test-webhook-secret"
    settings.SHIPROCKET_WEBHOOK_TOKEN = "sr-secret-token"

    from apps.accounts.models import AdminProfile, Role
    from apps.notifications.models import Notification
    from apps.orders.models import OrderStatusHistory
    from apps.shipping.models import Shipment

    # 1. Setup admin, customer A, customer B, product
    admin_user = User.objects.create_user(
        email="orderadmin@krazydeal.in",
        password="Password!123",
        full_name="Order Admin",
        user_type=User.UserType.ADMIN,
        is_staff=True,
    )
    role = Role.objects.create(
        name="OrderManager",
        slug="order-manager",
        description="Manage orders",
        permissions=["orders.view", "orders.manage"],
    )
    AdminProfile.objects.create(user=admin_user, role=role)

    customer = User.objects.create_user(
        email="e2ecust@krazydeal.in",
        password="Password!123",
        full_name="E2E Customer",
        phone="9876543211",
    )
    other_customer = User.objects.create_user(
        email="other@krazydeal.in",
        password="Password!123",
        full_name="Other Customer",
    )
    addr = Address.objects.create(
        user=customer,
        full_name="E2E Customer",
        phone="9876543211",
        address_line_1="42 Residency Road",
        city="Bengaluru",
        state="Karnataka",
        pincode="560025",
    )
    cat = Category.objects.create(name="Gadgets", slug="gadgets")
    prod = Product.objects.create(
        category=cat, name="Smart Speaker", slug="smart-speaker", gst_rate=Decimal("18.00"), status=Product.Status.ACTIVE
    )
    var = ProductVariant.objects.create(
        product=prod, sku="SS-1", name="Black", selling_price=Decimal("1500.00")
    )
    inv = Inventory.objects.create(variant=var, quantity_on_hand=10)

    cust_client = APIClient()
    cust_client.force_authenticate(user=customer)
    other_client = APIClient()
    other_client.force_authenticate(user=other_customer)
    admin_client = APIClient()
    admin_client.force_authenticate(user=admin_user)

    # Customer places order via Cashfree
    assert cust_client.post(
        reverse("cart-add-item"), {"variant_id": str(var.id), "quantity": 1}, format="json"
    ).status_code == 201

    with patch("apps.payments.services.CashfreeClient.create_order") as mock_cf:
        mock_cf.return_value = {"payment_session_id": "sess_e2e_1"}
        create_res = cust_client.post(
            reverse("checkout-create-order"),
            {"shipping_address_id": str(addr.id), "payment_method": "cashfree"},
            format="json",
        )
    assert create_res.status_code == 201
    order_id = create_res.data["order"]["id"]
    order_num = create_res.data["order"]["order_number"]
    cf_order_id = create_res.data["payment"]["cashfree_order_id"]

    # Unpaid pending Cashfree order must NOT appear in Admin Orders & Shipping
    admin_list = admin_client.get(reverse("admin-order-list"), {"search": "9876543211"})
    assert admin_list.status_code == 200
    assert len(admin_list.data["results"]) == 0

    # Admin cannot manually confirm an unpaid Cashfree order; invoice is also blocked
    assert admin_client.patch(
        reverse("admin-order-status", args=[order_id]), {"status": "confirmed"}, format="json"
    ).status_code == 400
    assert cust_client.get(reverse("order-invoice", args=[order_num])).status_code == 400

    # Security: Other customer cannot access or cancel; non-admin cannot update status
    assert other_client.get(reverse("order-detail", args=[order_num])).status_code == 404
    assert cust_client.patch(
        reverse("admin-order-status", args=[order_id]), {"status": "processing"}, format="json"
    ).status_code == 403

    # 2. Cashfree verified webhook confirms payment -> Payment Confirmed
    webhook_payload = {
        "type": "PAYMENT_SUCCESS_WEBHOOK",
        "event_id": "evt_e2e_paid_1",
        "data": {
            "order": {"order_id": cf_order_id, "order_amount": 1500.00, "order_currency": "INR"},
            "payment": {"cf_payment_id": "cf_pay_e2e_1", "payment_status": "SUCCESS", "payment_amount": 1500.00, "payment_currency": "INR", "payment_group": "upi"},
        },
    }
    raw = json.dumps(webhook_payload).encode("utf-8")
    ts = str(int(time.time()))
    sig = _sign_cashfree_webhook(settings.CASHFREE_WEBHOOK_SECRET, ts, raw)
    wh_res = APIClient().post(
        reverse("cashfree-webhook"),
        data=raw,
        content_type="application/json",
        HTTP_X_WEBHOOK_SIGNATURE=sig,
        HTTP_X_WEBHOOK_TIMESTAMP=ts,
    )
    assert wh_res.status_code == 200
    assert wh_res.data["status"] == "processed"

    # Duplicate webhook is idempotently ignored
    wh_dup = APIClient().post(
        reverse("cashfree-webhook"),
        data=raw,
        content_type="application/json",
        HTTP_X_WEBHOOK_SIGNATURE=sig,
        HTTP_X_WEBHOOK_TIMESTAMP=ts,
    )
    assert wh_dup.status_code == 200
    assert wh_dup.data["status"] == "duplicate"

    # Customer sees Payment Confirmed AND order now appears in Admin Orders & Shipping
    my_orders = cust_client.get(reverse("order-list")).data["results"]
    assert my_orders[0]["status"] == "confirmed"
    assert my_orders[0]["payment_status"] == "paid"

    admin_list_after = admin_client.get(reverse("admin-order-list"), {"search": "9876543211"})
    assert admin_list_after.status_code == 200
    assert len(admin_list_after.data["results"]) == 1
    assert admin_list_after.data["results"][0]["order_number"] == order_num
    assert admin_list_after.data["results"][0]["status"] == "confirmed"
    assert admin_list_after.data["results"][0]["payment_status"] == "paid"

    # 3 & 4. Admin updates status: processing -> packed
    res_proc = admin_client.patch(
        reverse("admin-order-status", args=[order_id]),
        {"status": "processing", "notes": "Picked in warehouse"},
        format="json",
    )
    assert res_proc.status_code == 200
    assert res_proc.data["status"] == "processing"

    res_pack = admin_client.patch(
        reverse("admin-order-status", args=[order_id]),
        {"status": "packed", "notes": "Bubble wrapped"},
        format="json",
    )
    assert res_pack.status_code == 200
    assert res_pack.data["status"] == "packed"

    # 5. Admin adds courier/tracking & marks Shipped
    ship_res = admin_client.post(
        reverse("admin-create-shipment", args=[order_id]),
        {
            "courier_name": "Delhivery",
            "tracking_id": "DLV998877",
            "tracking_url": "https://www.delhivery.com/track/DLV998877",
            "estimated_delivery_date": "2026-12-25",
        },
        format="json",
    )
    assert ship_res.status_code == 201
    my_ord = cust_client.get(reverse("order-detail", args=[order_num])).data
    assert my_ord["status"] == "shipped"
    assert my_ord["shipment_info"]["tracking_id"] == "DLV998877"
    assert str(my_ord["shipment_info"]["estimated_delivery_date"]) == "2026-12-25"

    # 6. Shiprocket webhook moves order to Out for Delivery (and deduplicates)
    sr_payload = {
        "event_id": "sr_evt_ofd_1",
        "awb": "DLV998877",
        "current_status": "OUT FOR DELIVERY",
        "current_location": "Bengaluru Hub",
    }
    sr_res = APIClient().post(
        reverse("shiprocket-webhook"),
        sr_payload,
        format="json",
        HTTP_X_API_KEY="sr-secret-token",
    )
    assert sr_res.status_code == 200
    assert sr_res.data["status"] == "processed"
    assert APIClient().post(
        reverse("shiprocket-webhook"),
        sr_payload,
        format="json",
        HTTP_X_API_KEY="sr-secret-token",
    ).data["status"] == "duplicate"

    my_ord = cust_client.get(reverse("order-detail", args=[order_num])).data
    assert my_ord["status"] == "out_for_delivery"

    # 7. Admin marks Delivered
    deliv_res = admin_client.patch(
        reverse("admin-order-status", args=[order_id]),
        {"status": "delivered", "notes": "Signed by customer"},
        format="json",
    )
    assert deliv_res.status_code == 200
    assert deliv_res.data["status"] == "delivered"
    shipment = Shipment.objects.get(order_id=order_id)
    assert shipment.status == Shipment.Status.DELIVERED
    assert shipment.delivered_at is not None

    # Invalid transition guard: delivered -> pending is blocked
    bad_res = admin_client.patch(
        reverse("admin-order-status", args=[order_id]),
        {"status": "pending"},
        format="json",
    )
    assert bad_res.status_code == 400

    # Return flow: Customer requests return -> Admin approves -> Returned -> Refunded
    ret_req = cust_client.post(
        reverse("order-return", args=[order_num]),
        {"reason": "Damaged box"},
        format="json",
    )
    assert ret_req.status_code == 200
    assert ret_req.data["status"] == "return_requested"

    assert admin_client.patch(
        reverse("admin-order-status", args=[order_id]), {"status": "return_approved"}, format="json"
    ).status_code == 200
    assert admin_client.patch(
        reverse("admin-order-status", args=[order_id]), {"status": "returned"}, format="json"
    ).status_code == 200
    inv.refresh_from_db()
    assert inv.quantity_on_hand == 10  # Restored on returned

    assert admin_client.patch(
        reverse("admin-order-status", args=[order_id]), {"status": "refunded"}, format="json"
    ).status_code == 200

    # Immutable history preserved all transitions chronologically
    history = list(OrderStatusHistory.objects.filter(order_id=order_id).values_list("new_status", flat=True))
    assert history == [
        "pending",
        "confirmed",
        "processing",
        "packed",
        "shipped",
        "out_for_delivery",
        "delivered",
        "return_requested",
        "return_approved",
        "returned",
        "refunded",
    ]

    # Notifications were generated for customer
    notif_events = set(Notification.objects.filter(user=customer).values_list("event_type", flat=True))
    assert {"payment.success", "order.processing", "order.packed", "order.shipped", "order.out_for_delivery", "order.delivered"}.issubset(notif_events)

    # Admin Summary counts work
    summary_res = admin_client.get(reverse("admin-order-summary"))
    assert summary_res.status_code == 200
    assert summary_res.data["total"] >= 1
    assert summary_res.data["by_status"]["refunded"] >= 1


@pytest.mark.django_db
def test_cod_stays_payment_pending_and_failed_payment_cancels_order(settings):
    settings.CASHFREE_WEBHOOK_SECRET = "test-webhook-secret"
    customer = User.objects.create_user(
        email="codcust@krazydeal.in", password="Password!123", full_name="COD User"
    )
    addr = Address.objects.create(
        user=customer,
        full_name="COD User",
        phone="9876543212",
        address_line_1="12 Indiranagar",
        city="Bengaluru",
        state="Karnataka",
        pincode="560038",
    )
    cat = Category.objects.create(name="Audio", slug="audio")
    prod = Product.objects.create(
        category=cat, name="Earbuds", slug="earbuds", gst_rate=Decimal("18.00"), status=Product.Status.ACTIVE
    )
    var = ProductVariant.objects.create(
        product=prod, sku="EB-1", name="White", selling_price=Decimal("999.00")
    )
    inv = Inventory.objects.create(variant=var, quantity_on_hand=5)

    client = APIClient()
    client.force_authenticate(user=customer)

    # COD order -> confirmed, but payment_status MUST remain pending
    cod_res = client.post(
        reverse("checkout-buy-now-create-order"),
        {"variant_id": str(var.id), "quantity": 1, "shipping_address_id": str(addr.id), "payment_method": "cod"},
        format="json",
    )
    assert cod_res.status_code == 201
    assert cod_res.data["order"]["status"] == "confirmed"
    assert cod_res.data["order"]["payment_status"] == "pending"

    # Cashfree failed payment -> payment_status=failed, status=cancelled, stock released
    with patch("apps.payments.services.CashfreeClient.create_order") as mock_cf:
        mock_cf.return_value = {"payment_session_id": "sess_fail_1"}
        cf_res = client.post(
            reverse("checkout-buy-now-create-order"),
            {"variant_id": str(var.id), "quantity": 1, "shipping_address_id": str(addr.id), "payment_method": "cashfree"},
            format="json",
        )
    assert cf_res.status_code == 201
    cf_order_id = cf_res.data["payment"]["cashfree_order_id"]
    fail_payload = {
        "type": "PAYMENT_FAILED_WEBHOOK",
        "event_id": "evt_fail_1",
        "data": {
            "order": {"order_id": cf_order_id},
            "payment": {"payment_status": "FAILED"},
        },
    }
    raw = json.dumps(fail_payload).encode("utf-8")
    ts = str(int(time.time()))
    sig = _sign_cashfree_webhook(settings.CASHFREE_WEBHOOK_SECRET, ts, raw)
    assert APIClient().post(
        reverse("cashfree-webhook"),
        data=raw,
        content_type="application/json",
        HTTP_X_WEBHOOK_SIGNATURE=sig,
        HTTP_X_WEBHOOK_TIMESTAMP=ts,
    ).status_code == 200

    ord_detail = client.get(reverse("order-detail", args=[cf_res.data["order"]["order_number"]])).data
    assert ord_detail["status"] == "cancelled"
    assert ord_detail["payment_status"] == "failed"
    inv.refresh_from_db()
    assert inv.reserved_quantity == 0
    assert inv.quantity_on_hand == 4  # Only COD order committed 1 unit


@pytest.mark.django_db
def test_cashfree_pending_failed_retry_and_admin_visibility_guards(settings):
    settings.CASHFREE_WEBHOOK_SECRET = "test-webhook-secret"
    from apps.accounts.models import AdminProfile, Role

    admin_user = User.objects.create_user(
        email="payadmin@krazydeal.in",
        password="Password!123",
        full_name="Pay Admin",
        user_type=User.UserType.ADMIN,
        is_staff=True,
    )
    role = Role.objects.create(
        name="PayOrderMgr",
        slug="pay-order-mgr",
        permissions=["orders.view", "orders.manage"],
    )
    AdminProfile.objects.create(user=admin_user, role=role)

    customer = User.objects.create_user(
        email="paycust@krazydeal.in", password="Password!123", full_name="Pay Customer"
    )
    addr = Address.objects.create(
        user=customer,
        full_name="Pay Customer",
        phone="9876500001",
        address_line_1="100 MG Road",
        city="Bengaluru",
        state="Karnataka",
        pincode="560001",
    )
    cat = Category.objects.create(name="Peripherals", slug="peripherals")
    prod = Product.objects.create(
        category=cat, name="Mouse", slug="mouse", gst_rate=Decimal("18.00"), status=Product.Status.ACTIVE
    )
    var = ProductVariant.objects.create(
        product=prod, sku="MS-1", name="Black", selling_price=Decimal("799.00")
    )
    Inventory.objects.create(variant=var, quantity_on_hand=5)

    cust_client = APIClient()
    cust_client.force_authenticate(user=customer)
    admin_client = APIClient()
    admin_client.force_authenticate(user=admin_user)

    with patch("apps.payments.services.CashfreeClient.create_order") as mock_cf:
        mock_cf.return_value = {"payment_session_id": "sess_pend_1"}
        res = cust_client.post(
            reverse("checkout-buy-now-create-order"),
            {"variant_id": str(var.id), "quantity": 1, "shipping_address_id": str(addr.id), "payment_method": "cashfree"},
            format="json",
        )
    assert res.status_code == 201
    order_num = res.data["order"]["order_number"]
    cf_order_id = res.data["payment"]["cashfree_order_id"]

    # Pending payment verification -> stays pending, NOT visible in Admin Orders
    with patch("apps.payments.services.CashfreeClient.fetch_order_payments") as mock_fetch:
        mock_fetch.return_value = [{"payment_status": "PENDING"}]
        ver_pend = cust_client.post(
            reverse("cashfree-verify"), {"cashfree_order_id": cf_order_id}, format="json"
        )
    assert ver_pend.status_code == 200
    assert ver_pend.data["status"] == "pending"
    assert len(admin_client.get(reverse("admin-order-list"), {"search": order_num}).data["results"]) == 0

    # Declined payment verification -> failed/cancelled, NOT visible in Admin Orders, invoice blocked
    with patch("apps.payments.services.CashfreeClient.fetch_order_payments") as mock_fetch:
        mock_fetch.return_value = [{"payment_status": "DECLINED"}]
        ver_fail = cust_client.post(
            reverse("cashfree-verify"), {"cashfree_order_id": cf_order_id}, format="json"
        )
    assert ver_fail.status_code == 200
    assert ver_fail.data["status"] == "failed"
    assert len(admin_client.get(reverse("admin-order-list"), {"search": order_num}).data["results"]) == 0
    assert cust_client.get(reverse("order-invoice", args=[order_num])).status_code == 400

    # Retry payment -> creates new Cashfree session on SAME order, verify SUCCESS -> visible in Admin Orders
    with patch("apps.payments.services.CashfreeClient.create_order") as mock_cf:
        mock_cf.return_value = {"payment_session_id": "sess_retry_2"}
        retry_res = cust_client.post(
            reverse("cashfree-retry"), {"cashfree_order_id": cf_order_id}, format="json"
        )
    assert retry_res.status_code == 200
    new_cf_order_id = retry_res.data["cashfree_order_id"]

    with patch("apps.payments.services.CashfreeClient.fetch_order_payments") as mock_fetch:
        mock_fetch.return_value = [
            {
                "cf_payment_id": "cf_pay_retry_ok",
                "payment_status": "SUCCESS",
                "payment_amount": "799.00",
                "payment_currency": "INR",
                "payment_group": "card",
            }
        ]
        ver_ok = cust_client.post(
            reverse("cashfree-verify"), {"cashfree_order_id": new_cf_order_id}, format="json"
        )
    assert ver_ok.status_code == 200
    assert ver_ok.data["status"] == "success"

    assert Order.objects.filter(order_number=order_num).count() == 1
    admin_rows = admin_client.get(reverse("admin-order-list"), {"search": order_num}).data["results"]
    assert len(admin_rows) == 1
    assert admin_rows[0]["status"] == "confirmed"
    assert admin_rows[0]["payment_status"] == "paid"
    assert admin_rows[0]["payment_method"] == "cashfree"

    # COD order: payment_method="cod", payment_status="pending", status="confirmed", filterable by payment_method
    cod_res = cust_client.post(
        reverse("checkout-buy-now-create-order"),
        {"variant_id": str(var.id), "quantity": 1, "shipping_address_id": str(addr.id), "payment_method": "cod"},
        format="json",
    )
    assert cod_res.status_code == 201
    cod_id = cod_res.data["order"]["id"]
    assert cod_res.data["order"]["payment_method"] == "cod"
    assert cod_res.data["order"]["payment_status"] == "pending"
    assert cod_res.data["order"]["status"] == "confirmed"

    cod_filtered = admin_client.get(reverse("admin-order-list"), {"payment_method": "cod"}).data["results"]
    assert len(cod_filtered) == 1
    assert cod_filtered[0]["id"] == cod_id

    # Mark COD collected -> PAID; non-COD rejected with 400
    assert admin_client.post(
        reverse("admin-order-mark-cod-paid", args=[admin_rows[0]["id"]]), {}, format="json"
    ).status_code == 400
    cod_paid_res = admin_client.post(
        reverse("admin-order-mark-cod-paid", args=[cod_id]), {"notes": "Cash received"}, format="json"
    )
    assert cod_paid_res.status_code == 200
    assert cod_paid_res.data["payment_status"] == "paid"

    # Admin Invoice Preview: returns full details, COD label, no duplicate GSTInvoice, enforces RBAC
    from apps.orders.models import GSTInvoice

    assert cust_client.get(reverse("admin-order-invoice", args=[cod_id])).status_code == 403
    inv_res_1 = admin_client.get(reverse("admin-order-invoice", args=[cod_id]))
    inv_res_2 = admin_client.get(reverse("admin-order-invoice", args=[cod_id]))
    assert inv_res_1.status_code == 200
    assert inv_res_2.status_code == 200
    assert inv_res_1.data["invoice_number"] == inv_res_2.data["invoice_number"]
    assert GSTInvoice.objects.filter(order_id=cod_id).count() == 1
    assert inv_res_1.data["payment_method_label"] == "CASH ON DELIVERY (COD)"
    assert inv_res_1.data["payment_details"]["payment_gateway"] is None
    assert inv_res_1.data["payment_details"]["payment_status_label"] == "CASH COLLECTED"
    assert inv_res_1.data["payment_status"] == "paid"
    assert inv_res_1.data["customer"]["email"] == "paycust@krazydeal.in"
    assert inv_res_1.data["shipping_address"]["pincode"] == "560001"
    assert inv_res_1.data["items"][0]["sku"] == "MS-1"

    # Prepaid Cashfree invoice shows PREPAID + Cashfree + transaction ID
    cf_inv = admin_client.get(reverse("admin-order-invoice", args=[admin_rows[0]["id"]]))
    assert cf_inv.status_code == 200
    assert cf_inv.data["payment_details"]["payment_type"] == "PREPAID"
    assert cf_inv.data["payment_details"]["payment_gateway"] == "Cashfree"
    assert cf_inv.data["payment_details"]["transaction_id"] == "cf_pay_retry_ok"



@pytest.mark.django_db
def test_admin_date_wise_order_filtering_summary_and_export():
    from datetime import datetime
    from zoneinfo import ZoneInfo

    ist = ZoneInfo("Asia/Kolkata")
    admin = User.objects.create_superuser(
        email="dateadmin@krazydeal.in", password="Password!123", full_name="Date Admin"
    )
    customer = User.objects.create_user(
        email="datecust@krazydeal.in", password="Password!123", full_name="Date Customer"
    )

    def make_order(order_number, status, payment_status, payment_method, created_ist):
        order = Order.objects.create(
            order_number=order_number,
            user=customer,
            status=status,
            payment_status=payment_status,
            payment_method=payment_method,
            grand_total=Decimal("500.00"),
            subtotal=Decimal("500.00"),
        )
        Order.objects.filter(pk=order.pk).update(created_at=created_ist)
        return order

    # 18 Dec 2026 23:59:59 IST -> must NOT appear for 2026-12-19
    make_order(
        "KD-DEC18-LATE",
        Order.OrderStatus.CONFIRMED,
        Order.PaymentStatus.PAID,
        Order.PaymentMethod.CASHFREE,
        datetime(2026, 12, 18, 23, 59, 59, tzinfo=ist),
    )
    # 19 Dec 2026 00:00:00 IST (= 18 Dec 18:30:00 UTC) -> MUST appear for 2026-12-19
    make_order(
        "KD-DEC19-START",
        Order.OrderStatus.CONFIRMED,
        Order.PaymentStatus.PAID,
        Order.PaymentMethod.CASHFREE,
        datetime(2026, 12, 19, 0, 0, 0, tzinfo=ist),
    )
    # 19 Dec 2026 14:30:00 IST (COD payment pending, status shipped) -> MUST appear for 2026-12-19
    make_order(
        "KD-DEC19-MID",
        Order.OrderStatus.SHIPPED,
        Order.PaymentStatus.PENDING,
        Order.PaymentMethod.COD,
        datetime(2026, 12, 19, 14, 30, 0, tzinfo=ist),
    )
    # 19 Dec 2026 23:59:59 IST -> MUST appear for 2026-12-19
    make_order(
        "KD-DEC19-END",
        Order.OrderStatus.DELIVERED,
        Order.PaymentStatus.PAID,
        Order.PaymentMethod.CASHFREE,
        datetime(2026, 12, 19, 23, 59, 59, tzinfo=ist),
    )
    # 20 Dec 2026 00:00:00 IST -> must NOT appear for 2026-12-19
    make_order(
        "KD-DEC20-START",
        Order.OrderStatus.PACKED,
        Order.PaymentStatus.PAID,
        Order.PaymentMethod.CASHFREE,
        datetime(2026, 12, 20, 0, 0, 0, tzinfo=ist),
    )

    client = APIClient()
    client.force_authenticate(user=admin)

    # 1. List orders for 2026-12-19
    list_res = client.get(reverse("admin-order-list"), {"date": "2026-12-19"})
    assert list_res.status_code == 200
    assert list_res.data["count"] == 3
    nums = {o["order_number"] for o in list_res.data["results"]}
    assert nums == {"KD-DEC19-START", "KD-DEC19-MID", "KD-DEC19-END"}

    # 2. Summary counts for 2026-12-19
    sum_res = client.get(reverse("admin-order-summary"), {"date": "2026-12-19"})
    assert sum_res.status_code == 200
    assert sum_res.data["total"] == 3
    assert sum_res.data["payment_pending"] == 1
    assert sum_res.data["by_status"]["confirmed"] == 1
    assert sum_res.data["by_status"]["shipped"] == 1
    assert sum_res.data["by_status"]["delivered"] == 1
    assert sum_res.data["by_status"]["packed"] == 0

    # 3. Combined date + status filter
    shipped_res = client.get(reverse("admin-order-list"), {"date": "2026-12-19", "status": "shipped"})
    assert shipped_res.status_code == 200
    assert shipped_res.data["count"] == 1
    assert shipped_res.data["results"][0]["order_number"] == "KD-DEC19-MID"

    # 4. Combined date + payment_status filter
    pending_res = client.get(
        reverse("admin-order-list"), {"date": "2026-12-19", "payment_status": "pending"}
    )
    assert pending_res.status_code == 200
    assert pending_res.data["count"] == 1
    assert pending_res.data["results"][0]["order_number"] == "KD-DEC19-MID"

    # 5. CSV export respects date + status and formats IST time
    csv_res = client.get(
        reverse("admin-order-export"), {"date": "2026-12-19", "status": "confirmed"}
    )
    assert csv_res.status_code == 200
    csv_body = csv_res.content.decode("utf-8")
    assert "KD-DEC19-START" in csv_body
    assert "2026-12-19 00:00" in csv_body
    assert "KD-DEC19-MID" not in csv_body
    assert "KD-DEC18-LATE" not in csv_body

    # 6. Future date with no orders
    empty_res = client.get(reverse("admin-order-list"), {"date": "2027-01-15"})
    assert empty_res.status_code == 200
    assert empty_res.data["count"] == 0
    assert empty_res.data["results"] == []
    empty_sum = client.get(reverse("admin-order-summary"), {"date": "2027-01-15"})
    assert empty_sum.status_code == 200
    assert empty_sum.data["total"] == 0
