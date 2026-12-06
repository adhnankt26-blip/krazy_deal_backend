from decimal import Decimal

import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.categories.models import Category
from apps.orders.models import Order, OrderItem
from apps.products.models import Product, ProductVariant


@pytest.mark.django_db
def test_shipping_tracking_gst_invoice_and_reports():
    admin = User.objects.create_superuser(
        email="ops@krazydeal.in", password="Password!123", full_name="Ops Admin"
    )
    customer = User.objects.create_user(
        email="c@krazydeal.in", password="Password!123", full_name="Customer C"
    )
    cat = Category.objects.create(name="Tech", slug="tech")
    prod = Product.objects.create(
        category=cat, name="Mechanical Keyboard", slug="mech-kb", hsn_code="847160", gst_rate=Decimal("18.00")
    )
    variant = ProductVariant.objects.create(
        product=prod, sku="KB-100", name="Brown Switch", selling_price=Decimal("3000.00")
    )
    order = Order.objects.create(
        order_number="KD-2026-9999",
        user=customer,
        status=Order.OrderStatus.CONFIRMED,
        payment_status=Order.PaymentStatus.PAID,
        subtotal=Decimal("3000.00"),
        tax_total=Decimal("540.00"),
        grand_total=Decimal("3540.00"),
    )
    OrderItem.objects.create(
        order=order,
        variant=variant,
        product_name_snapshot=prod.name,
        variant_name_snapshot=variant.name,
        sku_snapshot=variant.sku,
        hsn_snapshot=prod.hsn_code,
        gst_rate_snapshot=prod.gst_rate,
        unit_price=Decimal("3000.00"),
        quantity=1,
        tax_amount=Decimal("540.00"),
        line_total=Decimal("3540.00"),
    )

    admin_client = APIClient()
    admin_client.force_authenticate(user=admin)

    # Create shipment & notify customer
    ship_res = admin_client.post(
        reverse("admin-create-shipment", args=[order.id]),
        {"courier_name": "BlueDart", "tracking_id": "BD987654321"},
        format="json",
    )
    assert ship_res.status_code == 201

    # Customer views tracking, notifications, and GST invoice
    cust_client = APIClient()
    cust_client.force_authenticate(user=customer)
    trk_res = cust_client.get(reverse("order-tracking", args=[order.order_number]))
    assert trk_res.status_code == 200
    assert trk_res.data["tracking_id"] == "BD987654321"

    notif_res = cust_client.get(reverse("customer-notifications"))
    assert notif_res.status_code == 200
    assert notif_res.data["count"] == 1

    inv_res = cust_client.get(reverse("order-invoice", args=[order.order_number]))
    assert inv_res.status_code == 200
    assert inv_res.data["invoice_number"] == "INV-KD-2026-9999"

    # Admin analytics & CSV report
    ana_res = admin_client.get(reverse("admin-analytics-overview"))
    assert ana_res.status_code == 200
    assert ana_res.data["total_sales"] == "3540.00"

    csv_res = admin_client.get(reverse("admin-sales-report"), {"export": "csv"})
    assert csv_res.status_code == 200
    assert "text/csv" in csv_res["Content-Type"]
    assert b"KD-2026-9999" in csv_res.content
