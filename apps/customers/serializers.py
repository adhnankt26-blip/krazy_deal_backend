import re

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from rest_framework import serializers

from apps.customers.models import Address, CustomerProfile, Wishlist

User = get_user_model()


class CustomerProfileSerializer(serializers.ModelSerializer):
    email = serializers.EmailField(source="user.email", read_only=True)
    full_name = serializers.CharField(source="user.full_name")
    phone = serializers.CharField(source="user.phone", allow_blank=True, allow_null=True, required=False)
    avatar_url = serializers.SerializerMethodField()

    class Meta:
        model = CustomerProfile
        fields = [
            "id",
            "email",
            "full_name",
            "phone",
            "date_of_birth",
            "gender",
            "newsletter_subscribed",
            "fcm_device_token",
            "avatar_url",
        ]
        read_only_fields = ["id", "email", "avatar_url"]

    def get_avatar_url(self, obj) -> str | None:
        if not obj.avatar_data:
            return None
        ts = int(obj.updated_at.timestamp()) if obj.updated_at else 0
        path = f"/api/v1/customers/avatar/{obj.id}/?v={ts}"
        request = self.context.get("request")
        return request.build_absolute_uri(path) if request else path

    def validate_full_name(self, value: str) -> str:
        cleaned = (value or "").strip()
        if len(cleaned) < 2:
            raise serializers.ValidationError("Please enter your full name (at least 2 characters).")
        return cleaned

    def validate_phone(self, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = re.sub(r"[\s\-()]+", "", value.strip())
        if not cleaned:
            return None
        if not re.fullmatch(r"\+?\d{10,15}", cleaned):
            raise serializers.ValidationError(
                "Please enter a valid 10-to-15 digit mobile number."
            )
        qs = User.objects.filter(phone=cleaned)
        if self.instance is not None:
            qs = qs.exclude(pk=self.instance.user_id)
        if qs.exists():
            raise serializers.ValidationError(
                "This mobile number is already registered with another account."
            )
        return cleaned

    @transaction.atomic
    def update(self, instance, validated_data):
        user_data = validated_data.pop("user", {})
        if user_data:
            for attr, val in user_data.items():
                setattr(instance.user, attr, val if val != "" else None)
            try:
                instance.user.save(update_fields=list(user_data.keys()))
            except IntegrityError as exc:
                raise serializers.ValidationError(
                    {"phone": ["This mobile number is already registered with another account."]}
                ) from exc
        return super().update(instance, validated_data)


class AddressSerializer(serializers.ModelSerializer):
    class Meta:
        model = Address
        fields = [
            "id",
            "full_name",
            "phone",
            "address_line_1",
            "address_line_2",
            "landmark",
            "city",
            "state",
            "pincode",
            "country",
            "address_type",
            "is_default_shipping",
            "is_default_billing",
            "created_at",
        ]
        read_only_fields = ["id", "created_at"]

    def validate_pincode(self, value):
        cleaned = value.strip()
        if not cleaned.isdigit() or len(cleaned) != 6:
            raise serializers.ValidationError("Pincode must be a valid 6-digit number.")
        return cleaned

    @transaction.atomic
    def create(self, validated_data):
        user = self.context["request"].user
        if validated_data.get("is_default_shipping"):
            Address.objects.filter(user=user, is_default_shipping=True).update(is_default_shipping=False)
        if validated_data.get("is_default_billing"):
            Address.objects.filter(user=user, is_default_billing=True).update(is_default_billing=False)
        return Address.objects.create(user=user, **validated_data)

    @transaction.atomic
    def update(self, instance, validated_data):
        if validated_data.get("is_default_shipping"):
            Address.objects.filter(user=instance.user, is_default_shipping=True).exclude(
                pk=instance.pk
            ).update(is_default_shipping=False)
        if validated_data.get("is_default_billing"):
            Address.objects.filter(user=instance.user, is_default_billing=True).exclude(
                pk=instance.pk
            ).update(is_default_billing=False)
        return super().update(instance, validated_data)


class WishlistSerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(source="product.name", read_only=True)
    product_slug = serializers.SlugField(source="product.slug", read_only=True)
    primary_image = serializers.SerializerMethodField()
    min_price = serializers.SerializerMethodField()
    default_variant_id = serializers.SerializerMethodField()

    class Meta:
        model = Wishlist
        fields = [
            "id",
            "product",
            "product_name",
            "product_slug",
            "primary_image",
            "min_price",
            "default_variant_id",
            "created_at",
        ]
        read_only_fields = ["id", "created_at"]

    def get_primary_image(self, obj):
        img = obj.product.images.filter(is_primary=True).first() or obj.product.images.first()
        if not img:
            return None
        request = self.context.get("request")
        return request.build_absolute_uri(img.image.url) if request else img.image.url

    def get_min_price(self, obj):
        variants = [v for v in obj.product.variants.all() if v.is_active]
        if not variants:
            return None
        return str(min(v.effective_price for v in variants))

    def get_default_variant_id(self, obj):
        variants = [v for v in obj.product.variants.all() if v.is_active]
        if not variants:
            return None
        return str(min(variants, key=lambda v: v.effective_price).id)
