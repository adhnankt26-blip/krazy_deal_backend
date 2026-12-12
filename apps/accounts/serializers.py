import re

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from rest_framework import serializers

from apps.accounts.models import AuditLog, Role, User
from apps.customers.models import CustomerProfile


class UserSummarySerializer(serializers.ModelSerializer):
    role = serializers.SerializerMethodField()
    permissions = serializers.SerializerMethodField()
    avatar_url = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            "id",
            "email",
            "phone",
            "full_name",
            "user_type",
            "is_email_verified",
            "avatar_url",
            "role",
            "permissions",
            "created_at",
        ]
        read_only_fields = ["id", "email", "user_type", "is_email_verified", "avatar_url", "created_at"]

    def get_avatar_url(self, obj) -> str | None:
        profile = getattr(obj, "customer_profile", None)
        if not profile or not profile.avatar_data:
            return None
        ts = int(profile.updated_at.timestamp()) if profile.updated_at else 0
        path = f"/api/v1/customers/avatar/{profile.id}/?v={ts}"
        request = self.context.get("request")
        return request.build_absolute_uri(path) if request else path

    def get_role(self, obj):
        if obj.user_type != User.UserType.ADMIN:
            return None
        profile = getattr(obj, "admin_profile", None)
        if not profile:
            return "super_admin" if obj.is_superuser else None
        if profile.is_super_admin or obj.is_superuser:
            return "super_admin"
        return profile.role.slug if profile.role else None

    def get_permissions(self, obj):
        if obj.user_type != User.UserType.ADMIN:
            return []
        profile = getattr(obj, "admin_profile", None)
        if obj.is_superuser or (profile and profile.is_super_admin):
            return ["*"]
        if profile and profile.role:
            return profile.role.permissions or []
        return []


class RegisterSerializer(serializers.ModelSerializer):
    full_name = serializers.CharField(max_length=150)
    email = serializers.EmailField(
        error_messages={"invalid": "Invalid email address."}
    )
    phone = serializers.CharField(
        max_length=20, required=False, allow_blank=True, allow_null=True
    )
    password = serializers.CharField(write_only=True, min_length=8)

    class Meta:
        model = User
        fields = ["email", "phone", "full_name", "password"]

    def validate_full_name(self, value: str) -> str:
        cleaned = " ".join((value or "").split())
        if len(cleaned) < 2:
            raise serializers.ValidationError("Please enter your full name (at least 2 characters).")
        return cleaned

    def validate_email(self, value: str) -> str:
        normalized = (value or "").strip().lower()
        if User.objects.filter(email__iexact=normalized).exists():
            raise serializers.ValidationError("Email already registered.")
        return normalized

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
        if User.objects.filter(phone=cleaned).exists():
            raise serializers.ValidationError("Mobile number already registered.")
        return cleaned

    def validate_password(self, value: str) -> str:
        try:
            validate_password(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(
                list(exc.messages) if exc.messages else ["Password does not meet requirements."]
            ) from exc
        return value

    @transaction.atomic
    def create(self, validated_data):
        password = validated_data.pop("password")
        user = User.objects.create_user(
            password=password,
            user_type=User.UserType.CUSTOMER,
            **validated_data,
        )
        CustomerProfile.objects.create(user=user)
        return user


class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True)
    set_cookies = serializers.BooleanField(default=True, required=False)


class PasswordResetRequestSerializer(serializers.Serializer):
    email = serializers.EmailField()


class PasswordResetConfirmSerializer(serializers.Serializer):
    uid = serializers.CharField()
    token = serializers.CharField()
    new_password = serializers.CharField(write_only=True, min_length=8)

    def validate_new_password(self, value):
        validate_password(value)
        return value


class RoleSerializer(serializers.ModelSerializer):
    class Meta:
        model = Role
        fields = ["id", "name", "slug", "description", "permissions", "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]


class AuditLogSerializer(serializers.ModelSerializer):
    actor_email = serializers.EmailField(source="actor.email", read_only=True, default=None)

    class Meta:
        model = AuditLog
        fields = [
            "id",
            "actor",
            "actor_email",
            "action",
            "target_model",
            "target_id",
            "changes",
            "ip_address",
            "created_at",
        ]
