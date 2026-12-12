from django.conf import settings
from django.db import models

from apps.core.models import TimeStampedUUIDModel


class CustomerProfile(TimeStampedUUIDModel):
    """Extended profile data for customer accounts."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="customer_profile"
    )
    date_of_birth = models.DateField(null=True, blank=True)
    gender = models.CharField(max_length=20, blank=True)
    newsletter_subscribed = models.BooleanField(default=False)
    fcm_device_token = models.CharField(max_length=255, blank=True)
    avatar_data = models.BinaryField(null=True, blank=True)
    avatar_content_type = models.CharField(max_length=100, blank=True, default="image/jpeg")

    def __str__(self):
        return f"Customer: {self.user.email}"


class Address(TimeStampedUUIDModel):
    """Customer shipping/billing address book."""

    class AddressType(models.TextChoices):
        HOME = "home", "Home"
        WORK = "work", "Work"
        OTHER = "other", "Other"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="addresses"
    )
    full_name = models.CharField(max_length=150)
    phone = models.CharField(max_length=20)
    address_line_1 = models.CharField(max_length=255)
    address_line_2 = models.CharField(max_length=255, blank=True)
    landmark = models.CharField(max_length=150, blank=True)
    city = models.CharField(max_length=100)
    state = models.CharField(max_length=100)
    pincode = models.CharField(max_length=10, db_index=True)
    country = models.CharField(max_length=80, default="India")
    address_type = models.CharField(
        max_length=20, choices=AddressType.choices, default=AddressType.HOME
    )
    is_default_shipping = models.BooleanField(default=False)
    is_default_billing = models.BooleanField(default=False)

    class Meta:
        ordering = ["-is_default_shipping", "-created_at"]

    def __str__(self):
        return f"{self.full_name} - {self.city} ({self.pincode})"


class Wishlist(TimeStampedUUIDModel):
    """Customer wishlist linking users to products."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="wishlist_items"
    )
    product = models.ForeignKey(
        "products.Product", on_delete=models.CASCADE, related_name="wishlisted_by"
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "product"], name="unique_user_product_wishlist")
        ]
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.user.email} -> {self.product.name}"
