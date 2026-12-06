import base64
import hashlib
import hmac
from decimal import Decimal

import requests
from django.conf import settings


class CashfreeError(Exception):
    """Raised when Cashfree API returns an error or invalid signature."""


class CashfreeClient:
    """Server-side client for Cashfree Payment Gateway v2023-08-01."""

    API_VERSION = "2023-08-01"

    def __init__(self):
        env = getattr(settings, "CASHFREE_ENV", "SANDBOX").upper()
        self.base_url = (
            "https://api.cashfree.com/pg"
            if env == "PRODUCTION"
            else "https://sandbox.cashfree.com/pg"
        )
        self.app_id = getattr(settings, "CASHFREE_APP_ID", "")
        self.secret_key = getattr(settings, "CASHFREE_SECRET_KEY", "")
        self.webhook_secret = getattr(settings, "CASHFREE_WEBHOOK_SECRET", "") or self.secret_key

    def _headers(self, idempotency_key: str | None = None) -> dict:
        headers = {
            "x-client-id": self.app_id,
            "x-client-secret": self.secret_key,
            "x-api-version": self.API_VERSION,
            "Content-Type": "application/json",
        }
        if idempotency_key:
            headers["x-idempotency-key"] = idempotency_key
        return headers

    def create_order(
        self,
        *,
        order_id: str,
        order_amount: Decimal,
        customer_id: str,
        customer_email: str,
        customer_phone: str,
        return_url: str,
        idempotency_key: str,
    ) -> dict:
        payload = {
            "order_id": order_id,
            "order_amount": float(order_amount),
            "order_currency": "INR",
            "customer_details": {
                "customer_id": customer_id,
                "customer_email": customer_email,
                "customer_phone": customer_phone or "9999999999",
            },
            "order_meta": {
                "return_url": return_url,
            },
        }
        resp = requests.post(
            f"{self.base_url}/orders",
            json=payload,
            headers=self._headers(idempotency_key=idempotency_key),
            timeout=15,
        )
        if resp.status_code >= 400:
            raise CashfreeError(f"Cashfree create_order failed ({resp.status_code}): {resp.text}")
        return resp.json()

    def fetch_order_payments(self, cashfree_order_id: str) -> list[dict]:
        resp = requests.get(
            f"{self.base_url}/orders/{cashfree_order_id}/payments",
            headers=self._headers(),
            timeout=15,
        )
        if resp.status_code >= 400:
            raise CashfreeError(f"Cashfree fetch_order_payments failed ({resp.status_code}): {resp.text}")
        data = resp.json()
        return data if isinstance(data, list) else []

    def create_refund(
        self,
        *,
        cashfree_order_id: str,
        refund_id: str,
        refund_amount: Decimal,
        refund_note: str,
    ) -> dict:
        payload = {
            "refund_id": refund_id,
            "refund_amount": float(refund_amount),
            "refund_note": refund_note,
        }
        resp = requests.post(
            f"{self.base_url}/orders/{cashfree_order_id}/refunds",
            json=payload,
            headers=self._headers(idempotency_key=refund_id),
            timeout=15,
        )
        if resp.status_code >= 400:
            raise CashfreeError(f"Cashfree create_refund failed ({resp.status_code}): {resp.text}")
        return resp.json()

    def verify_webhook_signature(self, *, timestamp: str, raw_body: bytes, signature: str) -> bool:
        if not self.webhook_secret or not timestamp or not signature:
            return False
        signed_payload = timestamp.encode("utf-8") + raw_body
        digest = hmac.new(
            self.webhook_secret.encode("utf-8"),
            signed_payload,
            hashlib.sha256,
        ).digest()
        expected = base64.b64encode(digest).decode("utf-8")
        return hmac.compare_digest(expected, signature)
