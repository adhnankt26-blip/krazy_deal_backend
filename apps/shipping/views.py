from django.conf import settings
from django.core.mail import send_mail
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import generics, serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import require_admin_permission
from apps.accounts.services import log_audit_event
from apps.notifications.models import Notification
from apps.orders.models import Order
from apps.shipping.models import Shipment, TrackingEvent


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

        if not courier_name or not tracking_id:
            return Response(
                {"detail": "courier_name and tracking_id are required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        existing_shipment = getattr(order, "shipment", None)
        already_notified = bool(
            existing_shipment
            and existing_shipment.tracking_id == tracking_id
            and existing_shipment.courier_name == courier_name
        )

        now = timezone.now()
        shipment, _ = Shipment.objects.update_or_create(
            order=order,
            defaults={
                "courier_name": courier_name,
                "tracking_id": tracking_id,
                "tracking_url": tracking_url,
                "status": Shipment.Status.SHIPPED,
                "shipped_at": now,
            },
        )
        TrackingEvent.objects.create(
            shipment=shipment,
            status="Shipped",
            description=f"Dispatched via {courier_name} (AWB: {tracking_id})",
            event_time=now,
        )
        order.status = Order.OrderStatus.SHIPPED
        order.save(update_fields=["status", "updated_at"])

        if not already_notified:
            Notification.objects.create(
                user=order.user,
                channel=Notification.Channel.IN_APP,
                event_type="order.shipped",
                title="Order Shipped",
                message=f"Order {order.order_number} shipped via {courier_name}. Tracking ID: {tracking_id}",
                metadata={"order_number": order.order_number, "tracking_id": tracking_id},
            )
            send_mail(
                subject=f"KrazyDeal Order {order.order_number} Shipped",
                message=(
                    f"Hi {order.user.full_name},\n\n"
                    f"Your order {order.order_number} has been shipped via {courier_name}.\n"
                    f"Tracking ID: {tracking_id}\n"
                    + (f"Track here: {tracking_url}\n" if tracking_url else "")
                ),
                from_email=getattr(settings, "DEFAULT_FROM_EMAIL", "noreply@krazydeal.in"),
                recipient_list=[order.user.email],
                fail_silently=True,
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
        if new_status == Shipment.Status.DELIVERED:
            shipment.delivered_at = now
            shipment.order.status = Order.OrderStatus.DELIVERED
            shipment.order.save(update_fields=["status", "updated_at"])
        shipment.save()

        TrackingEvent.objects.create(
            shipment=shipment,
            status=new_status.replace("_", " ").title(),
            location=request.data.get("location", ""),
            description=request.data.get("description", f"Shipment status updated to {new_status}"),
            event_time=now,
        )
        Notification.objects.create(
            user=shipment.order.user,
            channel=Notification.Channel.IN_APP,
            event_type=f"shipment.{new_status}",
            title="Delivery Update",
            message=f"Order {shipment.order.order_number} is now {new_status.replace('_', ' ')}.",
            metadata={"order_number": shipment.order.order_number},
        )
        return Response(ShipmentSerializer(shipment).data)


class CustomerOrderTrackingView(generics.RetrieveAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = ShipmentSerializer

    def get_object(self):
        order = get_object_or_404(
            Order, order_number=self.kwargs["order_number"], user=self.request.user
        )
        return get_object_or_404(Shipment.objects.prefetch_related("tracking_events"), order=order)
