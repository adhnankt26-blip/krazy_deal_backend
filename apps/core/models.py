import uuid
from decimal import Decimal

from django.db import models


class TimeStampedUUIDModel(models.Model):
    """Abstract base model with UUID primary key and created/updated timestamps."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class WebsiteSettings(TimeStampedUUIDModel):
    """Global storefront and operational configuration managed by admins."""

    site_name = models.CharField(max_length=120, default="KrazyDeal")
    tagline = models.CharField(max_length=255, blank=True)
    logo = models.ImageField(upload_to="branding/", blank=True, null=True)
    favicon = models.ImageField(upload_to="branding/", blank=True, null=True)
    primary_color = models.CharField(max_length=16, default="#FF5A1F")
    secondary_color = models.CharField(max_length=16, default="#0F172A")
    support_email = models.EmailField(default="support@krazydeal.in")
    support_phone = models.CharField(max_length=20, blank=True)
    gstin = models.CharField(max_length=20, blank=True)
    company_address = models.TextField(blank=True)
    default_shipping_fee = models.DecimalField(
        max_digits=10, decimal_places=2, default=Decimal("49.00")
    )
    free_shipping_threshold = models.DecimalField(
        max_digits=10, decimal_places=2, default=Decimal("499.00")
    )
    hero_banners = models.JSONField(default=list, blank=True)
    return_policy = models.TextField(
        blank=True,
        default="7-day easy return & replacement on unused items in original packaging.",
    )
    social_links = models.JSONField(default=dict, blank=True)
    seo_title = models.CharField(max_length=160, blank=True)
    seo_description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True, db_index=True)

    class Meta:
        verbose_name = "Website Settings"
        verbose_name_plural = "Website Settings"

    def __str__(self):
        return f"{self.site_name} Settings"
