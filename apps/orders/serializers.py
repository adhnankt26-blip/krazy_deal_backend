from rest_framework import serializers

from apps.orders.models import Order, OrderItem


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


class OrderSerializer(serializers.ModelSerializer):
    items = OrderItemSerializer(many=True, read_only=True)
    customer_email = serializers.EmailField(source="user.email", read_only=True)
    customer_name = serializers.CharField(source="user.full_name", read_only=True)
    shipment_info = serializers.SerializerMethodField()
    refunds = serializers.SerializerMethodField()

    class Meta:
        model = Order
        fields = [
            "id",
            "order_number",
            "customer_email",
            "customer_name",
            "status",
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
            "refunds",
            "items",
            "created_at",
            "updated_at",
        ]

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
