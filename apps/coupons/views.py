from django.db.models import F, Q
from django.utils import timezone
from rest_framework import generics, serializers, viewsets
from rest_framework.permissions import AllowAny

from apps.accounts.permissions import require_admin_permission
from apps.coupons.models import Coupon


class PublicCouponSerializer(serializers.ModelSerializer):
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
            "valid_to",
        ]


class PublicCouponListView(generics.ListAPIView):
    """List currently active, non-expired, non-exhausted coupons for shoppers."""

    serializer_class = PublicCouponSerializer
    permission_classes = [AllowAny]
    pagination_class = None

    def get_queryset(self):
        now = timezone.now()
        return (
            Coupon.objects.filter(is_active=True, valid_from__lte=now, valid_to__gte=now)
            .filter(Q(usage_limit__isnull=True) | Q(used_count__lt=F("usage_limit")))
            .order_by("-created_at")
        )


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
