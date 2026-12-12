from django.core.cache import cache
from django.db.models import Min, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.models import (
    HeroBanner,
    LandingPageConfig,
    LandingPageSection,
    PolicyAttachment,
    PolicyPage,
    WebsiteSettings,
)
from apps.core.serializers import (
    HeroBannerSerializer,
    LandingPageConfigSerializer,
    PublicPolicyPageSerializer,
)
from apps.products.models import Product
from apps.products.serializers import ProductListSerializer


class HealthCheckView(APIView):
    """Public readiness/liveness endpoint for load balancers and monitoring."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        return Response(
            {
                "status": "ok",
                "service": "krazydeal-backend",
                "version": "1.0.0",
            }
        )


class PublicWebsiteSettingsView(APIView):
    """Public storefront configuration (branding, colors, banners, SEO)."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        settings_obj = WebsiteSettings.objects.filter(is_active=True).first()
        if not settings_obj:
            return Response(
                {
                    "site_name": "KrazyDeal",
                    "tagline": "Curated Deals, Delivered Fast",
                    "primary_color": "#FF5A1F",
                    "secondary_color": "#0F172A",
                    "support_email": "support@krazydeal.in",
                    "support_phone": "",
                    "default_shipping_fee": "49.00",
                    "free_shipping_threshold": "499.00",
                    "hero_banners": [],
                    "return_policy": "7-day easy return & replacement on unused items in original packaging.",
                    "social_links": {},
                    "seo_title": "KrazyDeal — Modern Online Shopping",
                    "seo_description": "Shop curated products with fast delivery and secure Cashfree checkout.",
                }
            )
        return Response(
            {
                "site_name": settings_obj.site_name,
                "tagline": settings_obj.tagline,
                "logo": request.build_absolute_uri(settings_obj.logo.url) if settings_obj.logo else None,
                "primary_color": settings_obj.primary_color,
                "secondary_color": settings_obj.secondary_color,
                "support_email": settings_obj.support_email,
                "support_phone": settings_obj.support_phone,
                "default_shipping_fee": str(settings_obj.default_shipping_fee),
                "free_shipping_threshold": str(settings_obj.free_shipping_threshold),
                "hero_banners": settings_obj.hero_banners,
                "return_policy": settings_obj.return_policy,
                "social_links": settings_obj.social_links,
                "seo_title": settings_obj.seo_title,
                "seo_description": settings_obj.seo_description,
            }
        )


def _active_schedule_filter(qs):
    now = timezone.now()
    return qs.filter(
        Q(start_date__isnull=True) | Q(start_date__lte=now),
        Q(end_date__isnull=True) | Q(end_date__gte=now),
    )


class PublicHeroBannersView(APIView):
    """Public list of active, scheduled homepage slider banners."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        qs = _active_schedule_filter(HeroBanner.objects.filter(is_active=True)).order_by(
            "display_order", "-created_at"
        )
        return Response(HeroBannerSerializer(qs, many=True, context={"request": request}).data)


class PublicHeroBannerImageView(APIView):
    """Serve persistent desktop or mobile banner image bytes from PostgreSQL."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request, pk):
        banner = get_object_or_404(HeroBanner, pk=pk)
        variant = request.query_params.get("variant", "desktop")
        if variant == "mobile" and banner.mobile_image_data:
            data = bytes(banner.mobile_image_data)
            ctype = banner.mobile_content_type or "image/jpeg"
        elif banner.desktop_image_data:
            data = bytes(banner.desktop_image_data)
            ctype = banner.desktop_content_type or "image/jpeg"
        else:
            return Response(status=404)
        resp = HttpResponse(data, content_type=ctype)
        resp["Cache-Control"] = "public, max-age=3600"
        return resp


class PublicHeroBannerVideoView(APIView):
    """Serve persistent promotional banner video bytes from PostgreSQL."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request, pk):
        banner = get_object_or_404(HeroBanner, pk=pk)
        if not banner.video_data:
            return Response(status=404)
        resp = HttpResponse(
            bytes(banner.video_data),
            content_type=banner.video_content_type or "video/mp4",
        )
        resp["Cache-Control"] = "public, max-age=3600"
        return resp


class PublicLandingPageView(APIView):
    """Public /landing configuration and active scheduled sections with products."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        preview = request.query_params.get("preview") == "1"
        config = LandingPageConfig.objects.first()
        if not config:
            config = LandingPageConfig.objects.create()

        if not config.is_enabled and not preview:
            return Response({"is_enabled": False, "config": None, "sections": []})

        sections_qs = LandingPageSection.objects.select_related("category").prefetch_related("products")
        if not preview:
            sections_qs = _active_schedule_filter(sections_qs.filter(is_active=True))
        sections_qs = sections_qs.order_by("display_order", "-created_at")

        base_products = (
            Product.objects.filter(status=Product.Status.ACTIVE)
            .select_related("category")
            .prefetch_related("images", "variants")
            .annotate(min_price=Min("variants__selling_price"))
        )

        sections_payload = []
        for sec in sections_qs:
            if sec.section_type == LandingPageSection.SectionType.CUSTOM:
                sec_products = base_products.filter(
                    id__in=sec.products.values_list("id", flat=True)
                ).order_by("display_order", "-created_at")
            elif sec.section_type == LandingPageSection.SectionType.FEATURED:
                sec_products = base_products.filter(is_featured=True).order_by("display_order", "-created_at")[:8]
            elif sec.section_type == LandingPageSection.SectionType.BESTSELLER:
                sec_products = base_products.filter(is_bestseller=True).order_by("display_order", "-created_at")[:8]
            elif sec.section_type == LandingPageSection.SectionType.TRENDING:
                sec_products = base_products.filter(is_trending=True).order_by("display_order", "-created_at")[:8]
            elif sec.section_type == LandingPageSection.SectionType.RECOMMENDED:
                sec_products = base_products.filter(is_landing_page=True).order_by("display_order", "-created_at")[:8]
            elif sec.section_type == LandingPageSection.SectionType.CATEGORY and sec.category_id:
                sec_products = base_products.filter(
                    Q(category_id=sec.category_id) | Q(category__parent_id=sec.category_id)
                ).order_by("display_order", "-created_at")[:8]
            else:
                sec_products = base_products.filter(is_landing_page=True).order_by("-created_at")[:8]

            sections_payload.append(
                {
                    "id": str(sec.id),
                    "title": sec.title,
                    "eyebrow": sec.eyebrow,
                    "description": sec.description,
                    "section_type": sec.section_type,
                    "layout": sec.layout,
                    "category_slug": sec.category.slug if sec.category else None,
                    "category_name": sec.category.name if sec.category else None,
                    "products": ProductListSerializer(
                        sec_products, many=True, context={"request": request}
                    ).data,
                }
            )

        return Response(
            {
                "is_enabled": config.is_enabled or preview,
                "config": LandingPageConfigSerializer(config).data,
                "sections": sections_payload,
            }
        )


POLICY_LIST_CACHE_KEY = "policy_pages:published_list"


def invalidate_policy_cache(slug: str | None = None):
    """Invalidate cached published policy list and optional individual policy detail."""
    cache.delete(POLICY_LIST_CACHE_KEY)
    if slug:
        cache.delete(f"policy_pages:detail:{slug}")


class PublicPolicyListView(APIView):
    """Return published policy pages for the User App (cached & invalidated on publish/edit)."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        data = cache.get(POLICY_LIST_CACHE_KEY)
        if data is None:
            qs = PolicyPage.objects.filter(status=PolicyPage.Status.PUBLISHED).order_by(
                "display_order", "title"
            )
            data = PublicPolicyPageSerializer(qs, many=True).data
            cache.set(POLICY_LIST_CACHE_KEY, data, timeout=300)

        category = request.query_params.get("category")
        footer_group = request.query_params.get("footer_group")
        search = (request.query_params.get("search") or "").strip().lower()

        filtered = data
        if category:
            filtered = [item for item in filtered if item["category"] == category]
        if footer_group:
            filtered = [item for item in filtered if item["footer_group"] == footer_group]
        if search:
            filtered = [
                item
                for item in filtered
                if search in item["title"].lower()
                or search in (item["short_description"] or "").lower()
            ]
        return Response(filtered)


class PublicPolicyDetailView(APIView):
    """Return a single published policy page by slug."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request, slug: str):
        cache_key = f"policy_pages:detail:{slug}"
        data = cache.get(cache_key)
        if data is None:
            policy = PolicyPage.objects.filter(
                slug=slug, status=PolicyPage.Status.PUBLISHED
            ).first()
            if not policy:
                return Response(
                    {"detail": "Policy page not found."},
                    status=status.HTTP_404_NOT_FOUND,
                )
            data = PublicPolicyPageSerializer(policy).data
            cache.set(cache_key, data, timeout=300)
        return Response(data)


class PublicPolicyAttachmentView(APIView):
    """Serve uploaded policy images and documents."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request, pk):
        attachment = get_object_or_404(PolicyAttachment, pk=pk)
        response = HttpResponse(bytes(attachment.file_data), content_type=attachment.content_type)
        disposition = "inline" if attachment.is_image or attachment.content_type == "application/pdf" else "attachment"
        response["Content-Disposition"] = f'{disposition}; filename="{attachment.file_name}"'
        response["Cache-Control"] = "public, max-age=86400"
        return response
