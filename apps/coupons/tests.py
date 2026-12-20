from datetime import timedelta
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.coupons.models import Coupon


@pytest.mark.django_db
def test_public_coupon_list_returns_only_active_valid_available_coupons():
    now = timezone.now()
    Coupon.objects.create(
        code="ACTIVE10",
        description="10% off on orders",
        discount_type=Coupon.DiscountType.PERCENTAGE,
        discount_value=Decimal("10.00"),
        valid_from=now - timedelta(days=1),
        valid_to=now + timedelta(days=5),
        is_active=True,
    )
    Coupon.objects.create(
        code="INACTIVE",
        discount_type=Coupon.DiscountType.FIXED,
        discount_value=Decimal("50.00"),
        valid_from=now - timedelta(days=1),
        valid_to=now + timedelta(days=5),
        is_active=False,
    )
    Coupon.objects.create(
        code="EXPIRED",
        discount_type=Coupon.DiscountType.FIXED,
        discount_value=Decimal("50.00"),
        valid_from=now - timedelta(days=5),
        valid_to=now - timedelta(days=1),
        is_active=True,
    )
    Coupon.objects.create(
        code="EXHAUSTED",
        discount_type=Coupon.DiscountType.FIXED,
        discount_value=Decimal("50.00"),
        usage_limit=2,
        used_count=2,
        valid_from=now - timedelta(days=1),
        valid_to=now + timedelta(days=5),
        is_active=True,
    )

    client = APIClient()
    res = client.get(reverse("public-coupon-list"))
    assert res.status_code == 200
    codes = [c["code"] for c in res.data]
    assert codes == ["ACTIVE10"]
