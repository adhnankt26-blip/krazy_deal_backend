import json
from decimal import Decimal

from django.conf import settings
from django.shortcuts import get_object_or_404
from rest_framework import generics, serializers, status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import require_admin_permission
from apps.accounts.services import log_audit_event
from apps.payments.cashfree import CashfreeClient, CashfreeError
from apps.payments.models import Payment, Refund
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
            "payment_method",
            "verified_at",
            "created_at",
            "updated_at",
            "refunds",
        ]


class CashfreeVerifyView(APIView):
    permission_classes = [IsAuthenticated]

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
                    if getattr(settings, "CASHFREE_ENV", "SANDBOX").strip().upper() == "PRODUCTION"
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
