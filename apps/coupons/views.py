from rest_framework import serializers, viewsets

from apps.accounts.permissions import require_admin_permission
from apps.coupons.models import Coupon


class AdminCouponSerializer(serializers.ModelSerializer):
    class Meta:
        model = Coupon
        fields = [
            "id",
            "code",
            "description",
            "discount_type",
            "discount_value",
            "min_order_value",
            "max_discount",
            "usage_limit",
            "used_count",
            "valid_from",
            "valid_to",
            "is_active",
            "applicable_products",
            "applicable_categories",
            "created_at",
        ]
        read_only_fields = ["id", "used_count", "created_at"]


class AdminCouponViewSet(viewsets.ModelViewSet):
    queryset = Coupon.objects.all().order_by("-created_at")
    serializer_class = AdminCouponSerializer
    permission_classes = [require_admin_permission("coupons.manage")]
    search_fields = ["code", "description"]
