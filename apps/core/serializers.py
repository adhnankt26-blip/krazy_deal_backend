from django.utils import timezone
from django.utils.text import slugify
from rest_framework import serializers

from apps.core.models import HeroBanner, LandingPageConfig, LandingPageSection, PolicyPage
from apps.core.sanitizer import sanitize_html


def resolve_banner_image_url(banner: HeroBanner, variant: str, request=None) -> str | None:
    if variant == "mobile":
        if banner.mobile_image_data:
            path = f"/api/v1/settings/banners/{banner.id}/image/?variant=mobile"
            return request.build_absolute_uri(path) if request else path
        if banner.mobile_image_url:
            return banner.mobile_image_url
        return None
    if banner.desktop_image_data:
        path = f"/api/v1/settings/banners/{banner.id}/image/?variant=desktop"
        return request.build_absolute_uri(path) if request else path
    if banner.desktop_image_url:
        return banner.desktop_image_url
    return None


def resolve_banner_video_url(banner: HeroBanner, request=None) -> str | None:
    if banner.video_data:
        path = f"/api/v1/settings/banners/{banner.id}/video/"
        return request.build_absolute_uri(path) if request else path
    if banner.video_url:
        return banner.video_url
    return None


class HeroBannerSerializer(serializers.ModelSerializer):
    desktop_image = serializers.ImageField(write_only=True, required=False, allow_null=True)
    mobile_image = serializers.ImageField(write_only=True, required=False, allow_null=True)
    video = serializers.FileField(write_only=True, required=False, allow_null=True)
    desktop_image_src = serializers.SerializerMethodField()
    mobile_image_src = serializers.SerializerMethodField()
    video_src = serializers.SerializerMethodField()

    class Meta:
        model = HeroBanner
        fields = [
            "id",
            "title",
            "subtitle",
            "description",
            "badge",
            "cta_text",
            "cta_url",
            "desktop_image",
            "mobile_image",
            "video",
            "desktop_image_url",
            "mobile_image_url",
            "video_url",
            "desktop_image_src",
            "mobile_image_src",
            "video_src",
            "display_order",
            "is_active",
            "start_date",
            "end_date",
            "created_at",
        ]
        read_only_fields = ["id", "desktop_image_src", "mobile_image_src", "video_src", "created_at"]

    def get_desktop_image_src(self, obj) -> str | None:
        return resolve_banner_image_url(obj, "desktop", self.context.get("request"))

    def get_mobile_image_src(self, obj) -> str | None:
        return resolve_banner_image_url(obj, "mobile", self.context.get("request"))

    def get_video_src(self, obj) -> str | None:
        return resolve_banner_video_url(obj, self.context.get("request"))

    def _apply_images(self, validated_data):
        desktop = validated_data.pop("desktop_image", None)
        mobile = validated_data.pop("mobile_image", None)
        video = validated_data.pop("video", None)
        if desktop is not None:
            desktop.seek(0)
            validated_data["desktop_image_data"] = desktop.read()
            validated_data["desktop_content_type"] = getattr(desktop, "content_type", "") or "image/jpeg"
        if mobile is not None:
            mobile.seek(0)
            validated_data["mobile_image_data"] = mobile.read()
            validated_data["mobile_content_type"] = getattr(mobile, "content_type", "") or "image/jpeg"
        if video is not None:
            if video.size > 50 * 1024 * 1024:
                raise serializers.ValidationError({"video": "Video size must be 50MB or less."})
            video.seek(0)
            validated_data["video_data"] = video.read()
            validated_data["video_content_type"] = getattr(video, "content_type", "") or "video/mp4"
        return validated_data

    def create(self, validated_data):
        return super().create(self._apply_images(validated_data))

    def update(self, instance, validated_data):
        return super().update(instance, self._apply_images(validated_data))


class LandingPageConfigSerializer(serializers.ModelSerializer):
    class Meta:
        model = LandingPageConfig
        fields = [
            "id",
            "is_enabled",
            "hero_badge",
            "hero_title",
            "hero_subtitle",
            "hero_cta_text",
            "hero_cta_url",
            "updated_at",
        ]
        read_only_fields = ["id", "updated_at"]


class LandingPageSectionSerializer(serializers.ModelSerializer):
    category_name = serializers.CharField(source="category.name", read_only=True)

    class Meta:
        model = LandingPageSection
        fields = [
            "id",
            "title",
            "eyebrow",
            "description",
            "section_type",
            "layout",
            "category",
            "category_name",
            "products",
            "display_order",
            "is_active",
            "start_date",
            "end_date",
            "created_at",
        ]
        read_only_fields = ["id", "category_name", "created_at"]


class PublicPolicyPageSerializer(serializers.ModelSerializer):
    """Public read-only serializer for published policy pages."""

    class Meta:
        model = PolicyPage
        fields = [
            "id",
            "title",
            "slug",
            "category",
            "footer_group",
            "short_description",
            "content",
            "published_at",
            "updated_at",
            "display_order",
        ]


class PolicyPageAdminSerializer(serializers.ModelSerializer):
    """Admin serializer with XSS HTML sanitization and slug normalization."""

    class Meta:
        model = PolicyPage
        fields = [
            "id",
            "title",
            "slug",
            "category",
            "footer_group",
            "short_description",
            "content",
            "status",
            "published_at",
            "display_order",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "published_at", "created_at", "updated_at"]

    def validate_slug(self, value: str) -> str:
        normalized = slugify(value)
        if not normalized:
            raise serializers.ValidationError("Slug must contain letters or numbers.")
        qs = PolicyPage.objects.filter(slug=normalized)
        if self.instance is not None:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("A policy page with this slug already exists.")
        return normalized

    def validate_content(self, value: str) -> str:
        return sanitize_html(value)

    def create(self, validated_data):
        if validated_data.get("status") == PolicyPage.Status.PUBLISHED:
            validated_data["published_at"] = timezone.now()
        return super().create(validated_data)

    def update(self, instance, validated_data):
        new_status = validated_data.get("status", instance.status)
        if new_status == PolicyPage.Status.PUBLISHED and not instance.published_at:
            validated_data["published_at"] = timezone.now()
        return super().update(instance, validated_data)
