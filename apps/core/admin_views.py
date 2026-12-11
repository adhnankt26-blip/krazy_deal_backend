from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import require_admin_permission
from apps.accounts.services import log_audit_event
from apps.core.models import WebsiteSettings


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
