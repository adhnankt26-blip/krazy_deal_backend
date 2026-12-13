import base64
import hashlib
import hmac
import time
from decimal import Decimal

import requests
from django.conf import settings


class CashfreeError(Exception):
    """Raised when Cashfree API returns an error or invalid signature."""


class CashfreeClient:
    """Server-side client for Cashfree Payment Gateway API."""

    def __init__(self):
        self.env = getattr(settings, "CASHFREE_ENV", "SANDBOX").upper()
        self.base_url = (
            "https://api.cashfree.com/pg"
            if self.env == "PRODUCTION"
            else "https://sandbox.cashfree.com/pg"
        )
        self.api_version = getattr(settings, "CASHFREE_API_VERSION", "2025-01-01")
        self.app_id = getattr(settings, "CASHFREE_APP_ID", "")
        self.secret_key = getattr(settings, "CASHFREE_SECRET_KEY", "")
        self.webhook_secret = getattr(settings, "CASHFREE_WEBHOOK_SECRET", "") or self.secret_key

    def _ensure_credentials(self):
        if not self.app_id or not self.secret_key:
            raise CashfreeError("Cashfree credentials are not configured on the server.")
        if self.env == "PRODUCTION" and self.secret_key.startswith("cfsk_ma_test_"):
            raise CashfreeError(
                "Cashfree environment mismatch: PRODUCTION mode cannot use sandbox credentials."
            )
        if self.env != "PRODUCTION" and self.secret_key.startswith("cfsk_ma_prod_"):
            raise CashfreeError(
                "Cashfree environment mismatch: SANDBOX mode cannot use production credentials."
            )

    def _headers(self, idempotency_key: str | None = None) -> dict:
        self._ensure_credentials()
        headers = {
            "x-client-id": self.app_id,
            "x-client-secret": self.secret_key,
            "x-api-version": self.api_version,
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

    def fetch_order(self, cashfree_order_id: str) -> dict:
        resp = requests.get(
            f"{self.base_url}/orders/{cashfree_order_id}",
            headers=self._headers(),
            timeout=15,
        )
        if resp.status_code >= 400:
            raise CashfreeError(f"Cashfree fetch_order failed ({resp.status_code}): {resp.text}")
        return resp.json()

    def fetch_order_payments(self, cashfree_order_id: str) -> list[dict]:
        resp = requests.get(
            f"{self.base_url}/orders/{cashfree_order_id}/payments",
            headers=self._headers(),
            timeout=15,
        )
        if resp.status_code >= 400:
            raise CashfreeError(
                f"Cashfree fetch_order_payments failed ({resp.status_code}): {resp.text}"
            )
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
            "refund_note": refund_note[:250],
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

    def fetch_refund(self, *, cashfree_order_id: str, refund_id: str) -> dict:
        resp = requests.get(
            f"{self.base_url}/orders/{cashfree_order_id}/refunds/{refund_id}",
            headers=self._headers(),
            timeout=15,
        )
        if resp.status_code >= 400:
            raise CashfreeError(f"Cashfree fetch_refund failed ({resp.status_code}): {resp.text}")
        return resp.json()

    def verify_webhook_signature(
        self,
        *,
        timestamp: str,
        raw_body: bytes,
        signature: str,
        max_age_seconds: int = 300,
    ) -> bool:
        if not self.webhook_secret or not timestamp or not signature:
            return False

        # Reject stale/replayed timestamps when epoch timestamp is provided
        if timestamp.isdigit():
            ts_val = int(timestamp)
            if ts_val > 10_000_000_000:  # milliseconds -> seconds
                ts_val = ts_val // 1000
            if abs(int(time.time()) - ts_val) > max_age_seconds:
                return False

        signed_payload = timestamp.encode("utf-8") + raw_body
        digest = hmac.new(
            self.webhook_secret.encode("utf-8"),
            signed_payload,
            hashlib.sha256,
        ).digest()
        expected = base64.b64encode(digest).decode("utf-8")
        return hmac.compare_digest(expected, signature)
