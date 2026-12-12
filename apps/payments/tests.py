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
from apps.payments.cashfree import CashfreeClient
from apps.payments.models import Payment, Refund, WebhookEvent
from apps.payments.services import initiate_refund, mark_payment_success, process_cashfree_webhook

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
    mismatch_sig = _sign_webhook("test_webhook_secret", now_ts, mismatch_body)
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

    # Partial refund succeeds and keeps payment status SUCCESS
    ref1 = initiate_refund(
        payment=payment,
        amount=Decimal("200.00"),
        reason="Partial refund",
        actor=owner,
        client=MockCFClient(),
    )
    assert ref1.status == Refund.Status.SUCCESS
    payment.refresh_from_db()
    assert payment.status == Payment.Status.SUCCESS

    # Exceeding remaining balance (300.00) is rejected
    with pytest.raises(ValidationError):
        initiate_refund(
            payment=payment,
            amount=Decimal("350.00"),
            reason="Too much",
            actor=owner,
            client=MockCFClient(),
        )
