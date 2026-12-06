from decimal import Decimal

import pytest
from django.db import IntegrityError
from django.utils import timezone

from apps.accounts.models import AdminProfile, AuditLog, Role, User
from apps.categories.models import Category
from apps.core.models import WebsiteSettings
from apps.customers.models import Address, CustomerProfile, Wishlist
from apps.inventory.models import Inventory, StockMovement
from apps.notifications.models import Notification
from apps.orders.models import GSTInvoice, Order, OrderItem
from apps.payments.models import Payment, Refund
from apps.products.models import Product, ProductVariant, Review
from apps.shipping.models import Shipment, TrackingEvent


@pytest.mark.django_db
def test_user_and_rbac_models():
    customer = User.objects.create_user(
        email="buyer@krazydeal.in", password="StrongPassword123!", full_name="Asha Rao"
    )
    CustomerProfile.objects.create(user=customer)
    Address.objects.create(
        user=customer,
        full_name="Asha Rao",
        phone="9876543210",
        address_line_1="12 MG Road",
        city="Bengaluru",
        state="Karnataka",
        pincode="560001",
        is_default_shipping=True,
    )

    role = Role.objects.create(
        name="Order Manager", slug="order-manager", permissions=["orders.view", "orders.manage"]
    )
    admin_user = User.objects.create_superuser(
        email="admin@krazydeal.in", password="AdminPassword123!", full_name="Super Admin"
    )
    AdminProfile.objects.create(user=admin_user, role=role, is_super_admin=True)
    log = AuditLog.objects.create(
        actor=admin_user, action="role.assigned", target_model="AdminProfile", target_id=str(admin_user.id)
    )

    assert customer.user_type == User.UserType.CUSTOMER
    assert customer.addresses.count() == 1
    assert admin_user.admin_profile.role == role
    assert log.action == "role.assigned"


@pytest.mark.django_db
def test_catalog_inventory_and_decimal_pricing():
    cat = Category.objects.create(name="Electronics", slug="electronics")
    product = Product.objects.create(
        category=cat,
        name="Wireless Earbuds",
        slug="wireless-earbuds",
        hsn_code="85183000",
        gst_rate=Decimal("18.00"),
        status=Product.Status.ACTIVE,
        is_featured=True,
    )
    variant = ProductVariant.objects.create(
        product=product,
        sku="KD-EAR-001",
        name="Matte Black",
        purchase_price=Decimal("800.00"),
        selling_price=Decimal("1999.00"),
        discount_price=Decimal("1499.00"),
    )
    inv = Inventory.objects.create(variant=variant, quantity_on_hand=20, reserved_quantity=3, low_stock_threshold=5)
    StockMovement.objects.create(inventory=inv, delta=20, reason=StockMovement.Reason.RESTOCK)

    assert variant.effective_price == Decimal("1499.00")
    assert variant.discount_percentage == 25
    assert inv.available_quantity == 17
    assert inv.is_low_stock is False


@pytest.mark.django_db
def test_review_rating_constraint():
    cat = Category.objects.create(name="Accessories", slug="accessories")
    product = Product.objects.create(category=cat, name="USB-C Cable", slug="usbc-cable")
    user = User.objects.create_user(email="rev@krazydeal.in", password="Pass12345!", full_name="Ravi")

    with pytest.raises(IntegrityError):
        Review.objects.create(product=product, user=user, rating=6)


@pytest.mark.django_db
def test_order_payment_shipping_invoice_and_notifications():
    settings_obj = WebsiteSettings.objects.create(site_name="KrazyDeal")
    cat = Category.objects.create(name="Home", slug="home")
    product = Product.objects.create(category=cat, name="Desk Lamp", slug="desk-lamp")
    variant = ProductVariant.objects.create(
        product=product, sku="KD-LAMP-1", name="Warm White", selling_price=Decimal("1000.00")
    )
    user = User.objects.create_user(email="order@krazydeal.in", password="Pass12345!", full_name="Neha")
    Wishlist.objects.create(user=user, product=product)

    order = Order.objects.create(
        order_number="KD-2026-0001",
        user=user,
        subtotal=Decimal("1000.00"),
        tax_total=Decimal("180.00"),
        grand_total=Decimal("1180.00"),
    )
    OrderItem.objects.create(
        order=order,
        variant=variant,
        product_name_snapshot=product.name,
        variant_name_snapshot=variant.name,
        sku_snapshot=variant.sku,
        unit_price=Decimal("1000.00"),
        quantity=1,
        tax_amount=Decimal("180.00"),
        line_total=Decimal("1180.00"),
    )
    invoice = GSTInvoice.objects.create(order=order, invoice_number="INV-2026-0001")
    payment = Payment.objects.create(
        order=order,
        cashfree_order_id="cf_ord_001",
        idempotency_key="idem_001",
        amount=Decimal("1180.00"),
        status=Payment.Status.SUCCESS,
    )
    refund = Refund.objects.create(
        payment=payment,
        order=order,
        cashfree_refund_id="cf_ref_001",
        amount=Decimal("100.00"),
        reason="Partial adjustment",
    )
    shipment = Shipment.objects.create(
        order=order, courier_name="Delhivery", tracking_id="DLV123456"
    )
    TrackingEvent.objects.create(
        shipment=shipment, status="Picked Up", location="Bengaluru", event_time=timezone.now()
    )
    notif = Notification.objects.create(
        user=user,
        channel=Notification.Channel.IN_APP,
        event_type="order.confirmed",
        title="Order Confirmed",
        message="Your order KD-2026-0001 is confirmed.",
    )

    assert settings_obj.site_name == "KrazyDeal"
    assert invoice.order == order
    assert refund.amount == Decimal("100.00")
    assert shipment.tracking_events.count() == 1
    assert notif.is_read is False
