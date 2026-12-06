from django.db.models import F
from rest_framework import generics, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import require_admin_permission
from apps.accounts.services import log_audit_event
from apps.inventory.models import Inventory, StockMovement
from apps.inventory.serializers import (
    InventorySerializer,
    StockAdjustSerializer,
    StockMovementSerializer,
)
from apps.inventory.services import adjust_stock


class AdminInventoryListView(generics.ListAPIView):
    serializer_class = InventorySerializer
    permission_classes = [require_admin_permission("inventory.view")]
    search_fields = ["variant__sku", "variant__product__name"]

    def get_queryset(self):
        qs = Inventory.objects.select_related("variant__product").all().order_by("quantity_on_hand")
        if self.request.query_params.get("low_stock") == "true":
            qs = qs.filter(
                quantity_on_hand__lte=F("reserved_quantity") + F("low_stock_threshold")
            )
        return qs


class AdminStockAdjustView(APIView):
    permission_classes = [require_admin_permission("inventory.adjust")]

    def post(self, request):
        serializer = StockAdjustSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        inv = adjust_stock(
            variant_id=data["variant_id"],
            delta=data["delta"],
            reason=data["reason"],
            note=data["note"],
            actor=request.user,
        )
        log_audit_event(
            actor=request.user,
            action="inventory.adjusted",
            target_model="Inventory",
            target_id=str(inv.id),
            changes={"sku": inv.variant.sku, "delta": data["delta"], "new_qty": inv.quantity_on_hand},
            request=request,
        )
        return Response(InventorySerializer(inv).data, status=status.HTTP_200_OK)


class AdminStockMovementListView(generics.ListAPIView):
    queryset = StockMovement.objects.select_related("inventory__variant", "created_by").all()
    serializer_class = StockMovementSerializer
    permission_classes = [require_admin_permission("inventory.view")]
    filterset_fields = ["reason"]
    search_fields = ["inventory__variant__sku", "reference_id"]
