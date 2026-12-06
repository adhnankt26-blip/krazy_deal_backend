import json
from decimal import Decimal

from django.shortcuts import get_object_or_404
from rest_framework import generics, serializers, status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import require_admin_permission
from apps.accounts.services import log_audit_event
from apps.payments.cashfree import CashfreeClient
from apps.payments.models import Payment
from apps.payments.services import (
    initiate_refund,
    mark_payment_failed,
    mark_payment_success,
    verify_payment_with_cashfree,
)


class PaymentSerializer(serializers.ModelSerializer):
    order_number = serializers.CharField(source="order.order_number", read_only=True)

    class Meta:
        model = Payment
        fields = [
            "id",
            "order",
            "order_number",
            "cashfree_order_id",
            "cashfree_payment_id",
            "amount",
            "currency",
            "status",
            "payment_method",
            "verified_at",
            "created_at",
        ]


class CashfreeVerifyView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        cf_order_id = request.data.get("cashfree_order_id", "").strip()
        if not cf_order_id:
            return Response(
                {"detail": "cashfree_order_id is required."}, status=status.HTTP_400_BAD_REQUEST
            )
        payment = verify_payment_with_cashfree(cashfree_order_id=cf_order_id)
        return Response(PaymentSerializer(payment).data)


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
            return Response({"detail": "Invalid webhook signature."}, status=status.HTTP_401_UNAUTHORIZED)

        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except Exception:
            return Response({"detail": "Invalid JSON."}, status=status.HTTP_400_BAD_REQUEST)

        data = payload.get("data", {})
        order_info = data.get("order", {})
        payment_info = data.get("payment", {})

        cf_order_id = order_info.get("order_id")
        if not cf_order_id:
            return Response({"detail": "Missing order_id."}, status=status.HTTP_400_BAD_REQUEST)

        payment = Payment.objects.filter(cashfree_order_id=cf_order_id).first()
        if not payment:
            return Response({"detail": "Payment not found."}, status=status.HTTP_404_NOT_FOUND)

        event_type = payload.get("type", "")
        pay_status = payment_info.get("payment_status", "")

        if event_type == "PAYMENT_SUCCESS_WEBHOOK" or pay_status == "SUCCESS":
            mark_payment_success(
                payment=payment,
                cf_payment_id=str(payment_info.get("cf_payment_id", "")),
                payment_method=str(payment_info.get("payment_group", "")),
                raw_payload=payload,
            )
        elif event_type in ("PAYMENT_FAILED_WEBHOOK", "PAYMENT_USER_DROPPED_WEBHOOK") or pay_status == "FAILED":
            mark_payment_failed(payment=payment, raw_payload=payload)

        return Response({"status": "processed"}, status=status.HTTP_200_OK)


class AdminPaymentListView(generics.ListAPIView):
    queryset = Payment.objects.select_related("order").all().order_by("-created_at")
    serializer_class = PaymentSerializer
    permission_classes = [require_admin_permission("payments.view")]
    filterset_fields = ["status"]
    search_fields = ["cashfree_order_id", "cashfree_payment_id", "order__order_number"]


class AdminRefundView(APIView):
    permission_classes = [require_admin_permission("payments.refund")]

    def post(self, request, pk):
        payment = get_object_or_404(Payment, pk=pk)
        amount = Decimal(str(request.data.get("amount", payment.amount)))
        reason = str(request.data.get("reason", "Admin refund")).strip()
        refund = initiate_refund(payment=payment, amount=amount, reason=reason)
        log_audit_event(
            actor=request.user,
            action="payment.refund_initiated",
            target_model="Payment",
            target_id=str(payment.id),
            changes={"refund_id": refund.cashfree_refund_id, "amount": str(amount)},
            request=request,
        )
        return Response(
            {
                "id": str(refund.id),
                "cashfree_refund_id": refund.cashfree_refund_id,
                "amount": str(refund.amount),
                "status": refund.status,
            },
            status=status.HTTP_201_CREATED,
        )
