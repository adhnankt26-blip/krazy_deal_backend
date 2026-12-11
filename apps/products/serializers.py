from django.db.models import Avg
from rest_framework import serializers

from apps.products.models import Product, ProductImage, ProductVariant, ProductVideo, Review


class ProductImageSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProductImage
        fields = ["id", "image", "alt_text", "is_primary", "sort_order"]


class ProductVideoSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProductVideo
        fields = ["id", "video", "video_url", "title", "sort_order"]


class ProductVariantSerializer(serializers.ModelSerializer):
    effective_price = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)
    discount_percentage = serializers.IntegerField(read_only=True)
    available_quantity = serializers.SerializerMethodField()

    class Meta:
        model = ProductVariant
        fields = [
            "id",
            "sku",
            "name",
            "attributes",
            "selling_price",
            "discount_price",
            "effective_price",
            "discount_percentage",
            "available_quantity",
            "weight_grams",
            "is_active",
        ]

    def get_available_quantity(self, obj):
        inv = getattr(obj, "inventory", None)
        return inv.available_quantity if inv else 0


class ProductListSerializer(serializers.ModelSerializer):
    category_name = serializers.CharField(source="category.name", read_only=True)
    category_slug = serializers.SlugField(source="category.slug", read_only=True)
    primary_image = serializers.SerializerMethodField()
    default_variant_id = serializers.SerializerMethodField()
    min_price = serializers.SerializerMethodField()
    mrp = serializers.SerializerMethodField()
    discount_percentage = serializers.SerializerMethodField()
    average_rating = serializers.SerializerMethodField()
    review_count = serializers.SerializerMethodField()

    class Meta:
        model = Product
        fields = [
            "id",
            "name",
            "slug",
            "brand",
            "short_description",
            "category_name",
            "category_slug",
            "primary_image",
            "default_variant_id",
            "min_price",
            "mrp",
            "discount_percentage",
            "is_featured",
            "is_trending",
            "is_bestseller",
            "is_landing_page",
            "is_home_page",
            "average_rating",
            "review_count",
        ]

    def get_default_variant_id(self, obj):
        variants = self._active_variants(obj)
        if not variants:
            return None
        cheapest = min(variants, key=lambda v: v.effective_price)
        return str(cheapest.id)

    def get_primary_image(self, obj):
        img = obj.images.filter(is_primary=True).first() or obj.images.first()
        if not img:
            return None
        request = self.context.get("request")
        return request.build_absolute_uri(img.image.url) if request else img.image.url

    def _active_variants(self, obj):
        return [v for v in obj.variants.all() if v.is_active]

    def get_min_price(self, obj):
        variants = self._active_variants(obj)
        if not variants:
            return None
        return str(min(v.effective_price for v in variants))

    def get_mrp(self, obj):
        variants = self._active_variants(obj)
        if not variants:
            return None
        cheapest = min(variants, key=lambda v: v.effective_price)
        return str(cheapest.selling_price)

    def get_discount_percentage(self, obj):
        variants = self._active_variants(obj)
        if not variants:
            return 0
        cheapest = min(variants, key=lambda v: v.effective_price)
        return cheapest.discount_percentage

    def get_average_rating(self, obj):
        agg = obj.reviews.filter(is_approved=True).aggregate(avg=Avg("rating"))
        return round(agg["avg"], 1) if agg["avg"] else None

    def get_review_count(self, obj):
        return obj.reviews.filter(is_approved=True).count()


class ProductDetailSerializer(ProductListSerializer):
    images = ProductImageSerializer(many=True, read_only=True)
    videos = ProductVideoSerializer(many=True, read_only=True)
    variants = serializers.SerializerMethodField()

    class Meta(ProductListSerializer.Meta):
        fields = ProductListSerializer.Meta.fields + [
            "description",
            "specifications",
            "hsn_code",
            "gst_rate",
            "images",
            "videos",
            "variants",
            "meta_title",
            "meta_description",
        ]

    def get_variants(self, obj):
        active = [v for v in obj.variants.all() if v.is_active]
        return ProductVariantSerializer(active, many=True).data


class ReviewSerializer(serializers.ModelSerializer):
    user_name = serializers.CharField(source="user.full_name", read_only=True)

    class Meta:
        model = Review
        fields = [
            "id",
            "user_name",
            "rating",
            "title",
            "comment",
            "is_verified_purchase",
            "created_at",
        ]
        read_only_fields = ["id", "user_name", "is_verified_purchase", "created_at"]


class AdminProductSerializer(serializers.ModelSerializer):
    class Meta:
        model = Product
        fields = [
            "id",
            "category",
            "name",
            "slug",
            "brand",
            "short_description",
            "description",
            "hsn_code",
            "gst_rate",
            "status",
            "is_featured",
            "is_trending",
            "is_bestseller",
            "is_landing_page",
            "is_home_page",
            "specifications",
            "meta_title",
            "meta_description",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]


class AdminProductVariantSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProductVariant
        fields = [
            "id",
            "product",
            "sku",
            "name",
            "attributes",
            "purchase_price",
            "selling_price",
            "discount_price",
            "weight_grams",
            "is_active",
            "created_at",
        ]
        read_only_fields = ["id", "created_at"]


class AdminProductImageSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProductImage
        fields = ["id", "product", "image", "alt_text", "is_primary", "sort_order", "created_at"]
        read_only_fields = ["id", "created_at"]

    def validate_image(self, value):
        if value.size > 5 * 1024 * 1024:
            raise serializers.ValidationError("Image size must be 5MB or less.")
        return value


class AdminProductVideoSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProductVideo
        fields = ["id", "product", "video", "video_url", "title", "sort_order", "created_at"]
        read_only_fields = ["id", "created_at"]

    def validate(self, attrs):
        if not attrs.get("video") and not attrs.get("video_url"):
            raise serializers.ValidationError("Provide either a video file or a video_url.")
        video = attrs.get("video")
        if video and video.size > 50 * 1024 * 1024:
            raise serializers.ValidationError("Video size must be 50MB or less.")
        return attrs
