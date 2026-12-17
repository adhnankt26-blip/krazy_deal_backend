import json
from decimal import Decimal

from django.conf import settings
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import generics, serializers, status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import require_admin_permission
from apps.accounts.services import log_audit_event
from apps.payments.cashfree import CashfreeClient, CashfreeError
from apps.payments.models import Payment, PaymentGatewayConfig, Refund, WebhookEvent, mask_secret
from apps.payments.services import (
    initiate_refund,
    process_cashfree_webhook,
    retry_cashfree_payment,
    sync_refund_status_with_cashfree,
    verify_payment_with_cashfree,
)


class RefundSerializer(serializers.ModelSerializer):
    class Meta:
        model = Refund
        fields = [
            "id",
            "payment",
            "order",
            "cashfree_refund_id",
            "amount",
            "reason",
            "status",
            "processed_at",
            "verified_at",
            "created_at",
        ]


class PaymentSerializer(serializers.ModelSerializer):
    order_number = serializers.CharField(source="order.order_number", read_only=True)
    customer_email = serializers.EmailField(source="order.user.email", read_only=True)
    customer_name = serializers.CharField(source="order.user.full_name", read_only=True)
    refunds = RefundSerializer(many=True, read_only=True)

    class Meta:
        model = Payment
        fields = [
            "id",
            "order",
            "order_number",
            "customer",
            "customer_email",
            "customer_name",
            "cashfree_order_id",
            "cashfree_payment_id",
            "transaction_reference",
            "amount",
            "currency",
            "status",
            "refund_status",
            "payment_method",
            "verified_at",
            "created_at",
            "updated_at",
            "refunds",
        ]


class CashfreeGatewayStatusView(APIView):
    """Public read-only status so checkout knows if Cashfree is enabled (no secrets)."""

    permission_classes = [AllowAny]
    throttle_scope = "payment"

    def get(self, request):
        cf_client = CashfreeClient()
        configured = bool(cf_client.app_id and cf_client.secret_key)
        return Response(
            {
                "is_enabled": bool(cf_client.is_enabled),
                "configured": configured,
                "environment": "production" if cf_client.env == "PRODUCTION" else "sandbox",
            }
        )


class CashfreeVerifyView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_scope = "payment"

    def post(self, request):
        cf_order_id = str(request.data.get("cashfree_order_id", "")).strip()
        if not cf_order_id:
            return Response(
                {"detail": "cashfree_order_id is required."}, status=status.HTTP_400_BAD_REQUEST
            )
        payment = Payment.objects.select_related("order").filter(cashfree_order_id=cf_order_id).first()
        if not payment:
            return Response({"detail": "Payment record not found."}, status=status.HTTP_404_NOT_FOUND)
        if not request.user.is_staff and payment.order.user_id != request.user.id:
            return Response({"detail": "Not authorized to verify this payment."}, status=status.HTTP_403_FORBIDDEN)

        payment = verify_payment_with_cashfree(cashfree_order_id=cf_order_id)
        return Response(PaymentSerializer(payment).data)


class CashfreeRetryView(APIView):
    """Create a fresh Cashfree payment session for a failed/pending order without duplicating it."""

    permission_classes = [IsAuthenticated]
    throttle_scope = "payment"

    def post(self, request):
        cf_order_id = str(request.data.get("cashfree_order_id", "")).strip()
        if not cf_order_id:
            return Response(
                {"detail": "cashfree_order_id is required."}, status=status.HTTP_400_BAD_REQUEST
            )
        payment = Payment.objects.select_related("order").filter(cashfree_order_id=cf_order_id).first()
        if not payment:
            return Response({"detail": "Payment record not found."}, status=status.HTTP_404_NOT_FOUND)
        if not request.user.is_staff and payment.order.user_id != request.user.id:
            return Response(
                {"detail": "Not authorized to retry this payment."},
                status=status.HTTP_403_FORBIDDEN,
            )

        return_url = str(
            request.data.get("return_url")
            or f"{getattr(settings, 'FRONTEND_URL', 'https://krazy-deal-user.vercel.app').rstrip('/')}/checkout?cf_order_id={{order_id}}"
        )
        try:
            retried = retry_cashfree_payment(cashfree_order_id=cf_order_id, return_url=return_url)
        except CashfreeError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_502_BAD_GATEWAY)

        return Response(
            {
                "cashfree_order_id": retried.cashfree_order_id,
                "payment_session_id": retried.payment_session_id,
                "cashfree_env": (
                    "production"
                    if CashfreeClient().env == "PRODUCTION"
                    else "sandbox"
                ),
                "order_number": retried.order.order_number,
                "amount": str(retried.amount),
                "currency": retried.currency,
                "status": retried.status,
            }
        )


class CashfreeWebhookView(APIView):
    """Receives signed Cashfree payment webhooks and updates orders idempotently."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = []

    def post(self, request):
        timestamp = request.META.get("HTTP_X_WEBHOOK_TIMESTAMP", "")
        signature = request.META.get("HTTP_X_WEBHOOK_SIGNATURE", "")
        raw_body = request.body

        cf_client = CashfreeClient()
        if not cf_client.verify_webhook_signature(
            timestamp=timestamp, raw_body=raw_body, signature=signature
        ):
            return Response(
                {"detail": "Invalid webhook signature."}, status=status.HTTP_401_UNAUTHORIZED
            )

        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except Exception:
            return Response({"detail": "Invalid JSON."}, status=status.HTTP_400_BAD_REQUEST)

        result = process_cashfree_webhook(payload=payload, raw_body=raw_body)
        if result == "not_found":
            return Response({"detail": "Payment not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response({"status": result}, status=status.HTTP_200_OK)


class AdminPaymentListView(generics.ListAPIView):
    serializer_class = PaymentSerializer
    permission_classes = [require_admin_permission("payments.view")]
    filterset_fields = ["status"]
    search_fields = [
        "cashfree_order_id",
        "cashfree_payment_id",
        "transaction_reference",
        "order__order_number",
        "order__user__email",
        "order__user__full_name",
    ]

    def get_queryset(self):
        qs = (
            Payment.objects.select_related("order__user")
            .prefetch_related("refunds")
            .all()
            .order_by("-created_at")
        )
        start_date = self.request.query_params.get("start_date")
        end_date = self.request.query_params.get("end_date")
        if start_date:
            qs = qs.filter(created_at__date__gte=start_date)
        if end_date:
            qs = qs.filter(created_at__date__lte=end_date)
        return qs


class AdminPaymentVerifyView(APIView):
    """Admin server-side verification against Cashfree API (never manual mark-as-paid)."""

    permission_classes = [require_admin_permission("payments.view")]

    def post(self, request, pk):
        payment = get_object_or_404(Payment, pk=pk)
        verified = verify_payment_with_cashfree(cashfree_order_id=payment.cashfree_order_id)
        log_audit_event(
            actor=request.user,
            action="payment.verified",
            target_model="Payment",
            target_id=str(payment.id),
            changes={"status": verified.status, "cashfree_order_id": verified.cashfree_order_id},
            request=request,
        )
        return Response(PaymentSerializer(verified).data)


class AdminRefundView(APIView):
    permission_classes = [require_admin_permission("payments.refund")]

    def post(self, request, pk):
        payment = get_object_or_404(Payment, pk=pk)
        amount = Decimal(str(request.data.get("amount", payment.amount)))
        reason = str(request.data.get("reason", "Admin refund")).strip() or "Admin refund"
        refund = initiate_refund(payment=payment, amount=amount, reason=reason, actor=request.user)
        log_audit_event(
            actor=request.user,
            action="payment.refund_initiated",
            target_model="Payment",
            target_id=str(payment.id),
            changes={"refund_id": refund.cashfree_refund_id, "amount": str(amount)},
            request=request,
        )
        return Response(RefundSerializer(refund).data, status=status.HTTP_201_CREATED)


class AdminRefundVerifyView(APIView):
    permission_classes = [require_admin_permission("payments.view")]

    def post(self, request, pk):
        refund = get_object_or_404(Refund.objects.select_related("payment"), pk=pk)
        updated = sync_refund_status_with_cashfree(refund=refund)
        return Response(RefundSerializer(updated).data)


class AdminCashfreeSettingsView(APIView):
    """Admin-only Cashfree gateway configuration (secrets are write-only and masked)."""

    permission_classes = [require_admin_permission("settings.edit")]

    def _get_or_create_config(self) -> PaymentGatewayConfig:
        obj, _ = PaymentGatewayConfig.objects.get_or_create(
            provider=PaymentGatewayConfig.Provider.CASHFREE,
            defaults={
                "is_enabled": True,
                "environment": (
                    PaymentGatewayConfig.Environment.PRODUCTION
                    if getattr(settings, "CASHFREE_ENV", "SANDBOX").strip().upper() == "PRODUCTION"
                    else PaymentGatewayConfig.Environment.SANDBOX
                ),
            },
        )
        return obj

    def _serialize_config(self, config: PaymentGatewayConfig) -> dict:
        env_app_id = getattr(settings, "CASHFREE_APP_ID", "")
        env_secret = getattr(settings, "CASHFREE_SECRET_KEY", "")
        env_webhook_secret = getattr(settings, "CASHFREE_WEBHOOK_SECRET", "")

        effective_app_id = config.app_id or env_app_id
        db_secret = config.get_secret_key()
        effective_secret = db_secret or env_secret
        db_webhook_secret = config.get_webhook_secret()
        effective_webhook_secret = db_webhook_secret or env_webhook_secret or effective_secret

        last_success = (
            Payment.objects.filter(status__in=[Payment.Status.SUCCESS, Payment.Status.PARTIALLY_REFUNDED, Payment.Status.REFUNDED])
            .order_by("-verified_at", "-created_at")
            .values_list("verified_at", "created_at")
            .first()
        )
        last_success_at = (last_success[0] or last_success[1]).isoformat() if last_success else None

        last_webhook = WebhookEvent.objects.order_by("-processed_at").first()
        processed_count = WebhookEvent.objects.filter(
            status=WebhookEvent.ProcessingStatus.PROCESSED
        ).count()

        configured = bool(effective_app_id and effective_secret)
        gateway_status = (
            "unconfigured"
            if not configured
            else ("enabled" if config.is_enabled else "disabled")
        )

        effective_env = (
            config.environment
            if (config.app_id and db_secret)
            else getattr(settings, "CASHFREE_ENV", config.environment).strip().upper()
        )
        return {
            "provider": config.provider,
            "is_enabled": config.is_enabled,
            "environment": effective_env,
            "api_version": config.api_version or getattr(settings, "CASHFREE_API_VERSION", "2025-01-01"),
            "app_id": effective_app_id,
            "app_id_source": "database" if config.app_id else ("environment" if env_app_id else "unconfigured"),
            "has_secret_key": bool(effective_secret),
            "secret_key_masked": mask_secret(effective_secret),
            "secret_key_source": "database" if db_secret else ("environment" if env_secret else "unconfigured"),
            "has_webhook_secret": bool(effective_webhook_secret),
            "webhook_secret_masked": mask_secret(effective_webhook_secret),
            "gateway_status": gateway_status,
            "webhook_status": {
                "configured": bool(effective_webhook_secret),
                "endpoint": "/api/payments/cashfree/webhook",
                "v1_endpoint": "/api/v1/payments/cashfree/webhook/",
                "total_events_processed": processed_count,
                "last_event_at": last_webhook.processed_at.isoformat() if last_webhook else None,
                "last_event_status": last_webhook.status if last_webhook else None,
            },
            "last_successful_payment_at": last_success_at,
            "last_tested_at": config.last_tested_at.isoformat() if config.last_tested_at else None,
            "last_test_status": config.last_test_status,
            "last_test_message": config.last_test_message,
            "updated_at": config.updated_at.isoformat() if config.updated_at else None,
        }

    def get(self, request):
        config = self._get_or_create_config()
        return Response(self._serialize_config(config))

    def patch(self, request):
        config = self._get_or_create_config()
        data = request.data
        changed_fields: list[str] = []

        if "is_enabled" in data:
            config.is_enabled = bool(data["is_enabled"])
            changed_fields.append("is_enabled")

        if "environment" in data:
            env = str(data["environment"]).strip().upper()
            if env not in (
                PaymentGatewayConfig.Environment.SANDBOX,
                PaymentGatewayConfig.Environment.PRODUCTION,
            ):
                return Response(
                    {"detail": "environment must be SANDBOX or PRODUCTION."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            config.environment = env
            changed_fields.append("environment")

        if "api_version" in data:
            api_ver = str(data["api_version"] or "").strip()
            if api_ver:
                config.api_version = api_ver[:20]
                changed_fields.append("api_version")

        if "app_id" in data:
            config.app_id = str(data["app_id"] or "").strip()
            changed_fields.append("app_id")

        if "secret_key" in data:
            raw_secret = str(data["secret_key"] or "").strip()
            if raw_secret and "•" not in raw_secret:
                config.set_secret_key(raw_secret)
                changed_fields.append("secret_key_updated")

        # Validate environment matches secret key prefix before saving
        effective_secret = config.get_secret_key() or getattr(settings, "CASHFREE_SECRET_KEY", "")
        if config.environment == PaymentGatewayConfig.Environment.PRODUCTION and effective_secret.startswith("cfsk_ma_test_"):
            return Response(
                {"detail": "Cannot save PRODUCTION environment with a Sandbox secret key (cfsk_ma_test_...)."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if config.environment == PaymentGatewayConfig.Environment.SANDBOX and effective_secret.startswith("cfsk_ma_prod_"):
            return Response(
                {"detail": "Cannot save SANDBOX environment with a Production secret key (cfsk_ma_prod_...)."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if "webhook_secret" in data:
            raw_wh = str(data["webhook_secret"] or "").strip()
            if raw_wh and "•" not in raw_wh:
                config.set_webhook_secret(raw_wh)
                changed_fields.append("webhook_secret_updated")

        config.updated_by = request.user
        config.save()

        log_audit_event(
            actor=request.user,
            action="payment_gateway.cashfree_updated",
            target_model="PaymentGatewayConfig",
            target_id=str(config.id),
            changes={
                "fields": changed_fields,
                "is_enabled": config.is_enabled,
                "environment": config.environment,
            },
            request=request,
        )
        return Response(self._serialize_config(config))


class AdminCashfreeTestConnectionView(APIView):
    """Test Cashfree API credentials server-side without revealing secrets."""

    permission_classes = [require_admin_permission("settings.edit")]

    def post(self, request):
        config, _ = PaymentGatewayConfig.objects.get_or_create(
            provider=PaymentGatewayConfig.Provider.CASHFREE,
            defaults={
                "is_enabled": True,
                "environment": (
                    PaymentGatewayConfig.Environment.PRODUCTION
                    if getattr(settings, "CASHFREE_ENV", "SANDBOX").strip().upper() == "PRODUCTION"
                    else PaymentGatewayConfig.Environment.SANDBOX
                ),
            },
        )
        env = str(request.data.get("environment") or "").strip().upper() or None
        api_version = str(request.data.get("api_version") or "").strip() or None
        app_id = str(request.data.get("app_id") or "").strip() or None
        raw_secret = str(request.data.get("secret_key") or "").strip()
        secret_key = raw_secret if (raw_secret and "•" not in raw_secret) else None

        cf_client = CashfreeClient(
            env=env, app_id=app_id, secret_key=secret_key, api_version=api_version
        )
        ok, message = cf_client.test_connection()

        config.last_tested_at = timezone.now()
        config.last_test_status = "success" if ok else "failed"
        config.last_test_message = message[:255]
        config.save(update_fields=["last_tested_at", "last_test_status", "last_test_message", "updated_at"])

        log_audit_event(
            actor=request.user,
            action="payment_gateway.cashfree_tested",
            target_model="PaymentGatewayConfig",
            target_id=str(config.id),
            changes={"ok": ok, "environment": cf_client.env},
            request=request,
        )
        return Response(
            {
                "ok": ok,
                "message": message,
                "environment": cf_client.env,
                "tested_at": config.last_tested_at.isoformat(),
            },
            status=status.HTTP_200_OK if ok else status.HTTP_400_BAD_REQUEST,
        )
