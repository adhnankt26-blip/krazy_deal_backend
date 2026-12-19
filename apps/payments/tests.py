import base64
import hashlib
import hmac
import json
import time
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.test import override_settings
from rest_framework.exceptions import ValidationError
from rest_framework.test import APIClient

from apps.orders.models import Order
from apps.payments.cashfree import CashfreeClient, CashfreeError
from apps.payments.models import Payment, Refund, WebhookEvent
from apps.payments.services import (
    initiate_refund,
    mark_payment_failed,
    mark_payment_success,
    process_cashfree_webhook,
    retry_cashfree_payment,
)

User = get_user_model()


def _sign_webhook(secret: str, timestamp: str, raw_body: bytes) -> str:
    digest = hmac.new(
        secret.encode("utf-8"),
        timestamp.encode("utf-8") + raw_body,
        hashlib.sha256,
    ).digest()
    return base64.b64encode(digest).decode("utf-8")


@pytest.mark.django_db
@override_settings(CASHFREE_SECRET_KEY="test_webhook_secret", CASHFREE_WEBHOOK_SECRET="test_webhook_secret")
def test_webhook_signature_replay_and_amount_verification():
    user = User.objects.create_user(
        email="paybuyer@krazydeal.in", password="StrongPassword!123", full_name="Pay Buyer"
    )
    order = Order.objects.create(
        order_number="KD-TEST-PAY-001",
        user=user,
        subtotal=Decimal("1000.00"),
        grand_total=Decimal("1000.00"),
        shipping_address_snapshot={"city": "Bengaluru"},
        billing_address_snapshot={"city": "Bengaluru"},
    )
    payment = Payment.objects.create(
        order=order,
        customer=user,
        cashfree_order_id="cf_KD-TEST-PAY-001_abc",
        idempotency_key="idem_001",
        amount=Decimal("1000.00"),
        currency="INR",
        status=Payment.Status.PENDING,
    )

    client = APIClient()
    now_ts = str(int(time.time()))

    # 1. Invalid signature -> 401
    bad_payload = json.dumps({"type": "PAYMENT_SUCCESS_WEBHOOK", "data": {"order": {"order_id": payment.cashfree_order_id}}}).encode("utf-8")
    res_bad = client.post(
        "/api/v1/payments/cashfree/webhook/",
        data=bad_payload,
        content_type="application/json",
        HTTP_X_WEBHOOK_TIMESTAMP=now_ts,
        HTTP_X_WEBHOOK_SIGNATURE="invalid_sig",
    )
    assert res_bad.status_code == 401

    # 2. Stale timestamp (> 5 min old) -> 401
    old_ts = str(int(time.time()) - 600)
    old_sig = _sign_webhook("test_webhook_secret", old_ts, bad_payload)
    res_stale = client.post(
        "/api/v1/payments/cashfree/webhook/",
        data=bad_payload,
        content_type="application/json",
        HTTP_X_WEBHOOK_TIMESTAMP=old_ts,
        HTTP_X_WEBHOOK_SIGNATURE=old_sig,
    )
    assert res_stale.status_code == 401

    # 3. Amount mismatch -> rejected
    mismatch_body = json.dumps(
        {
            "event_id": "evt_mismatch_1",
            "type": "PAYMENT_SUCCESS_WEBHOOK",
            "data": {
                "order": {"order_id": payment.cashfree_order_id, "order_amount": 100.00, "order_currency": "INR"},
                "payment": {"cf_payment_id": "999", "payment_status": "SUCCESS", "payment_amount": 100.00, "payment_currency": "INR"},
            },
        }
    ).encode("utf-8")
    _sign_webhook("test_webhook_secret", now_ts, mismatch_body)
    with pytest.raises(ValidationError):
        process_cashfree_webhook(payload=json.loads(mismatch_body), raw_body=mismatch_body)
    payment.refresh_from_db()
    assert payment.status == Payment.Status.PENDING

    # 4. Valid signature & matching amount -> marked SUCCESS
    good_body = json.dumps(
        {
            "event_id": "evt_success_1",
            "type": "PAYMENT_SUCCESS_WEBHOOK",
            "data": {
                "order": {"order_id": payment.cashfree_order_id, "order_amount": 1000.00, "order_currency": "INR"},
                "payment": {
                    "cf_payment_id": "cf_pay_12345",
                    "payment_status": "SUCCESS",
                    "payment_amount": 1000.00,
                    "payment_currency": "INR",
                    "payment_group": "upi",
                    "bank_reference": "UTR123456",
                },
            },
        }
    ).encode("utf-8")
    good_sig = _sign_webhook("test_webhook_secret", now_ts, good_body)
    res_ok = client.post(
        "/api/v1/payments/cashfree/webhook/",
        data=good_body,
        content_type="application/json",
        HTTP_X_WEBHOOK_TIMESTAMP=now_ts,
        HTTP_X_WEBHOOK_SIGNATURE=good_sig,
    )
    assert res_ok.status_code == 200
    assert res_ok.json()["status"] == "processed"

    payment.refresh_from_db()
    order.refresh_from_db()
    assert payment.status == Payment.Status.SUCCESS
    assert payment.cashfree_payment_id == "cf_pay_12345"
    assert payment.transaction_reference == "UTR123456"
    assert order.payment_status == Order.PaymentStatus.PAID

    # 5. Replay of same event -> ignored as duplicate
    res_dup = client.post(
        "/api/v1/payments/cashfree/webhook/",
        data=good_body,
        content_type="application/json",
        HTTP_X_WEBHOOK_TIMESTAMP=now_ts,
        HTTP_X_WEBHOOK_SIGNATURE=good_sig,
    )
    assert res_dup.status_code == 200
    assert res_dup.json()["status"] == "duplicate"
    assert WebhookEvent.objects.filter(event_id="evt_success_1").count() == 1


@pytest.mark.django_db
def test_verify_ownership_and_partial_refund_guards():
    owner = User.objects.create_user(
        email="owner@krazydeal.in", password="StrongPassword!123", full_name="Owner"
    )
    other = User.objects.create_user(
        email="other@krazydeal.in", password="StrongPassword!123", full_name="Other"
    )
    order = Order.objects.create(
        order_number="KD-TEST-REF-001",
        user=owner,
        subtotal=Decimal("500.00"),
        grand_total=Decimal("500.00"),
        shipping_address_snapshot={"city": "Bengaluru"},
        billing_address_snapshot={"city": "Bengaluru"},
    )
    payment = Payment.objects.create(
        order=order,
        customer=owner,
        cashfree_order_id="cf_KD-TEST-REF-001_xyz",
        idempotency_key="idem_ref_001",
        amount=Decimal("500.00"),
        currency="INR",
        status=Payment.Status.PENDING,
    )

    # Other customer cannot verify owner's payment
    other_client = APIClient()
    other_client.force_authenticate(user=other)
    res_forbidden = other_client.post(
        "/api/v1/payments/cashfree/verify/",
        {"cashfree_order_id": payment.cashfree_order_id},
        format="json",
    )
    assert res_forbidden.status_code == 403

    mark_payment_success(payment=payment, cf_payment_id="cf_pay_ref_1", payment_method="upi")
    payment.refresh_from_db()

    class MockCFClient(CashfreeClient):
        def create_refund(self, **kwargs):
            return {"refund_id": kwargs["refund_id"], "refund_status": "SUCCESS"}

    # Partial refund succeeds and transitions payment status to PARTIALLY_REFUNDED
    ref1 = initiate_refund(
        payment=payment,
        amount=Decimal("200.00"),
        reason="Partial refund",
        actor=owner,
        client=MockCFClient(),
    )
    assert ref1.status == Refund.Status.SUCCESS
    payment.refresh_from_db()
    assert payment.status == Payment.Status.PARTIALLY_REFUNDED
    assert payment.refund_status == "partially_refunded"

    # Exceeding remaining balance (300.00) is rejected
    with pytest.raises(ValidationError):
        initiate_refund(
            payment=payment,
            amount=Decimal("350.00"),
            reason="Too much",
            actor=owner,
            client=MockCFClient(),
        )

    # Remaining 300.00 refund transitions payment to REFUNDED
    ref2 = initiate_refund(
        payment=payment,
        amount=Decimal("300.00"),
        reason="Remaining refund",
        actor=owner,
        client=MockCFClient(),
    )
    assert ref2.status == Refund.Status.SUCCESS
    payment.refresh_from_db()
    assert payment.status == Payment.Status.REFUNDED
    assert payment.refund_status == "refunded"


@override_settings(
    CASHFREE_ENV="PRODUCTION",
    CASHFREE_APP_ID="app_id",
    CASHFREE_SECRET_KEY="cfsk_ma_test_sandbox_key",
)
def test_cashfree_rejects_sandbox_key_in_production():
    client = CashfreeClient()
    with pytest.raises(CashfreeError, match="environment mismatch"):
        client._ensure_credentials()


@override_settings(
    CASHFREE_ENV="SANDBOX",
    CASHFREE_APP_ID="app_id",
    CASHFREE_SECRET_KEY="cfsk_ma_prod_live_key",
)
def test_cashfree_rejects_production_key_in_sandbox():
    client = CashfreeClient()
    with pytest.raises(CashfreeError, match="environment mismatch"):
        client._ensure_credentials()


@pytest.mark.django_db
def test_retry_cashfree_payment_reuses_order_and_blocks_after_success():
    from apps.categories.models import Category
    from apps.inventory.models import Inventory
    from apps.orders.models import OrderItem
    from apps.products.models import Product, ProductVariant

    cat = Category.objects.create(name="Audio", slug="audio")
    prod = Product.objects.create(category=cat, name="Earbuds", slug="earbuds")
    variant = ProductVariant.objects.create(
        product=prod, sku="EAR-01", name="Black", selling_price=Decimal("500.00")
    )
    inv, _ = Inventory.objects.get_or_create(variant=variant)
    inv.quantity_on_hand = 5
    inv.reserved_quantity = 1
    inv.save()

    buyer = User.objects.create_user(
        email="retry@krazydeal.in", password="StrongPassword!123", full_name="Retry Buyer"
    )
    order = Order.objects.create(
        order_number="KD-RETRY-001",
        user=buyer,
        subtotal=Decimal("500.00"),
        grand_total=Decimal("500.00"),
        shipping_address_snapshot={"city": "Kochi"},
        billing_address_snapshot={"city": "Kochi"},
    )
    OrderItem.objects.create(
        order=order,
        variant=variant,
        product_name_snapshot=prod.name,
        variant_name_snapshot=variant.name,
        sku_snapshot=variant.sku,
        unit_price=Decimal("500.00"),
        quantity=1,
        line_total=Decimal("500.00"),
    )
    failed_payment = Payment.objects.create(
        order=order,
        customer=buyer,
        cashfree_order_id="cf_KD-RETRY-001_old",
        payment_session_id="sess_old",
        idempotency_key="idem_old",
        amount=Decimal("500.00"),
        currency="INR",
        status=Payment.Status.PENDING,
    )
    mark_payment_failed(payment=failed_payment)
    order.refresh_from_db()
    inv.refresh_from_db()
    assert order.status == Order.OrderStatus.CANCELLED
    assert inv.reserved_quantity == 0

    class MockRetryClient(CashfreeClient):
        def create_order(self, **kwargs):
            return {
                "order_id": kwargs["order_id"],
                "payment_session_id": "sess_new_retry",
            }

    retried = retry_cashfree_payment(
        cashfree_order_id="cf_KD-RETRY-001_old",
        return_url="https://krazy-deal-user.vercel.app/checkout?cf_order_id={order_id}",
        client=MockRetryClient(),
    )
    order.refresh_from_db()
    inv.refresh_from_db()
    assert retried.order_id == order.id
    assert retried.payment_session_id == "sess_new_retry"
    assert retried.cashfree_order_id != "cf_KD-RETRY-001_old"
    assert order.status == Order.OrderStatus.PENDING
    assert inv.reserved_quantity == 1
    assert Order.objects.filter(user=buyer).count() == 1

    # Once succeeded, retry must be rejected
    mark_payment_success(payment=retried, cf_payment_id="cf_pay_ok", payment_method="upi")
    with pytest.raises(ValidationError, match="already been paid"):
        retry_cashfree_payment(
            cashfree_order_id=retried.cashfree_order_id,
            return_url="https://krazy-deal-user.vercel.app/checkout?cf_order_id={order_id}",
            client=MockRetryClient(),
        )


@pytest.mark.django_db
def test_admin_cashfree_settings_masks_secrets_and_enforces_rbac():
    from apps.accounts.models import User as AccountUser
    from apps.payments.models import PaymentGatewayConfig

    customer = User.objects.create_user(
        email="cust_cfg@krazydeal.in", password="StrongPassword!123", full_name="Customer"
    )
    admin = User.objects.create_superuser(
        email="admin_cfg@krazydeal.in", password="StrongPassword!123", full_name="Admin"
    )
    assert admin.user_type == AccountUser.UserType.ADMIN

    cust_client = APIClient()
    cust_client.force_authenticate(user=customer)
    res_forbidden = cust_client.get("/api/v1/admin/settings/payment-gateway/cashfree/")
    assert res_forbidden.status_code == 403

    admin_client = APIClient()
    admin_client.force_authenticate(user=admin)
    raw_secret = "cfsk_ma_test_super_secret_9876"
    res_patch = admin_client.patch(
        "/api/v1/admin/settings/payment-gateway/cashfree/",
        {
            "is_enabled": True,
            "environment": "SANDBOX",
            "app_id": "TEST_APP_ID_123",
            "secret_key": raw_secret,
        },
        format="json",
    )
    assert res_patch.status_code == 200
    body = res_patch.json()
    assert body["app_id"] == "TEST_APP_ID_123"
    assert body["has_secret_key"] is True
    assert raw_secret not in json.dumps(body)
    assert body["secret_key_masked"].endswith("9876")

    cfg = PaymentGatewayConfig.objects.get(provider="cashfree")
    assert cfg.encrypted_secret_key.startswith("enc_v1:")
    assert cfg.get_secret_key() == raw_secret

    # Public status endpoint never exposes credentials
    pub_res = cust_client.get("/api/v1/payments/cashfree/status/")
    assert pub_res.status_code == 200
    pub_data = pub_res.json()
    assert pub_data["is_enabled"] is True
    assert pub_data["configured"] is True
    assert raw_secret not in json.dumps(pub_data)
    assert "TEST_APP_ID_123" not in json.dumps(pub_data)


@pytest.mark.django_db
@override_settings(CASHFREE_SECRET_KEY="alias_secret", CASHFREE_WEBHOOK_SECRET="alias_secret")
def test_webhook_direct_alias_and_cancelled_status():
    user = User.objects.create_user(
        email="cancelbuyer@krazydeal.in", password="StrongPassword!123", full_name="Cancel Buyer"
    )
    order = Order.objects.create(
        order_number="KD-TEST-CANCEL-001",
        user=user,
        subtotal=Decimal("250.00"),
        grand_total=Decimal("250.00"),
        shipping_address_snapshot={"city": "Delhi"},
        billing_address_snapshot={"city": "Delhi"},
    )
    payment = Payment.objects.create(
        order=order,
        customer=user,
        cashfree_order_id="cf_KD-TEST-CANCEL-001",
        idempotency_key="idem_cancel_001",
        amount=Decimal("250.00"),
        currency="INR",
        status=Payment.Status.PENDING,
    )

    now_ts = str(int(time.time()))
    cancel_body = json.dumps(
        {
            "event_id": "evt_cancel_1",
            "type": "PAYMENT_USER_DROPPED_WEBHOOK",
            "data": {
                "order": {"order_id": payment.cashfree_order_id, "order_amount": 250.00},
                "payment": {"payment_status": "USER_DROPPED"},
            },
        }
    ).encode("utf-8")
    sig = _sign_webhook("alias_secret", now_ts, cancel_body)

    client = APIClient()
    res = client.post(
        "/api/payments/cashfree/webhook",
        data=cancel_body,
        content_type="application/json",
        HTTP_X_WEBHOOK_TIMESTAMP=now_ts,
        HTTP_X_WEBHOOK_SIGNATURE=sig,
    )
    assert res.status_code == 200
    assert res.json()["status"] == "processed"

    payment.refresh_from_db()
    order.refresh_from_db()
    assert payment.status == Payment.Status.CANCELLED
    assert order.status == Order.OrderStatus.CANCELLED

    # Invalid transition from CANCELLED -> SUCCESS must be rejected
    from apps.payments.services import validate_payment_transition

    with pytest.raises(ValidationError):
        validate_payment_transition(Payment.Status.CANCELLED, Payment.Status.SUCCESS)


@pytest.mark.django_db
@override_settings(CASHFREE_WEBHOOK_SECRET="refund_wh_secret")
def test_refund_request_lifecycle_pending_webhook_success_return_and_cod():
    from unittest.mock import patch

    from apps.accounts.models import AdminProfile, Role
    from apps.orders.services import cancel_order, request_order_return
    from apps.payments.models import RefundRequest

    admin_user = User.objects.create_user(
        email="refadmin@krazydeal.in",
        password="Password!123",
        full_name="Refund Admin",
        user_type=User.UserType.ADMIN,
        is_staff=True,
    )
    role = Role.objects.create(
        name="RefundOps",
        slug="refund-ops",
        permissions=["payments.view", "payments.refund", "orders.view", "orders.manage"],
    )
    AdminProfile.objects.create(user=admin_user, role=role)

    cust = User.objects.create_user(
        email="refcust@krazydeal.in", password="Password!123", full_name="Refund Customer"
    )
    order = Order.objects.create(
        order_number="KD-REF-FLOW-1",
        user=cust,
        status=Order.OrderStatus.CONFIRMED,
        payment_method=Order.PaymentMethod.CASHFREE,
        payment_status=Order.PaymentStatus.PAID,
        grand_total=Decimal("800.00"),
    )
    payment = Payment.objects.create(
        order=order,
        customer=cust,
        cashfree_order_id="cf_ref_flow_1",
        idempotency_key="idem_ref_flow_1",
        amount=Decimal("800.00"),
        status=Payment.Status.SUCCESS,
        cashfree_payment_id="cf_pay_flow_1",
    )

    # 1. Customer cancels paid order -> creates RefundRequest(pending_approval), does NOT mark refunded
    cancel_order(order=order, reason="Ordered wrong size", actor=cust)
    rr = RefundRequest.objects.get(order=order, request_type="cancellation")
    assert rr.status == RefundRequest.Status.PENDING_APPROVAL
    order.refresh_from_db()
    assert order.payment_status == Order.PaymentStatus.PAID

    admin_client = APIClient()
    admin_client.force_authenticate(user=admin_user)

    # 2. Admin processes refund -> Cashfree returns PENDING -> Order MUST stay PAID (not REFUNDED yet)
    with patch("apps.payments.services.CashfreeClient.create_refund") as mock_cr:
        mock_cr.return_value = {"refund_id": "cf_r_1", "refund_status": "PENDING"}
        proc_res = admin_client.post(
            f"/api/v1/admin/payments/refund-requests/{rr.id}/action/",
            {"action": "process", "admin_notes": "Initiated via Cashfree"},
            format="json",
        )
    assert proc_res.status_code == 200
    assert proc_res.data["status"] == "processing"
    order.refresh_from_db()
    payment.refresh_from_db()
    assert order.payment_status == Order.PaymentStatus.PAID
    assert payment.status == Payment.Status.SUCCESS

    # Duplicate process attempt is blocked
    dup_proc = admin_client.post(
        f"/api/v1/admin/payments/refund-requests/{rr.id}/action/",
        {"action": "process"},
        format="json",
    )
    assert dup_proc.status_code == 400

    # 3. Cashfree REFUND_STATUS_WEBHOOK confirms SUCCESS -> Order/Payment/RefundRequest become REFUNDED/completed
    cf_refund_id = proc_res.data["cashfree_refund_id"]
    now_ts = str(int(time.time()))
    wh_body = json.dumps(
        {
            "event_id": "evt_ref_succ_1",
            "type": "REFUND_STATUS_WEBHOOK",
            "data": {
                "refund": {
                    "order_id": payment.cashfree_order_id,
                    "refund_id": cf_refund_id,
                    "refund_status": "SUCCESS",
                }
            },
        }
    ).encode("utf-8")
    sig = _sign_webhook("refund_wh_secret", now_ts, wh_body)
    wh_res = APIClient().post(
        "/api/v1/payments/cashfree/webhook/",
        data=wh_body,
        content_type="application/json",
        HTTP_X_WEBHOOK_TIMESTAMP=now_ts,
        HTTP_X_WEBHOOK_SIGNATURE=sig,
    )
    assert wh_res.status_code == 200
    assert wh_res.json()["status"] == "processed"

    order.refresh_from_db()
    payment.refresh_from_db()
    rr.refresh_from_db()
    assert order.payment_status == Order.PaymentStatus.REFUNDED
    assert order.status == Order.OrderStatus.REFUNDED
    assert payment.status == Payment.Status.REFUNDED
    assert rr.status == RefundRequest.Status.COMPLETED

    # 4. Return request flow: requires approval before processing; COD cancellation creates no RefundRequest
    ret_order = Order.objects.create(
        order_number="KD-RET-FLOW-1",
        user=cust,
        status=Order.OrderStatus.DELIVERED,
        payment_method=Order.PaymentMethod.CASHFREE,
        payment_status=Order.PaymentStatus.PAID,
        grand_total=Decimal("600.00"),
    )
    Payment.objects.create(
        order=ret_order,
        customer=cust,
        cashfree_order_id="cf_ret_flow_1",
        idempotency_key="idem_ret_flow_1",
        amount=Decimal("600.00"),
        status=Payment.Status.SUCCESS,
    )
    request_order_return(order=ret_order, reason="Defective item", actor=cust)
    ret_rr = RefundRequest.objects.get(order=ret_order, request_type="return_request")
    assert ret_rr.status == RefundRequest.Status.PENDING_APPROVAL

    # Cannot process return refund before approval
    assert (
        admin_client.post(
            f"/api/v1/admin/payments/refund-requests/{ret_rr.id}/action/",
            {"action": "process"},
            format="json",
        ).status_code
        == 400
    )

    # Approve return -> order becomes RETURN_APPROVED
    assert (
        admin_client.post(
            f"/api/v1/admin/payments/refund-requests/{ret_rr.id}/action/",
            {"action": "approve", "approved_amount": "600.00"},
            format="json",
        ).status_code
        == 200
    )
    ret_order.refresh_from_db()
    assert ret_order.status == Order.OrderStatus.RETURN_APPROVED

    # COD order cancellation creates NO RefundRequest
    cod_order = Order.objects.create(
        order_number="KD-COD-NO-REF",
        user=cust,
        status=Order.OrderStatus.CONFIRMED,
        payment_method=Order.PaymentMethod.COD,
        payment_status=Order.PaymentStatus.PENDING,
        grand_total=Decimal("400.00"),
    )
    cancel_order(order=cod_order, reason="Changed mind", actor=cust)
    assert RefundRequest.objects.filter(order=cod_order).count() == 0

    # Summary endpoint works
    list_res = admin_client.get("/api/v1/admin/payments/refund-requests/")
    assert list_res.status_code == 200
    assert list_res.data["summary"]["successful_refunds_count"] >= 1
    assert Decimal(list_res.data["summary"]["total_refunded_amount"]) >= Decimal("800.00")
