import uuid
from decimal import Decimal

from django.conf import settings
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


class HeroBanner(TimeStampedUUIDModel):
    """Admin-managed homepage promotional slider slide with persistent desktop/mobile images."""

    title = models.CharField(max_length=180)
    subtitle = models.CharField(max_length=255, blank=True)
    description = models.TextField(blank=True)
    badge = models.CharField(max_length=60, blank=True)
    cta_text = models.CharField(max_length=60, default="Shop Now")
    cta_url = models.CharField(max_length=300, default="/products")
    desktop_image_data = models.BinaryField(null=True, blank=True)
    desktop_content_type = models.CharField(max_length=100, blank=True, default="image/jpeg")
    desktop_image_url = models.URLField(blank=True)
    mobile_image_data = models.BinaryField(null=True, blank=True)
    mobile_content_type = models.CharField(max_length=100, blank=True, default="image/jpeg")
    mobile_image_url = models.URLField(blank=True)
    video_data = models.BinaryField(null=True, blank=True)
    video_content_type = models.CharField(max_length=100, blank=True, default="video/mp4")
    video_url = models.URLField(blank=True)
    display_order = models.PositiveIntegerField(default=0, db_index=True)
    is_active = models.BooleanField(default=True, db_index=True)
    start_date = models.DateTimeField(null=True, blank=True)
    end_date = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["display_order", "-created_at"]

    def __str__(self):
        return self.title


class PolicyPage(TimeStampedUUIDModel):
    """Dynamic policy, legal, and informational page managed from the Admin App."""

    class Category(models.TextChoices):
        COMPANY = "company", "Company Information"
        SHOPPING = "shopping", "Shopping Policies"
        LEGAL = "legal", "Legal Policies"
        SUPPORT = "support", "Customer Support"

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        PUBLISHED = "published", "Published"

    class FooterGroup(models.TextChoices):
        ABOUT = "about", "About KrazyDeal"
        CUSTOMER_SERVICE = "customer_service", "Customer Service"
        LEGAL = "legal", "Legal"
        NONE = "none", "Hidden from Footer"

    title = models.CharField(max_length=180)
    slug = models.SlugField(max_length=180, unique=True, db_index=True)
    category = models.CharField(
        max_length=32, choices=Category.choices, default=Category.LEGAL, db_index=True
    )
    footer_group = models.CharField(
        max_length=32, choices=FooterGroup.choices, default=FooterGroup.NONE, db_index=True
    )
    short_description = models.TextField(blank=True)
    content = models.TextField(blank=True)
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.DRAFT, db_index=True
    )
    published_at = models.DateTimeField(null=True, blank=True)
    display_order = models.PositiveIntegerField(default=0, db_index=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_policy_pages",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="updated_policy_pages",
    )

    class Meta:
        ordering = ["display_order", "title"]
        verbose_name = "Policy Page"
        verbose_name_plural = "Policy Pages"

    def __str__(self):
        return f"{self.title} ({self.status})"


class PolicyAttachment(TimeStampedUUIDModel):
    """Image or document uploaded via the Policy Rich Text Editor."""

    policy = models.ForeignKey(
        PolicyPage,
        on_delete=models.CASCADE,
        related_name="attachments",
        null=True,
        blank=True,
    )
    file_name = models.CharField(max_length=255)
    content_type = models.CharField(max_length=120)
    file_size = models.PositiveIntegerField(default=0)
    file_data = models.BinaryField()
    is_image = models.BooleanField(default=False)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="policy_attachments",
    )

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.file_name


class LandingPageConfig(TimeStampedUUIDModel):
    """Singleton-style configuration for the dedicated /landing page."""

    is_enabled = models.BooleanField(default=True)
    hero_badge = models.CharField(max_length=60, default="Exclusive Offers")
    hero_title = models.CharField(max_length=180, default="KrazyDeal Mega Campaign")
    hero_subtitle = models.TextField(
        blank=True,
        default="Curated deals, top categories, and limited-time offers selected just for you.",
    )
    hero_cta_text = models.CharField(max_length=60, default="Explore All Deals")
    hero_cta_url = models.CharField(max_length=300, default="/products")

    class Meta:
        verbose_name = "Landing Page Config"
        verbose_name_plural = "Landing Page Config"

    def __str__(self):
        return f"Landing Page ({'Enabled' if self.is_enabled else 'Disabled'})"


class LandingPageSection(TimeStampedUUIDModel):
    """Configurable product/category section for the dedicated /landing page."""

    class SectionType(models.TextChoices):
        CUSTOM = "custom", "Selected Products"
        FEATURED = "featured", "Featured / Today's Deals"
        BESTSELLER = "bestseller", "Best Selling Products"
        TRENDING = "trending", "Trending Products"
        NEW_ARRIVALS = "new_arrivals", "New Arrivals"
        RECOMMENDED = "recommended", "Recommended Products"
        CATEGORY = "category", "Category Spotlight"

    class LayoutType(models.TextChoices):
        GRID = "grid", "Grid View"
        LIST = "list", "List View"

    title = models.CharField(max_length=160)
    eyebrow = models.CharField(max_length=80, blank=True)
    description = models.TextField(blank=True)
    section_type = models.CharField(
        max_length=30, choices=SectionType.choices, default=SectionType.CUSTOM
    )
    layout = models.CharField(max_length=10, choices=LayoutType.choices, default=LayoutType.GRID)
    category = models.ForeignKey(
        "categories.Category",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="landing_sections",
    )
    products = models.ManyToManyField(
        "products.Product", blank=True, related_name="landing_sections"
    )
    display_order = models.PositiveIntegerField(default=0, db_index=True)
    is_active = models.BooleanField(default=True, db_index=True)
    start_date = models.DateTimeField(null=True, blank=True)
    end_date = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["display_order", "-created_at"]

    def __str__(self):
        return self.title


class PolicyPage(TimeStampedUUIDModel):
    """Dynamic policy, legal, and informational page managed from the Admin App."""

    class Category(models.TextChoices):
        COMPANY = "company", "Company Information"
        SHOPPING = "shopping", "Shopping Policies"
        LEGAL = "legal", "Legal Policies"
        SUPPORT = "support", "Customer Support"

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        PUBLISHED = "published", "Published"

    class FooterGroup(models.TextChoices):
        ABOUT = "about", "About KrazyDeal"
        CUSTOMER_SERVICE = "customer_service", "Customer Service"
        LEGAL = "legal", "Legal"
        NONE = "none", "Hidden from Footer"

    title = models.CharField(max_length=180)
    slug = models.SlugField(max_length=180, unique=True, db_index=True)
    category = models.CharField(
        max_length=32, choices=Category.choices, default=Category.LEGAL, db_index=True
    )
    footer_group = models.CharField(
        max_length=32, choices=FooterGroup.choices, default=FooterGroup.NONE, db_index=True
    )
    short_description = models.TextField(blank=True)
    content = models.TextField(blank=True)
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.DRAFT, db_index=True
    )
    published_at = models.DateTimeField(null=True, blank=True)
    display_order = models.PositiveIntegerField(default=0, db_index=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_policy_pages",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="updated_policy_pages",
    )

    class Meta:
        ordering = ["display_order", "title"]
        verbose_name = "Policy Page"
        verbose_name_plural = "Policy Pages"

    def __str__(self):
        return f"{self.title} ({self.status})"


class PolicyAttachment(TimeStampedUUIDModel):
    """Image or document uploaded via the Policy Rich Text Editor."""

    policy = models.ForeignKey(
        PolicyPage,
        on_delete=models.CASCADE,
        related_name="attachments",
        null=True,
        blank=True,
    )
    file_name = models.CharField(max_length=255)
    content_type = models.CharField(max_length=120)
    file_size = models.PositiveIntegerField(default=0)
    file_data = models.BinaryField()
    is_image = models.BooleanField(default=False)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="policy_attachments",
    )

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.file_name
