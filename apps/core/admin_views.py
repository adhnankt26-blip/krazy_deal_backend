from rest_framework import serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import require_admin_permission
from apps.accounts.services import log_audit_event
from apps.core.models import HeroBanner, LandingPageConfig, LandingPageSection, WebsiteSettings
from apps.core.serializers import (
    HeroBannerSerializer,
    LandingPageConfigSerializer,
    LandingPageSectionSerializer,
)


class AdminWebsiteSettingsSerializer(serializers.ModelSerializer):
    class Meta:
        model = WebsiteSettings
        fields = [
            "id",
            "site_name",
            "tagline",
            "primary_color",
            "secondary_color",
            "support_email",
            "support_phone",
            "gstin",
            "company_address",
            "default_shipping_fee",
            "free_shipping_threshold",
            "hero_banners",
            "return_policy",
            "social_links",
            "seo_title",
            "seo_description",
            "updated_at",
        ]
        read_only_fields = ["id", "updated_at"]


class AdminWebsiteSettingsView(APIView):
    permission_classes = [require_admin_permission("settings.edit")]

    def _get_settings(self) -> WebsiteSettings:
        obj = WebsiteSettings.objects.filter(is_active=True).first()
        if not obj:
            obj = WebsiteSettings.objects.create(site_name="KrazyDeal", is_active=True)
        return obj

    def get(self, request):
        return Response(AdminWebsiteSettingsSerializer(self._get_settings()).data)

    def patch(self, request):
        obj = self._get_settings()
        serializer = AdminWebsiteSettingsSerializer(obj, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        log_audit_event(
            actor=request.user,
            action="settings.updated",
            target_model="WebsiteSettings",
            target_id=str(obj.id),
            changes=serializer.validated_data,
            request=request,
        )
        return Response(serializer.data, status=status.HTTP_200_OK)


class AdminHeroBannerViewSet(viewsets.ModelViewSet):
    queryset = HeroBanner.objects.all().order_by("display_order", "-created_at")
    serializer_class = HeroBannerSerializer
    permission_classes = [require_admin_permission("settings.edit")]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    @action(detail=False, methods=["post"])
    def reorder(self, request):
        ids = request.data.get("ordered_ids", [])
        for idx, banner_id in enumerate(ids):
            HeroBanner.objects.filter(pk=banner_id).update(display_order=idx)
        return Response({"status": "ok"})


class AdminLandingConfigView(APIView):
    permission_classes = [require_admin_permission("settings.edit")]

    def _get_config(self) -> LandingPageConfig:
        obj = LandingPageConfig.objects.first()
        if not obj:
            obj = LandingPageConfig.objects.create()
        return obj

    def get(self, request):
        return Response(LandingPageConfigSerializer(self._get_config()).data)

    def patch(self, request):
        obj = self._get_config()
        serializer = LandingPageConfigSerializer(obj, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


class AdminLandingSectionViewSet(viewsets.ModelViewSet):
    queryset = LandingPageSection.objects.select_related("category").prefetch_related("products").all()
    serializer_class = LandingPageSectionSerializer
    permission_classes = [require_admin_permission("settings.edit")]

    @action(detail=False, methods=["post"])
    def reorder(self, request):
        ids = request.data.get("ordered_ids", [])
        for idx, sec_id in enumerate(ids):
            LandingPageSection.objects.filter(pk=sec_id).update(display_order=idx)
        return Response({"status": "ok"})
