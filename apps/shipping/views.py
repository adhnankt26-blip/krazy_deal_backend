import hashlib
import os

from django.conf import settings
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime
from rest_framework import generics, serializers, status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import require_admin_permission
from apps.accounts.services import log_audit_event
from apps.core.email import send_email_async
from apps.notifications.models import Notification
from apps.orders.models import Order
from apps.orders.services import record_order_status_history, transition_order_status
from apps.shipping.models import Shipment, ShippingWebhookEvent, TrackingEvent


class TrackingEventSerializer(serializers.ModelSerializer):
    class Meta:
        model = TrackingEvent
        fields = ["id", "status", "location", "description", "event_time"]


class ShipmentSerializer(serializers.ModelSerializer):
    tracking_events = TrackingEventSerializer(many=True, read_only=True)
    order_number = serializers.CharField(source="order.order_number", read_only=True)

    class Meta:
        model = Shipment
        fields = [
            "id",
            "order",
            "order_number",
            "courier_name",
            "tracking_id",
            "tracking_url",
            "status",
            "shipped_at",
            "estimated_delivery_date",
            "delivered_at",
            "tracking_events",
        ]


class AdminCreateShipmentView(APIView):
    permission_classes = [require_admin_permission("orders.manage")]

    def post(self, request, order_id):
        order = get_object_or_404(Order, pk=order_id)
        courier_name = str(request.data.get("courier_name", "")).strip()
        tracking_id = str(request.data.get("tracking_id", "")).strip()
        tracking_url = str(request.data.get("tracking_url", "")).strip()
        shipped_at_raw = request.data.get("shipped_at")
        est_delivery_raw = request.data.get("estimated_delivery_date")

        if not courier_name or not tracking_id:
            return Response(
                {"detail": "courier_name and tracking_id are required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        now = timezone.now()
        shipped_at = parse_datetime(str(shipped_at_raw)) if shipped_at_raw else None
        if not shipped_at and shipped_at_raw:
            d = parse_date(str(shipped_at_raw))
            if d:
                shipped_at = timezone.make_aware(timezone.datetime.combine(d, timezone.datetime.min.time()))
        shipped_at = shipped_at or now
        estimated_delivery_date = parse_date(str(est_delivery_raw)) if est_delivery_raw else None

        existing_shipment = getattr(order, "shipment", None)
        already_notified = bool(
            existing_shipment
            and existing_shipment.tracking_id == tracking_id
            and existing_shipment.courier_name == courier_name
        )

        shipment, _ = Shipment.objects.update_or_create(
            order=order,
            defaults={
                "courier_name": courier_name,
                "tracking_id": tracking_id,
                "tracking_url": tracking_url,
                "status": Shipment.Status.SHIPPED,
                "shipped_at": shipped_at,
                "estimated_delivery_date": estimated_delivery_date,
            },
        )
        TrackingEvent.objects.create(
            shipment=shipment,
            status="Shipped",
            description=f"Dispatched via {courier_name} (AWB: {tracking_id})",
            event_time=shipped_at,
        )

        if order.status != Order.OrderStatus.SHIPPED:
            old_status = order.status
            order.status = Order.OrderStatus.SHIPPED
            order.save(update_fields=["status", "updated_at"])
            actor_name = getattr(request.user, "full_name", "") or getattr(request.user, "email", "Admin")
            record_order_status_history(
                order=order,
                previous_status=old_status,
                new_status=Order.OrderStatus.SHIPPED,
                actor=request.user,
                updated_by_label=f"Admin ({actor_name})",
                notes=f"Shipped via {courier_name} (AWB: {tracking_id})",
            )

        if not already_notified:
            Notification.objects.create(
                user=order.user,
                channel=Notification.Channel.IN_APP,
                event_type="order.shipped",
                title="Order Shipped",
                message=f"Order {order.order_number} shipped via {courier_name}. Tracking ID: {tracking_id}",
                metadata={"order_number": order.order_number, "tracking_id": tracking_id},
            )
            send_email_async(
                subject=f"KrazyDeal Order {order.order_number} Shipped",
                message=(
                    f"Hi {order.user.full_name},\n\n"
                    f"Your order {order.order_number} has been shipped via {courier_name}.\n"
                    f"Tracking ID: {tracking_id}\n"
                    + (f"Track here: {tracking_url}\n" if tracking_url else "")
                ),
                recipient_list=[order.user.email],
            )
        log_audit_event(
            actor=request.user,
            action="shipment.created",
            target_model="Shipment",
            target_id=str(shipment.id),
            changes={"order": order.order_number, "courier": courier_name, "tracking_id": tracking_id},
            request=request,
        )
        return Response(ShipmentSerializer(shipment).data, status=status.HTTP_201_CREATED)


class AdminUpdateShipmentView(APIView):
    permission_classes = [require_admin_permission("orders.manage")]

    def patch(self, request, pk):
        shipment = get_object_or_404(Shipment, pk=pk)
        new_status = request.data.get("status", shipment.status)
        if new_status not in dict(Shipment.Status.choices):
            return Response({"detail": "Invalid shipment status."}, status=status.HTTP_400_BAD_REQUEST)

        now = timezone.now()
        shipment.status = new_status
        actor_name = getattr(request.user, "full_name", "") or getattr(request.user, "email", "Admin")
        if new_status == Shipment.Status.DELIVERED:
            shipment.delivered_at = now
            if shipment.order.status != Order.OrderStatus.DELIVERED:
                transition_order_status(
                    order=shipment.order,
                    new_status=Order.OrderStatus.DELIVERED,
                    actor=request.user,
                    updated_by_label=f"Admin ({actor_name})",
                    notes=request.data.get("description", "Shipment delivered"),
                    request=request,
                )
        elif new_status == Shipment.Status.OUT_FOR_DELIVERY:
            if shipment.order.status != Order.OrderStatus.OUT_FOR_DELIVERY:
                transition_order_status(
                    order=shipment.order,
                    new_status=Order.OrderStatus.OUT_FOR_DELIVERY,
                    actor=request.user,
                    updated_by_label=f"Admin ({actor_name})",
                    notes=request.data.get("description", "Out for delivery"),
                    request=request,
                )
        shipment.save()

        TrackingEvent.objects.create(
            shipment=shipment,
            status=new_status.replace("_", " ").title(),
            location=request.data.get("location", ""),
            description=request.data.get("description", f"Shipment status updated to {new_status}"),
            event_time=now,
        )
        return Response(ShipmentSerializer(shipment).data)


class ShiprocketWebhookView(APIView):
    """Idempotent webhook receiver for Shiprocket shipment status updates."""

    permission_classes = [AllowAny]

    @transaction.atomic
    def post(self, request):
        expected_token = getattr(settings, "SHIPROCKET_WEBHOOK_TOKEN", "") or os.environ.get(
            "SHIPROCKET_WEBHOOK_TOKEN", ""
        )
        if expected_token:
            provided = (
                request.headers.get("X-Api-Key")
                or request.headers.get("x-api-key")
                or request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
            )
            if provided != expected_token:
                return Response({"detail": "Invalid webhook token."}, status=status.HTTP_403_FORBIDDEN)

        payload = request.data if isinstance(request.data, dict) else {}
        awb = str(payload.get("awb") or payload.get("tracking_id") or "").strip()
        order_id_str = str(payload.get("order_id") or "").strip()
        raw_status = str(payload.get("current_status") or payload.get("shipment_status") or "").strip()
        event_id = str(
            payload.get("event_id")
            or hashlib.sha256(f"{awb}:{order_id_str}:{raw_status}:{payload.get('current_timestamp', '')}".encode()).hexdigest()
        )

        if ShippingWebhookEvent.objects.filter(event_id=event_id).exists():
            return Response({"status": "duplicate"})

        shipment = None
        if awb:
            shipment = Shipment.objects.select_related("order").filter(tracking_id=awb).first()
        if not shipment and order_id_str:
            shipment = Shipment.objects.select_related("order").filter(order__order_number=order_id_str).first()

        ShippingWebhookEvent.objects.create(
            event_id=event_id,
            provider="shiprocket",
            event_type=raw_status,
            tracking_id=awb,
            payload=payload,
        )

        if not shipment:
            return Response({"status": "ignored", "detail": "Shipment not found."})

        upper_status = raw_status.upper()
        mapped_ship_status = None
        mapped_order_status = None
        if "DELIVERED" in upper_status and "RTO" not in upper_status:
            mapped_ship_status = Shipment.Status.DELIVERED
            mapped_order_status = Order.OrderStatus.DELIVERED
        elif "OUT FOR DELIVERY" in upper_status:
            mapped_ship_status = Shipment.Status.OUT_FOR_DELIVERY
            mapped_order_status = Order.OrderStatus.OUT_FOR_DELIVERY
        elif "IN TRANSIT" in upper_status or "PICKED UP" in upper_status:
            mapped_ship_status = Shipment.Status.IN_TRANSIT
        elif "SHIPPED" in upper_status:
            mapped_ship_status = Shipment.Status.SHIPPED
            mapped_order_status = Order.OrderStatus.SHIPPED
        elif "CANCEL" in upper_status:
            mapped_ship_status = Shipment.Status.FAILED

        now = timezone.now()
        if mapped_ship_status:
            shipment.status = mapped_ship_status
            if mapped_ship_status == Shipment.Status.DELIVERED:
                shipment.delivered_at = shipment.delivered_at or now
            shipment.save()

        TrackingEvent.objects.create(
            shipment=shipment,
            status=raw_status or "Update",
            location=str(payload.get("current_location") or ""),
            description=str(payload.get("etd") or f"Shiprocket update: {raw_status}"),
            event_time=now,
        )

        if mapped_order_status and shipment.order.status != mapped_order_status:
            try:
                transition_order_status(
                    order=shipment.order,
                    new_status=mapped_order_status,
                    actor=None,
                    updated_by_label="Webhook (Shiprocket)",
                    notes=f"Shiprocket: {raw_status}",
                )
            except Exception:
                pass

        return Response({"status": "processed"})


class CustomerOrderTrackingView(generics.RetrieveAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = ShipmentSerializer

    def get_object(self):
        order = get_object_or_404(
            Order, order_number=self.kwargs["order_number"], user=self.request.user
        )
        return get_object_or_404(Shipment.objects.prefetch_related("tracking_events"), order=order)
