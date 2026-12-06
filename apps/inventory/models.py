from django.conf import settings
from django.db import models

from apps.core.models import TimeStampedUUIDModel


class Inventory(TimeStampedUUIDModel):
    """Real-time stock tracking per ProductVariant with non-negative DB constraints."""

    variant = models.OneToOneField(
        "products.ProductVariant", on_delete=models.CASCADE, related_name="inventory"
    )
    quantity_on_hand = models.PositiveIntegerField(default=0)
    reserved_quantity = models.PositiveIntegerField(default=0)
    low_stock_threshold = models.PositiveIntegerField(default=5)

    class Meta:
        verbose_name_plural = "Inventories"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(quantity_on_hand__gte=0),
                name="inventory_quantity_non_negative",
            ),
            models.CheckConstraint(
                condition=models.Q(reserved_quantity__gte=0),
                name="inventory_reserved_non_negative",
            ),
        ]

    @property
    def available_quantity(self) -> int:
        return max(0, self.quantity_on_hand - self.reserved_quantity)

    @property
    def is_low_stock(self) -> bool:
        return self.available_quantity <= self.low_stock_threshold

    def __str__(self):
        return f"{self.variant.sku}: {self.available_quantity} avail"


class StockMovement(TimeStampedUUIDModel):
    """Immutable audit log of every stock in/out/adjustment event."""

    class Reason(models.TextChoices):
        RESTOCK = "restock", "Restock"
        SALE = "sale", "Sale"
        RESERVE = "reserve", "Reserve"
        RELEASE = "release", "Release"
        ADJUSTMENT = "adjustment", "Manual Adjustment"
        RETURN = "return", "Customer Return"
        CANCEL = "cancel", "Order Cancellation"

    inventory = models.ForeignKey(
        Inventory, on_delete=models.CASCADE, related_name="movements"
    )
    delta = models.IntegerField(help_text="Positive for stock in, negative for stock out")
    reason = models.CharField(max_length=20, choices=Reason.choices, db_index=True)
    reference_id = models.CharField(max_length=100, blank=True, db_index=True)
    note = models.CharField(max_length=255, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="stock_movements",
    )

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.inventory.variant.sku}: {self.delta:+d} ({self.reason})"
