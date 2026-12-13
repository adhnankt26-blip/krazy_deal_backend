import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.categories.models import Category
from apps.products.models import Product


@pytest.mark.django_db
def test_customer_profile_addresses_and_wishlist():
    user = User.objects.create_user(
        email="shopper@krazydeal.in", password="Password!123", full_name="Shopper One"
    )
    other = User.objects.create_user(
        email="other@krazydeal.in", password="Password!123", full_name="Other User"
    )
    client = APIClient()
    client.force_authenticate(user=user)

    # Profile update
    prof_res = client.patch(
        reverse("customer-profile"),
        {"full_name": "Shopper Updated", "newsletter_subscribed": True},
        format="json",
    )
    assert prof_res.status_code == 200
    assert prof_res.data["full_name"] == "Shopper Updated"

    # Address creation + default shipping toggle
    addr1 = client.post(
        reverse("customer-addresses-list"),
        {
            "full_name": "Shopper One",
            "phone": "9999999999",
            "address_line_1": "101 Brigade Rd",
            "city": "Bengaluru",
            "state": "Karnataka",
            "pincode": "560001",
            "is_default_shipping": True,
        },
        format="json",
    )
    assert addr1.status_code == 201

    addr2 = client.post(
        reverse("customer-addresses-list"),
        {
            "full_name": "Shopper Work",
            "phone": "9999999999",
            "address_line_1": "202 Indiranagar",
            "city": "Bengaluru",
            "state": "Karnataka",
            "pincode": "560038",
            "is_default_shipping": True,
        },
        format="json",
    )
    assert addr2.status_code == 201

    list_res = client.get(reverse("customer-addresses-list"))
    defaults = [a for a in list_res.data["results"] if a["is_default_shipping"]]
    assert len(defaults) == 1
    assert defaults[0]["id"] == addr2.data["id"]

    # Ownership isolation
    other_client = APIClient()
    other_client.force_authenticate(user=other)
    assert (
        other_client.get(reverse("customer-addresses-detail", args=[addr1.data["id"]])).status_code
        == 404
    )

    # Wishlist add & remove
    cat = Category.objects.create(name="Gadgets", slug="gadgets")
    prod = Product.objects.create(category=cat, name="Smart Watch", slug="smart-watch")
    wl_add = client.post(reverse("customer-wishlist"), {"product": str(prod.id)}, format="json")
    assert wl_add.status_code == 201
    wl_del = client.delete(reverse("customer-wishlist-delete", args=[prod.id]))
    assert wl_del.status_code == 204


@pytest.mark.django_db
def test_customer_profile_phone_validation_and_duplicate_check():
    user = User.objects.create_user(
        email="primary@krazydeal.in",
        password="Password!123",
        full_name="Primary User",
        phone="9876543210",
    )
    User.objects.create_user(
        email="taken@krazydeal.in",
        password="Password!123",
        full_name="Other User",
        phone="9916248494",
    )
    client = APIClient()
    client.force_authenticate(user=user)

    # Updating with another user's phone returns 400 (not 500 IntegrityError)
    dup_res = client.patch(
        reverse("customer-profile"),
        {
            "full_name": "Primary User",
            "phone": "9916248494",
            "date_of_birth": "2015-10-16",
            "gender": "male",
            "newsletter_subscribed": True,
        },
        format="json",
    )
    assert dup_res.status_code == 400
    assert "phone" in dup_res.data

    # Updating with own phone and profile fields succeeds
    ok_res = client.patch(
        reverse("customer-profile"),
        {
            "full_name": "Primary Updated",
            "phone": "9876543210",
            "date_of_birth": "2015-10-16",
            "gender": "male",
            "newsletter_subscribed": True,
        },
        format="json",
    )
    assert ok_res.status_code == 200
    assert ok_res.data["full_name"] == "Primary Updated"
    assert ok_res.data["phone"] == "9876543210"
    assert ok_res.data["date_of_birth"] == "2015-10-16"
    assert ok_res.data["gender"] == "male"
