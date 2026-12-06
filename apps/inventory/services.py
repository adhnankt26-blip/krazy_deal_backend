from django.db import transaction
from rest_framework.exceptions import ValidationError

from apps.inventory.models import Inventory, StockMovement


@transaction.atomic
def adjust_stock(
    *,
    variant_id,
    delta: int,
    reason: str,
    reference_id: str = "",
    note: str = "",
    actor=None,
) -> Inventory:
    """Atomically adjust stock on hand with row-level locking."""
    inventory, _ = Inventory.objects.select_for_update().get_or_create(variant_id=variant_id)
    new_qty = inventory.quantity_on_hand + delta
    if new_qty < inventory.reserved_quantity:
        raise ValidationError(
            f"Cannot reduce stock below reserved quantity ({inventory.reserved_quantity}) for SKU {inventory.variant.sku}."
        )
    if new_qty < 0:
        raise ValidationError(f"Insufficient stock for SKU {inventory.variant.sku}.")
    inventory.quantity_on_hand = new_qty
    inventory.save(update_fields=["quantity_on_hand", "updated_at"])

    StockMovement.objects.create(
        inventory=inventory,
        delta=delta,
        reason=reason,
        reference_id=reference_id,
        note=note,
        created_by=actor,
    )
    return inventory


@transaction.atomic
def reserve_stock_for_items(*, items: list[tuple], reference_id: str, actor=None) -> None:
    """
    Atomically lock and reserve inventory for [(variant_id, quantity), ...].
    Sorted by variant_id to prevent deadlocks.
    """
    for variant_id, qty in sorted(items, key=lambda pair: str(pair[0])):
        inventory = Inventory.objects.select_for_update().get(variant_id=variant_id)
        if inventory.available_quantity < qty:
            raise ValidationError(
                f"Insufficient stock for {inventory.variant.product.name} ({inventory.variant.sku}). Available: {inventory.available_quantity}."
            )
        inventory.reserved_quantity += qty
        inventory.save(update_fields=["reserved_quantity", "updated_at"])
        StockMovement.objects.create(
            inventory=inventory,
            delta=-qty,
            reason=StockMovement.Reason.RESERVE,
            reference_id=reference_id,
            created_by=actor,
        )


@transaction.atomic
def release_reserved_stock(*, items: list[tuple], reference_id: str, reason: str, actor=None) -> None:
    """Release previously reserved stock on payment failure or order cancellation."""
    for variant_id, qty in sorted(items, key=lambda pair: str(pair[0])):
        inventory = Inventory.objects.select_for_update().get(variant_id=variant_id)
        release_qty = min(qty, inventory.reserved_quantity)
        if release_qty > 0:
            inventory.reserved_quantity -= release_qty
            inventory.save(update_fields=["reserved_quantity", "updated_at"])
            StockMovement.objects.create(
                inventory=inventory,
                delta=release_qty,
                reason=reason,
                reference_id=reference_id,
                created_by=actor,
            )


@transaction.atomic
def commit_reserved_stock(*, items: list[tuple], reference_id: str, actor=None) -> None:
    """Convert reserved stock into actual deduction upon confirmed payment."""
    for variant_id, qty in sorted(items, key=lambda pair: str(pair[0])):
        inventory = Inventory.objects.select_for_update().get(variant_id=variant_id)
        deduct_reserved = min(qty, inventory.reserved_quantity)
        inventory.reserved_quantity -= deduct_reserved
        inventory.quantity_on_hand = max(0, inventory.quantity_on_hand - qty)
        inventory.save(update_fields=["reserved_quantity", "quantity_on_hand", "updated_at"])
        StockMovement.objects.create(
            inventory=inventory,
            delta=-qty,
            reason=StockMovement.Reason.SALE,
            reference_id=reference_id,
            created_by=actor,
        )
