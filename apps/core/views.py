from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.models import WebsiteSettings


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
