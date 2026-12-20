from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from apps.core.models import TimeStampedUUIDModel


class Product(TimeStampedUUIDModel):
    """Core product catalog entity with GST, merchandising flags, and SEO fields."""

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        ACTIVE = "active", "Active"
        ARCHIVED = "archived", "Archived"

    category = models.ForeignKey(
        "categories.Category", on_delete=models.PROTECT, related_name="products"
    )
    name = models.CharField(max_length=255, db_index=True)
    slug = models.SlugField(max_length=280, unique=True, db_index=True)
    brand = models.CharField(max_length=120, blank=True, db_index=True)
    short_description = models.CharField(max_length=500, blank=True)
    description = models.TextField(blank=True)
    hsn_code = models.CharField(max_length=20, blank=True)
    gst_rate = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("18.00"),
        validators=[MinValueValidator(Decimal("0.00")), MaxValueValidator(Decimal("100.00"))],
    )
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.DRAFT, db_index=True
    )
    is_featured = models.BooleanField(default=False, db_index=True)
    is_trending = models.BooleanField(default=False, db_index=True)
    is_bestseller = models.BooleanField(default=False, db_index=True)
    is_landing_page = models.BooleanField(default=False, db_index=True)
    is_home_page = models.BooleanField(default=True, db_index=True)
    allow_normal_delivery = models.BooleanField(default=True)
    allow_express_delivery = models.BooleanField(default=False)
    express_delivery_fee = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    display_order = models.PositiveIntegerField(default=0, db_index=True)
    specifications = models.JSONField(default=dict, blank=True)
    meta_title = models.CharField(max_length=160, blank=True)
    meta_description = models.TextField(blank=True)

    class Meta:
        ordering = ["display_order", "-created_at"]
        indexes = [
            models.Index(fields=["status", "is_featured"]),
            models.Index(fields=["category", "status"]),
        ]

    def __str__(self):
        return self.name


class ProductImage(TimeStampedUUIDModel):
    """Multiple images per product with ordering, primary flag, and persistent DB storage."""

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="images")
    image = models.ImageField(upload_to="products/images/", blank=True, null=True)
    image_url = models.URLField(blank=True)
    image_data = models.BinaryField(null=True, blank=True)
    content_type = models.CharField(max_length=100, blank=True)
    alt_text = models.CharField(max_length=255, blank=True)
    is_primary = models.BooleanField(default=False, db_index=True)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["-is_primary", "sort_order", "created_at"]

    def __str__(self):
        return f"Image for {self.product.name}"


class ProductVideo(TimeStampedUUIDModel):
    """Product videos supporting direct file upload (with DB persistence) or external video URL."""

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="videos")
    video = models.FileField(upload_to="products/videos/", blank=True, null=True)
    video_data = models.BinaryField(null=True, blank=True)
    content_type = models.CharField(max_length=100, blank=True)
    video_url = models.URLField(blank=True)
    title = models.CharField(max_length=160, blank=True)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "created_at"]

    def __str__(self):
        return f"Video for {self.product.name}"


class ProductVariant(TimeStampedUUIDModel):
    """Sellable SKU variant with Decimal pricing and attributes."""

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="variants")
    sku = models.CharField(max_length=80, unique=True, db_index=True)
    name = models.CharField(max_length=150, help_text="e.g. Red / XL")
    attributes = models.JSONField(default=dict, blank=True)
    purchase_price = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    selling_price = models.DecimalField(
        max_digits=12, decimal_places=2,
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    discount_price = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True,
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    weight_grams = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True, db_index=True)

    class Meta:
        ordering = ["selling_price", "created_at"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(selling_price__gte=Decimal("0.00")),
                name="variant_selling_price_non_negative",
            ),
        ]

    @property
    def effective_price(self) -> Decimal:
        """Return discount price when valid and lower than selling price."""
        if self.discount_price is not None and self.discount_price < self.selling_price:
            return self.discount_price
        return self.selling_price

    @property
    def discount_percentage(self) -> int:
        if (
            self.discount_price is not None
            and self.selling_price > Decimal("0.00")
            and self.discount_price < self.selling_price
        ):
            pct = ((self.selling_price - self.discount_price) / self.selling_price) * Decimal("100")
            return int(pct.quantize(Decimal("1")))
        return 0

    def __str__(self):
        return f"{self.product.name} - {self.name} ({self.sku})"


class Review(TimeStampedUUIDModel):
    """Customer product rating and review."""

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="reviews")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reviews"
    )
    rating = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(5)]
    )
    title = models.CharField(max_length=160, blank=True)
    comment = models.TextField(blank=True)
    is_verified_purchase = models.BooleanField(default=False)
    is_approved = models.BooleanField(default=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["user", "product"], name="unique_user_product_review"),
            models.CheckConstraint(
                condition=models.Q(rating__gte=1, rating__lte=5),
                name="review_rating_between_1_and_5",
            ),
        ]

    def __str__(self):
        return f"{self.product.name} - {self.rating}★ by {self.user.email}"
