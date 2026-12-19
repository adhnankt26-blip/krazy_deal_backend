from django.db import models

from apps.core.models import TimeStampedUUIDModel


class Shipment(TimeStampedUUIDModel):
    """Courier shipment and tracking details for an Order."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending Dispatch"
        SHIPPED = "shipped", "Shipped"
        IN_TRANSIT = "in_transit", "In Transit"
        OUT_FOR_DELIVERY = "out_for_delivery", "Out for Delivery"
        DELIVERED = "delivered", "Delivered"
        FAILED = "failed", "Delivery Failed"

    order = models.OneToOneField(
        "orders.Order", on_delete=models.CASCADE, related_name="shipment"
    )
    courier_name = models.CharField(max_length=120)
    tracking_id = models.CharField(max_length=120, db_index=True)
    tracking_url = models.URLField(blank=True)
    status = models.CharField(
        max_length=30, choices=Status.choices, default=Status.PENDING, db_index=True
    )
    shipped_at = models.DateTimeField(null=True, blank=True)
    estimated_delivery_date = models.DateField(null=True, blank=True)
    delivered_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"{self.order.order_number} - {self.courier_name} ({self.tracking_id})"


class TrackingEvent(TimeStampedUUIDModel):
    """Chronological tracking update for a Shipment."""

    shipment = models.ForeignKey(
        Shipment, on_delete=models.CASCADE, related_name="tracking_events"
    )
    status = models.CharField(max_length=80)
    location = models.CharField(max_length=150, blank=True)
    description = models.TextField(blank=True)
    event_time = models.DateTimeField(db_index=True)

    class Meta:
        ordering = ["-event_time"]

    def __str__(self):
        return f"{self.shipment.tracking_id}: {self.status}"


class ShippingWebhookEvent(TimeStampedUUIDModel):
    """Idempotency log for inbound courier/Shiprocket webhook events."""

    event_id = models.CharField(max_length=120, unique=True, db_index=True)
    provider = models.CharField(max_length=40, default="shiprocket")
    event_type = models.CharField(max_length=80, blank=True)
    tracking_id = models.CharField(max_length=120, blank=True)
    payload = models.JSONField(default=dict)
    processed_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.provider}:{self.event_id}"
