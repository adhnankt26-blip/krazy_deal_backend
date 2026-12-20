from django.db.models import Avg
from rest_framework import serializers

from apps.products.models import Product, ProductImage, ProductVariant, ProductVideo, Review


def resolve_product_image_url(img: ProductImage, request=None) -> str | None:
    if img.image_url:
        return img.image_url
    if img.image_data:
        path = f"/api/v1/products/images/{img.id}/file/"
        return request.build_absolute_uri(path) if request else path
    if img.image:
        return request.build_absolute_uri(img.image.url) if request else img.image.url
    return None


class ProductImageSerializer(serializers.ModelSerializer):
    image = serializers.SerializerMethodField()

    class Meta:
        model = ProductImage
        fields = ["id", "image", "alt_text", "is_primary", "sort_order"]

    def get_image(self, obj):
        return resolve_product_image_url(obj, self.context.get("request"))


def resolve_product_video_url(vid: ProductVideo, request=None) -> str | None:
    if vid.video_url:
        return vid.video_url
    if vid.video_data:
        path = f"/api/v1/products/videos/{vid.id}/file/"
        return request.build_absolute_uri(path) if request else path
    if vid.video:
        return request.build_absolute_uri(vid.video.url) if request else vid.video.url
    return None


class ProductVideoSerializer(serializers.ModelSerializer):
    video = serializers.SerializerMethodField()

    class Meta:
        model = ProductVideo
        fields = ["id", "video", "video_url", "title", "sort_order"]

    def get_video(self, obj):
        return resolve_product_video_url(obj, self.context.get("request"))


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
    available_quantity = serializers.SerializerMethodField()
    in_stock = serializers.SerializerMethodField()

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
            "available_quantity",
            "in_stock",
            "is_featured",
            "is_trending",
            "is_bestseller",
            "is_landing_page",
            "is_home_page",
            "allow_normal_delivery",
            "allow_express_delivery",
            "express_delivery_fee",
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
        return resolve_product_image_url(img, self.context.get("request"))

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

    def get_available_quantity(self, obj):
        total = 0
        for v in self._active_variants(obj):
            inv = getattr(v, "inventory", None)
            if inv:
                total += max(0, inv.available_quantity)
        return total

    def get_in_stock(self, obj):
        return self.get_available_quantity(obj) > 0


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
    is_owner = serializers.SerializerMethodField()

    class Meta:
        model = Review
        fields = [
            "id",
            "user_name",
            "is_owner",
            "rating",
            "title",
            "comment",
            "is_verified_purchase",
            "created_at",
        ]
        read_only_fields = ["id", "user_name", "is_owner", "is_verified_purchase", "created_at"]

    def get_is_owner(self, obj) -> bool:
        request = self.context.get("request")
        return bool(request and request.user.is_authenticated and obj.user_id == request.user.id)


class AdminProductSerializer(serializers.ModelSerializer):
    total_stock = serializers.SerializerMethodField()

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
            "total_stock",
            "is_featured",
            "is_trending",
            "is_bestseller",
            "is_landing_page",
            "is_home_page",
            "allow_normal_delivery",
            "allow_express_delivery",
            "express_delivery_fee",
            "display_order",
            "specifications",
            "meta_title",
            "meta_description",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "total_stock", "created_at", "updated_at"]

    def get_total_stock(self, obj):
        total = 0
        for v in obj.variants.all():
            inv = getattr(v, "inventory", None)
            if inv:
                total += max(0, inv.available_quantity)
        return total

    def validate(self, attrs):
        normal = attrs.get(
            "allow_normal_delivery",
            getattr(self.instance, "allow_normal_delivery", True),
        )
        express = attrs.get(
            "allow_express_delivery",
            getattr(self.instance, "allow_express_delivery", False),
        )
        if not normal and not express:
            raise serializers.ValidationError(
                "Enable at least one delivery option (Normal Delivery or Express Delivery)."
            )
        return attrs


class AdminProductVariantSerializer(serializers.ModelSerializer):
    quantity_on_hand = serializers.SerializerMethodField()
    reserved_quantity = serializers.SerializerMethodField()
    available_quantity = serializers.SerializerMethodField()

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
            "quantity_on_hand",
            "reserved_quantity",
            "available_quantity",
            "created_at",
        ]
        read_only_fields = ["id", "quantity_on_hand", "reserved_quantity", "available_quantity", "created_at"]

    def get_quantity_on_hand(self, obj):
        inv = getattr(obj, "inventory", None)
        return inv.quantity_on_hand if inv else 0

    def get_reserved_quantity(self, obj):
        inv = getattr(obj, "inventory", None)
        return inv.reserved_quantity if inv else 0

    def get_available_quantity(self, obj):
        inv = getattr(obj, "inventory", None)
        return inv.available_quantity if inv else 0


class AdminProductImageSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProductImage
        fields = ["id", "product", "image", "image_url", "alt_text", "is_primary", "sort_order", "created_at"]
        read_only_fields = ["id", "created_at"]

    def validate_image(self, value):
        if value and value.size > 5 * 1024 * 1024:
            raise serializers.ValidationError("Image size must be 5MB or less.")
        return value

    def validate(self, attrs):
        if not attrs.get("image") and not attrs.get("image_url"):
            raise serializers.ValidationError("Provide either an image file or an image_url.")
        return attrs

    def create(self, validated_data):
        uploaded = validated_data.get("image")
        if uploaded is not None:
            uploaded.seek(0)
            validated_data["image_data"] = uploaded.read()
            validated_data["content_type"] = getattr(uploaded, "content_type", "") or "image/jpeg"
            uploaded.seek(0)
        return super().create(validated_data)

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["image"] = resolve_product_image_url(instance, self.context.get("request"))
        return data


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

    def create(self, validated_data):
        uploaded = validated_data.get("video")
        if uploaded:
            validated_data["content_type"] = getattr(uploaded, "content_type", "") or "video/mp4"
            validated_data["video_data"] = uploaded.read()
            uploaded.seek(0)
        return super().create(validated_data)

    def update(self, instance, validated_data):
        uploaded = validated_data.get("video")
        if uploaded:
            validated_data["content_type"] = getattr(uploaded, "content_type", "") or "video/mp4"
            validated_data["video_data"] = uploaded.read()
            uploaded.seek(0)
        return super().update(instance, validated_data)

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["video"] = resolve_product_video_url(instance, self.context.get("request"))
        return data
