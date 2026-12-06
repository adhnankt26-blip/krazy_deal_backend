from rest_framework import serializers

from apps.inventory.models import Inventory, StockMovement


class InventorySerializer(serializers.ModelSerializer):
    sku = serializers.CharField(source="variant.sku", read_only=True)
    variant_name = serializers.CharField(source="variant.name", read_only=True)
    product_name = serializers.CharField(source="variant.product.name", read_only=True)
    available_quantity = serializers.IntegerField(read_only=True)
    is_low_stock = serializers.BooleanField(read_only=True)

    class Meta:
        model = Inventory
        fields = [
            "id",
            "variant",
            "sku",
            "variant_name",
            "product_name",
            "quantity_on_hand",
            "reserved_quantity",
            "available_quantity",
            "low_stock_threshold",
            "is_low_stock",
            "updated_at",
        ]


class StockAdjustSerializer(serializers.Serializer):
    variant_id = serializers.UUIDField()
    delta = serializers.IntegerField()
    reason = serializers.ChoiceField(choices=StockMovement.Reason.choices)
    note = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class StockMovementSerializer(serializers.ModelSerializer):
    sku = serializers.CharField(source="inventory.variant.sku", read_only=True)
    actor_email = serializers.EmailField(source="created_by.email", read_only=True, default=None)

    class Meta:
        model = StockMovement
        fields = [
            "id",
            "sku",
            "delta",
            "reason",
            "reference_id",
            "note",
            "actor_email",
            "created_at",
        ]
