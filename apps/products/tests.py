from decimal import Decimal

import pytest
from django.urls import reverse
from rest_framework.exceptions import ValidationError
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.categories.models import Category
from apps.inventory.models import Inventory
from apps.inventory.services import reserve_stock_for_items
from apps.products.models import Product, ProductVariant


@pytest.mark.django_db
def test_public_catalog_search_delivery_and_reviews():
    parent = Category.objects.create(name="Electronics", slug="electronics")
    child = Category.objects.create(name="Audio", slug="audio", parent=parent)
    prod = Product.objects.create(
        category=child,
        name="KrazyBass Earbuds Pro",
        slug="krazybass-earbuds-pro",
        brand="KrazyAudio",
        status=Product.Status.ACTIVE,
        is_featured=True,
    )
    variant = ProductVariant.objects.create(
        product=prod,
        sku="KB-PRO-01",
        name="Obsidian",
        selling_price=Decimal("2499.00"),
        discount_price=Decimal("1799.00"),
    )
    Inventory.objects.create(variant=variant, quantity_on_hand=15, low_stock_threshold=5)

    client = APIClient()

    # Categories
    cat_res = client.get(reverse("category-list"))
    assert cat_res.status_code == 200
    assert len(cat_res.data) == 1
    assert cat_res.data[0]["children"][0]["slug"] == "audio"

    # Products list + category parent filter
    prod_res = client.get(reverse("product-list"), {"category": "electronics"})
    assert prod_res.status_code == 200
    assert prod_res.data["count"] == 1
    assert prod_res.data["results"][0]["min_price"] == "1799.00"

    # Suggestions
    sug_res = client.get(reverse("product-suggestions"), {"q": "KrazyBass"})
    assert sug_res.status_code == 200
    assert len(sug_res.data["suggestions"]) == 1

    # Detail + delivery checker
    det_res = client.get(reverse("product-detail", args=[prod.slug]))
    assert det_res.status_code == 200
    assert det_res.data["variants"][0]["available_quantity"] == 15

    del_res = client.post(
        reverse("product-check-delivery", args=[prod.slug]), {"pincode": "560001"}, format="json"
    )
    assert del_res.status_code == 200
    assert del_res.data["serviceable"] is True

    bad_del = client.post(
        reverse("product-check-delivery", args=[prod.slug]), {"pincode": "123"}, format="json"
    )
    assert bad_del.status_code == 400

    # Authenticated review
    buyer = User.objects.create_user(email="r@krazydeal.in", password="Password!123", full_name="Ritu")
    client.force_authenticate(user=buyer)
    rev_res = client.post(
        reverse("product-reviews", args=[prod.slug]),
        {"rating": 5, "title": "Great sound", "comment": "Worth every rupee."},
        format="json",
    )
    assert rev_res.status_code == 201


@pytest.mark.django_db
def test_admin_inventory_adjust_and_oversell_protection():
    admin = User.objects.create_superuser(
        email="invadmin@krazydeal.in", password="Password!123", full_name="Inv Admin"
    )
    cat = Category.objects.create(name="Wearables", slug="wearables")
    prod = Product.objects.create(
        category=cat, name="Smart Band", slug="smart-band", status=Product.Status.ACTIVE
    )
    variant = ProductVariant.objects.create(
        product=prod, sku="SB-001", name="Black", selling_price=Decimal("1299.00")
    )
    Inventory.objects.create(variant=variant, quantity_on_hand=3, low_stock_threshold=5)

    client = APIClient()
    client.force_authenticate(user=admin)

    adj_res = client.post(
        reverse("admin-inventory-adjust"),
        {"variant_id": str(variant.id), "delta": 2, "reason": "restock", "note": "Batch 1"},
        format="json",
    )
    assert adj_res.status_code == 200
    assert adj_res.data["quantity_on_hand"] == 5

    # Reserve 4 succeeds, reserving 2 more fails (overselling prevented)
    reserve_stock_for_items(items=[(variant.id, 4)], reference_id="ORD-TEST-1", actor=admin)
    with pytest.raises(ValidationError):
        reserve_stock_for_items(items=[(variant.id, 2)], reference_id="ORD-TEST-2", actor=admin)


@pytest.mark.django_db
def test_admin_product_image_upload(tmp_path, settings):
    from io import BytesIO

    from django.core.files.uploadedfile import SimpleUploadedFile
    from PIL import Image

    settings.MEDIA_ROOT = tmp_path
    admin = User.objects.create_superuser(
        email="imgadmin@krazydeal.in", password="Password!123", full_name="Img Admin"
    )
    cat = Category.objects.create(name="Audio", slug="audio-img")
    prod = Product.objects.create(
        category=cat, name="Speaker", slug="speaker-img", status=Product.Status.ACTIVE
    )

    buf = BytesIO()
    Image.new("RGB", (10, 10), color="red").save(buf, format="PNG")
    img_file = SimpleUploadedFile("speaker.png", buf.getvalue(), content_type="image/png")

    client = APIClient()
    client.force_authenticate(user=admin)
    res = client.post(
        reverse("admin-product-images-list"),
        {"product": str(prod.id), "image": img_file, "is_primary": "true"},
        format="multipart",
    )
    assert res.status_code == 201
    det = client.get(reverse("product-detail", args=[prod.slug]))
    assert len(det.data["images"]) == 1
    assert det.data["primary_image"] is not None
    # Verify persistent DB-backed image endpoint returns 200 OK
    img_id = det.data["images"][0]["id"]
    file_res = client.get(reverse("product-image-file", args=[img_id]))
    assert file_res.status_code == 200


@pytest.mark.django_db
def test_admin_product_video_upload(tmp_path, settings):
    from django.core.files.uploadedfile import SimpleUploadedFile

    settings.MEDIA_ROOT = tmp_path
    admin = User.objects.create_superuser(
        email="vid_admin@krazydeal.in", password="Password!123", full_name="Vid Admin"
    )
    cat = Category.objects.create(name="VideoCat", slug="video-cat")
    prod = Product.objects.create(
        category=cat, name="Action Cam", slug="action-cam", status=Product.Status.ACTIVE
    )

    vid_file = SimpleUploadedFile("demo.mp4", b"fake-mp4-bytes", content_type="video/mp4")
    client = APIClient()
    client.force_authenticate(user=admin)
    res = client.post(
        reverse("admin-product-videos-list"),
        {"product": str(prod.id), "video": vid_file, "title": "Product Demo"},
        format="multipart",
    )
    assert res.status_code == 201
    det = client.get(reverse("product-detail", args=[prod.slug]))
    assert len(det.data["videos"]) == 1
    assert det.data["videos"][0]["title"] == "Product Demo"


@pytest.mark.django_db
def test_admin_delete_product_with_orders_archives_cleanly():
    from apps.orders.models import Order, OrderItem

    admin = User.objects.create_superuser(
        email="del_admin@krazydeal.in", password="Password!123", full_name="Del Admin"
    )
    cat = Category.objects.create(name="DelCat", slug="del-cat")
    prod = Product.objects.create(
        category=cat, name="Ordered Item", slug="ordered-item", status=Product.Status.ACTIVE
    )
    variant = ProductVariant.objects.create(
        product=prod, sku="ORD-DEL-1", name="Std", selling_price=Decimal("500.00")
    )
    order = Order.objects.create(order_number="KD-DEL-1", user=admin, grand_total=Decimal("500.00"))
    OrderItem.objects.create(
        order=order,
        variant=variant,
        product_name_snapshot=prod.name,
        variant_name_snapshot=variant.name,
        sku_snapshot=variant.sku,
        unit_price=Decimal("500.00"),
        quantity=1,
        line_total=Decimal("500.00"),
    )

    client = APIClient()
    client.force_authenticate(user=admin)
    del_res = client.delete(reverse("admin-products-detail", args=[prod.id]))
    assert del_res.status_code == 200
    prod.refresh_from_db()
    assert prod.status == Product.Status.ARCHIVED
    list_res = client.get(reverse("admin-products-list"))
    assert all(p["id"] != str(prod.id) for p in list_res.data["results"])
