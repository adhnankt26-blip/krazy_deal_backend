import csv

from django.conf import settings
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import generics, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import require_admin_permission
from apps.accounts.services import log_audit_event
from apps.customers.models import Address
from apps.inventory.services import commit_reserved_stock
from apps.notifications.models import Notification
from apps.orders.models import Order
from apps.orders.serializers import (
    BuyNowCreateOrderSerializer,
    BuyNowPreviewSerializer,
    CheckoutCreateOrderSerializer,
    OrderSerializer,
)
from apps.orders.services import (
    cancel_order,
    create_buy_now_order,
    create_order_from_cart,
    preview_buy_now,
    request_order_return,
)
from apps.payments.cashfree import CashfreeError
from apps.payments.services import initiate_cashfree_payment


def _address_to_snapshot(addr: Address) -> dict:
    return {
        "full_name": addr.full_name,
        "phone": addr.phone,
        "address_line_1": addr.address_line_1,
        "address_line_2": addr.address_line_2,
        "landmark": addr.landmark,
        "city": addr.city,
        "state": addr.state,
        "pincode": addr.pincode,
        "country": addr.country,
    }


class CheckoutCreateOrderView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_scope = "checkout"

    def post(self, request):
        serializer = CheckoutCreateOrderSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        if data.get("shipping_address_id"):
            addr = get_object_or_404(Address, pk=data["shipping_address_id"], user=request.user)
            shipping_snap = _address_to_snapshot(addr)
        elif data.get("shipping_address"):
            shipping_snap = data["shipping_address"]
        else:
            return Response(
                {"detail": "Either shipping_address_id or shipping_address is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if data.get("billing_address_id"):
            b_addr = get_object_or_404(Address, pk=data["billing_address_id"], user=request.user)
            billing_snap = _address_to_snapshot(b_addr)
        else:
            billing_snap = data.get("billing_address") or shipping_snap

        payment_method = data.get("payment_method", "cashfree")
        delivery_type = data.get("delivery_type", "normal")
        note = data.get("customer_note", "")
        if delivery_type == "express":
            note = f"{note} [Delivery: Express Priority Dispatch (24-48 hrs)]".strip()
        if payment_method == "cod":
            note = f"{note} [Payment: Cash on Delivery]".strip()

        order = create_order_from_cart(
            user=request.user,
            shipping_address=shipping_snap,
            billing_address=billing_snap,
            customer_note=note,
            delivery_type=delivery_type,
        )

        if payment_method == "cod":
            order.status = Order.OrderStatus.CONFIRMED
            order.save(update_fields=["status", "updated_at"])
            items = list(order.items.values_list("variant_id", "quantity"))
            commit_reserved_stock(items=items, reference_id=order.order_number, actor=request.user)
            Notification.objects.create(
                user=request.user,
                channel=Notification.Channel.IN_APP,
                event_type="order.cod_confirmed",
                title="Order Confirmed (COD)",
                message=f"Cash on Delivery order {order.order_number} confirmed.",
                metadata={"order_number": order.order_number},
            )
            return Response(
                {"order": OrderSerializer(order).data, "payment": {"method": "cod"}},
                status=status.HTTP_201_CREATED,
            )

        payment_data = None
        if data.get("initiate_payment", True):
            try:
                payment = initiate_cashfree_payment(
                    order=order,
                    return_url=data.get("return_url", "http://localhost:3000/account"),
                )
                payment_data = {
                    "cashfree_order_id": payment.cashfree_order_id,
                    "payment_session_id": payment.payment_session_id,
                    "cashfree_env": (
                        "production"
                        if getattr(settings, "CASHFREE_ENV", "SANDBOX").upper() == "PRODUCTION"
                        else "sandbox"
                    ),
                    "amount": str(payment.amount),
                    "currency": payment.currency,
                }
            except CashfreeError as exc:
                payment_data = {"error": str(exc)}

        return Response(
            {"order": OrderSerializer(order).data, "payment": payment_data},
            status=status.HTTP_201_CREATED,
        )


class BuyNowPreviewView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = BuyNowPreviewSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        d = serializer.validated_data
        result = preview_buy_now(
            variant_id=d["variant_id"],
            quantity=d["quantity"],
            coupon_code=d.get("coupon_code", ""),
            shipping_state=d.get("shipping_state", ""),
            delivery_type=d.get("delivery_type", "normal"),
        )
        return Response(result)


class BuyNowCreateOrderView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_scope = "checkout"

    def post(self, request):
        serializer = BuyNowCreateOrderSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        if data.get("shipping_address_id"):
            addr = get_object_or_404(Address, pk=data["shipping_address_id"], user=request.user)
            shipping_snap = _address_to_snapshot(addr)
        elif data.get("shipping_address"):
            shipping_snap = data["shipping_address"]
        else:
            return Response(
                {"detail": "Either shipping_address_id or shipping_address is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if data.get("billing_address_id"):
            b_addr = get_object_or_404(Address, pk=data["billing_address_id"], user=request.user)
            billing_snap = _address_to_snapshot(b_addr)
        else:
            billing_snap = data.get("billing_address") or shipping_snap

        payment_method = data.get("payment_method", "cashfree")
        delivery_type = data.get("delivery_type", "normal")
        note = data.get("customer_note", "")
        if delivery_type == "express":
            note = f"{note} [Delivery: Express Priority Dispatch (24-48 hrs)]".strip()
        if payment_method == "cod":
            note = f"{note} [Payment: Cash on Delivery]".strip()

        order = create_buy_now_order(
            user=request.user,
            variant_id=data["variant_id"],
            quantity=data["quantity"],
            shipping_address=shipping_snap,
            billing_address=billing_snap,
            customer_note=note,
            coupon_code=data.get("coupon_code", ""),
            delivery_type=delivery_type,
        )

        if payment_method == "cod":
            order.status = Order.OrderStatus.CONFIRMED
            order.save(update_fields=["status", "updated_at"])
            items = list(order.items.values_list("variant_id", "quantity"))
            commit_reserved_stock(items=items, reference_id=order.order_number, actor=request.user)
            Notification.objects.create(
                user=request.user,
                channel=Notification.Channel.IN_APP,
                event_type="order.cod_confirmed",
                title="Order Confirmed (COD)",
                message=f"Cash on Delivery order {order.order_number} confirmed.",
                metadata={"order_number": order.order_number},
            )
            return Response(
                {"order": OrderSerializer(order).data, "payment": {"method": "cod"}},
                status=status.HTTP_201_CREATED,
            )

        payment_data = None
        if data.get("initiate_payment", True):
            try:
                payment = initiate_cashfree_payment(
                    order=order,
                    return_url=data.get("return_url", "http://localhost:3000/account"),
                )
                payment_data = {
                    "cashfree_order_id": payment.cashfree_order_id,
                    "payment_session_id": payment.payment_session_id,
                    "cashfree_env": (
                        "production"
                        if getattr(settings, "CASHFREE_ENV", "SANDBOX").upper() == "PRODUCTION"
                        else "sandbox"
                    ),
                    "amount": str(payment.amount),
                    "currency": payment.currency,
                }
            except CashfreeError as exc:
                payment_data = {"error": str(exc)}

        return Response(
            {"order": OrderSerializer(order).data, "payment": payment_data},
            status=status.HTTP_201_CREATED,
        )


class CustomerOrderListView(generics.ListAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = OrderSerializer

    def get_queryset(self):
        return (
            Order.objects.filter(user=self.request.user)
            .select_related("shipment")
            .prefetch_related("items")
            .order_by("-created_at")
        )


class CustomerOrderDetailView(generics.RetrieveAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = OrderSerializer
    lookup_field = "order_number"

    def get_queryset(self):
        return Order.objects.filter(user=self.request.user).prefetch_related("items")


class CustomerOrderCancelView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, order_number):
        order = get_object_or_404(Order, order_number=order_number, user=request.user)
        reason = str(request.data.get("reason", "Cancelled by customer")).strip()
        updated = cancel_order(order=order, reason=reason, actor=request.user)
        return Response(OrderSerializer(updated).data)


class CustomerOrderReturnView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, order_number):
        order = get_object_or_404(Order, order_number=order_number, user=request.user)
        reason = str(request.data.get("reason", "Return requested by customer")).strip()
        updated = request_order_return(order=order, reason=reason, actor=request.user)
        return Response(OrderSerializer(updated).data)


class AdminOrderListView(generics.ListAPIView):
    serializer_class = OrderSerializer
    permission_classes = [require_admin_permission("orders.view")]
    filterset_fields = ["status", "payment_status"]
    search_fields = ["order_number", "user__email", "user__phone", "user__full_name"]

    def get_queryset(self):
        qs = (
            Order.objects.select_related("user", "shipment")
            .prefetch_related("items")
            .order_by("-created_at")
        )
        start_date = self.request.query_params.get("start_date")
        end_date = self.request.query_params.get("end_date")
        if start_date:
            qs = qs.filter(created_at__date__gte=start_date)
        if end_date:
            qs = qs.filter(created_at__date__lte=end_date)
        return qs


class AdminOrderStatusUpdateView(APIView):
    permission_classes = [require_admin_permission("orders.manage")]

    def patch(self, request, pk):
        order = get_object_or_404(Order, pk=pk)
        new_status = request.data.get("status")
        if new_status not in dict(Order.OrderStatus.choices):
            return Response({"detail": "Invalid order status."}, status=status.HTTP_400_BAD_REQUEST)
        old_status = order.status
        if new_status == Order.OrderStatus.CANCELLED:
            order = cancel_order(
                order=order,
                reason=request.data.get("reason", "Cancelled by admin"),
                actor=request.user,
            )
        else:
            order.status = new_status
            order.save(update_fields=["status", "updated_at"])

        log_audit_event(
            actor=request.user,
            action="order.status_updated",
            target_model="Order",
            target_id=str(order.id),
            changes={"from": old_status, "to": new_status},
            request=request,
        )
        return Response(OrderSerializer(order).data)


class AdminOrderExportCSVView(APIView):
    permission_classes = [require_admin_permission("orders.view")]

    def get(self, request):
        qs = Order.objects.select_related("user", "shipment").order_by("-created_at")
        start_date = request.query_params.get("start_date")
        end_date = request.query_params.get("end_date")
        status_filter = request.query_params.get("status")
        payment_filter = request.query_params.get("payment_status")
        if start_date:
            qs = qs.filter(created_at__date__gte=start_date)
        if end_date:
            qs = qs.filter(created_at__date__lte=end_date)
        if status_filter:
            qs = qs.filter(status=status_filter)
        if payment_filter:
            qs = qs.filter(payment_status=payment_filter)

        response = HttpResponse(content_type="text/csv")
        response["Content-Disposition"] = 'attachment; filename="krazydeal_orders.csv"'
        writer = csv.writer(response)
        writer.writerow([
            "Order Number",
            "Date",
            "Customer Name",
            "Customer Email",
            "Order Status",
            "Payment Status",
            "Subtotal",
            "Discount",
            "Tax",
            "Shipping",
            "Grand Total",
            "Courier",
            "Tracking ID",
        ])
        for o in qs:
            ship = getattr(o, "shipment", None)
            writer.writerow([
                o.order_number,
                o.created_at.strftime("%Y-%m-%d %H:%M"),
                o.user.full_name,
                o.user.email,
                o.status,
                o.payment_status,
                o.subtotal,
                o.discount_total,
                o.tax_total,
                o.shipping_fee,
                o.grand_total,
                ship.courier_name if ship else "",
                ship.tracking_id if ship else "",
            ])
        return response
