from rest_framework import serializers

from apps.orders.models import Order, OrderItem, OrderStatusHistory


class OrderItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = OrderItem
        fields = [
            "id",
            "product_name_snapshot",
            "variant_name_snapshot",
            "sku_snapshot",
            "hsn_snapshot",
            "gst_rate_snapshot",
            "unit_price",
            "quantity",
            "tax_amount",
            "line_total",
        ]


class OrderStatusHistorySerializer(serializers.ModelSerializer):
    class Meta:
        model = OrderStatusHistory
        fields = [
            "id",
            "previous_status",
            "new_status",
            "updated_by_label",
            "notes",
            "created_at",
        ]


class OrderSerializer(serializers.ModelSerializer):
    items = OrderItemSerializer(many=True, read_only=True)
    status_history = OrderStatusHistorySerializer(many=True, read_only=True)
    customer_email = serializers.EmailField(source="user.email", read_only=True)
    customer_name = serializers.CharField(source="user.full_name", read_only=True)
    customer_phone = serializers.SerializerMethodField()
    shipment_info = serializers.SerializerMethodField()
    payment_info = serializers.SerializerMethodField()
    refunds = serializers.SerializerMethodField()
    refund_requests = serializers.SerializerMethodField()

    class Meta:
        model = Order
        fields = [
            "id",
            "order_number",
            "customer_email",
            "customer_name",
            "customer_phone",
            "status",
            "payment_method",
            "payment_status",
            "coupon_code_snapshot",
            "subtotal",
            "discount_total",
            "cgst_total",
            "sgst_total",
            "igst_total",
            "tax_total",
            "shipping_fee",
            "grand_total",
            "shipping_address_snapshot",
            "billing_address_snapshot",
            "customer_note",
            "cancellation_reason",
            "shipment_info",
            "payment_info",
            "status_history",
            "refunds",
            "refund_requests",
            "items",
            "created_at",
            "updated_at",
        ]

    def get_customer_phone(self, obj):
        if getattr(obj.user, "phone", None):
            return obj.user.phone
        snap = obj.shipping_address_snapshot or {}
        return snap.get("phone", "")

    def get_refunds(self, obj):
        return [
            {
                "id": str(r.id),
                "cashfree_refund_id": r.cashfree_refund_id,
                "amount": str(r.amount),
                "reason": r.reason,
                "status": r.status,
                "processed_at": r.processed_at,
                "created_at": r.created_at,
            }
            for r in obj.refunds.all()
        ]

    def get_refund_requests(self, obj):
        return [
            {
                "id": str(rr.id),
                "request_type": rr.request_type,
                "requested_amount": str(rr.requested_amount),
                "approved_amount": str(rr.approved_amount) if rr.approved_amount is not None else None,
                "reason": rr.reason,
                "admin_notes": rr.admin_notes,
                "status": rr.status,
                "reviewed_at": rr.reviewed_at,
                "created_at": rr.created_at,
                "cashfree_refund_id": rr.refund.cashfree_refund_id if rr.refund else None,
                "refund_status": rr.refund.status if rr.refund else None,
            }
            for rr in obj.refund_requests.all()
        ]

    def get_shipment_info(self, obj):
        shipment = getattr(obj, "shipment", None)
        if not shipment:
            return None
        return {
            "id": str(shipment.id),
            "courier_name": shipment.courier_name,
            "tracking_id": shipment.tracking_id,
            "tracking_url": shipment.tracking_url,
            "status": shipment.status,
            "shipped_at": shipment.shipped_at,
            "estimated_delivery_date": shipment.estimated_delivery_date,
            "delivered_at": shipment.delivered_at,
        }

    def get_payment_info(self, obj):
        payments = list(obj.payments.all())
        if not payments:
            return None
        chosen = next(
            (p for p in payments if p.status in ("success", "partially_refunded", "refunded")),
            payments[0],
        )
        return {
            "cashfree_order_id": chosen.cashfree_order_id,
            "cashfree_payment_id": chosen.cashfree_payment_id,
            "transaction_reference": chosen.transaction_reference,
            "payment_method": chosen.payment_method,
            "status": chosen.status,
            "verified_at": chosen.verified_at,
        }


class CheckoutCreateOrderSerializer(serializers.Serializer):
    shipping_address_id = serializers.UUIDField(required=False)
    billing_address_id = serializers.UUIDField(required=False)
    shipping_address = serializers.DictField(required=False)
    billing_address = serializers.DictField(required=False)
    customer_note = serializers.CharField(required=False, allow_blank=True, default="")
    return_url = serializers.URLField(required=False, default="http://localhost:3000/account")
    payment_method = serializers.ChoiceField(
        choices=["cashfree", "cod"], required=False, default="cashfree"
    )
    delivery_type = serializers.ChoiceField(
        choices=["normal", "express"], required=False, default="normal"
    )


class BuyNowPreviewSerializer(serializers.Serializer):
    variant_id = serializers.UUIDField()
    quantity = serializers.IntegerField(min_value=1, default=1)
    coupon_code = serializers.CharField(required=False, allow_blank=True, default="")
    shipping_state = serializers.CharField(required=False, allow_blank=True, default="")
    delivery_type = serializers.ChoiceField(
        choices=["normal", "express"], required=False, default="normal"
    )


class BuyNowCreateOrderSerializer(CheckoutCreateOrderSerializer):
    variant_id = serializers.UUIDField()
    quantity = serializers.IntegerField(min_value=1, default=1)
    coupon_code = serializers.CharField(required=False, allow_blank=True, default="")
