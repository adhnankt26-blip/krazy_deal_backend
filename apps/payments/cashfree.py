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

    def __init__(
        self,
        *,
        env: str | None = None,
        app_id: str | None = None,
        secret_key: str | None = None,
        webhook_secret: str | None = None,
        is_enabled: bool | None = None,
        api_version: str | None = None,
    ):
        db_config = self._load_db_config()
        db_has_creds = bool(
            db_config and db_config.app_id and db_config.encrypted_secret_key
        )
        resolved_env = (
            env
            or (db_config.environment if db_has_creds and db_config.environment else None)
            or getattr(settings, "CASHFREE_ENV", "SANDBOX")
        ).strip().upper()
        self.env = resolved_env
        self.base_url = (
            "https://api.cashfree.com/pg"
            if self.env == "PRODUCTION"
            else "https://sandbox.cashfree.com/pg"
        )
        self.api_version = (
            api_version
            or (db_config.api_version if db_config and db_config.api_version else None)
            or getattr(settings, "CASHFREE_API_VERSION", "2025-01-01")
        )
        self.is_enabled = (
            is_enabled
            if is_enabled is not None
            else (db_config.is_enabled if db_config is not None else True)
        )
        self.app_id = (
            app_id
            if app_id is not None
            else ((db_config.app_id if db_config else "") or getattr(settings, "CASHFREE_APP_ID", ""))
        )
        self.secret_key = (
            secret_key
            if secret_key is not None
            else (
                (db_config.get_secret_key() if db_config else "")
                or getattr(settings, "CASHFREE_SECRET_KEY", "")
            )
        )
        self.webhook_secret = (
            webhook_secret
            if webhook_secret is not None
            else (
                (db_config.get_webhook_secret() if db_config else "")
                or getattr(settings, "CASHFREE_WEBHOOK_SECRET", "")
                or self.secret_key
            )
        )

    @staticmethod
    def _load_db_config():
        try:
            from apps.payments.models import PaymentGatewayConfig

            return PaymentGatewayConfig.objects.filter(
                provider=PaymentGatewayConfig.Provider.CASHFREE
            ).first()
        except Exception:
            return None

    def _ensure_credentials(self, *, require_enabled: bool = True):
        if require_enabled and not self.is_enabled:
            raise CashfreeError("Cashfree payment gateway is currently disabled.")
        if not self.app_id or not self.secret_key:
            raise CashfreeError("Cashfree credentials are not configured on the server.")
        if self.env == "PRODUCTION" and self.secret_key.startswith("cfsk_ma_test_"):
            raise CashfreeError(
                "Cashfree environment mismatch: PRODUCTION mode cannot use sandbox credentials (cfsk_ma_test_...). Switch Environment to SANDBOX or enter Production keys."
            )
        if self.env != "PRODUCTION" and self.secret_key.startswith("cfsk_ma_prod_"):
            raise CashfreeError(
                "Cashfree environment mismatch: SANDBOX mode cannot use production credentials (cfsk_ma_prod_...). Switch Environment to PRODUCTION or enter Sandbox test keys (cfsk_ma_test_...)."
            )

    def _headers(self, idempotency_key: str | None = None, *, require_enabled: bool = True) -> dict:
        self._ensure_credentials(require_enabled=require_enabled)
        headers = {
            "x-client-id": self.app_id,
            "x-client-secret": self.secret_key,
            "x-api-version": self.api_version,
            "Content-Type": "application/json",
        }
        if idempotency_key:
            headers["x-idempotency-key"] = idempotency_key
        return headers

    def test_connection(self) -> tuple[bool, str]:
        """Verify Cashfree API credentials without exposing secrets."""
        try:
            headers = self._headers(require_enabled=False)
        except CashfreeError as exc:
            return False, str(exc)

        try:
            resp = requests.get(
                f"{self.base_url}/orders/kd_healthcheck_probe_000",
                headers=headers,
                timeout=10,
            )
        except requests.RequestException:
            return False, f"Unable to reach Cashfree {self.env} API endpoint."

        if resp.status_code in (200, 404):
            return True, f"Successfully authenticated with Cashfree {self.env} API (v{self.api_version})."
        err_msg = ""
        try:
            err_msg = str(resp.json().get("message", "")).strip()
        except Exception:
            err_msg = ""
        if resp.status_code in (401, 403):
            return False, (
                f"Authentication failed (HTTP {resp.status_code})"
                + (f": {err_msg}" if err_msg else ". Check App ID, Secret Key, and Environment.")
            )
        return False, (
            f"Cashfree {self.env} API returned HTTP {resp.status_code}"
            + (f": {err_msg}" if err_msg else ".")
        )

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
        digits = "".join(ch for ch in (customer_phone or "") if ch.isdigit())
        normalized_phone = digits[-10:] if len(digits) >= 10 else "9999999999"
        normalized_order_id = "".join(
            ch if (ch.isalnum() or ch in ("-", "_")) else "_" for ch in order_id
        )[:45]
        payload = {
            "order_id": normalized_order_id,
            "order_amount": round(float(order_amount), 2),
            "order_currency": "INR",
            "customer_details": {
                "customer_id": customer_id,
                "customer_email": customer_email or "customer@krazydeal.in",
                "customer_phone": normalized_phone,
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
