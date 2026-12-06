from rest_framework import serializers

from apps.cart.models import Cart, CartItem


class CartItemSerializer(serializers.ModelSerializer):
    variant_id = serializers.UUIDField(source="variant.id", read_only=True)
    sku = serializers.CharField(source="variant.sku", read_only=True)
    variant_name = serializers.CharField(source="variant.name", read_only=True)
    product_name = serializers.CharField(source="variant.product.name", read_only=True)
    product_slug = serializers.SlugField(source="variant.product.slug", read_only=True)
    unit_price = serializers.DecimalField(
        source="variant.effective_price", max_digits=12, decimal_places=2, read_only=True
    )
    line_subtotal = serializers.SerializerMethodField()
    available_quantity = serializers.SerializerMethodField()

    class Meta:
        model = CartItem
        fields = [
            "id",
            "variant_id",
            "sku",
            "variant_name",
            "product_name",
            "product_slug",
            "unit_price",
            "quantity",
            "line_subtotal",
            "available_quantity",
        ]

    def get_line_subtotal(self, obj):
        return str(obj.variant.effective_price * obj.quantity)

    def get_available_quantity(self, obj):
        inv = getattr(obj.variant, "inventory", None)
        return inv.available_quantity if inv else 0


class CartSerializer(serializers.ModelSerializer):
    items = CartItemSerializer(many=True, read_only=True)

    class Meta:
        model = Cart
        fields = ["id", "items", "updated_at"]
