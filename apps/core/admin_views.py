from django.db.models import Q
from django.utils import timezone
from rest_framework import serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import require_admin_permission
from apps.accounts.services import log_audit_event
from apps.core.models import (
    HeroBanner,
    LandingPageConfig,
    LandingPageSection,
    PolicyAttachment,
    PolicyPage,
    WebsiteSettings,
)
from apps.core.policy_seed import ensure_default_policy_pages
from apps.core.serializers import (
    HeroBannerSerializer,
    LandingPageConfigSerializer,
    LandingPageSectionSerializer,
    PolicyPageAdminSerializer,
)
from apps.core.views import invalidate_policy_cache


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


ALLOWED_POLICY_UPLOAD_TYPES = {
    "image/png": True,
    "image/jpeg": True,
    "image/jpg": True,
    "image/webp": True,
    "image/gif": True,
    "application/pdf": False,
    "application/msword": False,
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": False,
    "text/plain": False,
}
MAX_POLICY_UPLOAD_BYTES = 5 * 1024 * 1024


class AdminPolicyPageViewSet(viewsets.ModelViewSet):
    """Admin CRUD + publish/unpublish for dynamic policy & legal pages."""

    serializer_class = PolicyPageAdminSerializer
    permission_classes = [require_admin_permission("settings.edit")]

    def get_queryset(self):
        ensure_default_policy_pages(PolicyPage)
        qs = PolicyPage.objects.all().order_by("display_order", "title")
        category = self.request.query_params.get("category")
        page_status = self.request.query_params.get("status")
        search = (self.request.query_params.get("search") or "").strip()
        if category:
            qs = qs.filter(category=category)
        if page_status:
            qs = qs.filter(status=page_status)
        if search:
            qs = qs.filter(
                Q(title__icontains=search)
                | Q(slug__icontains=search)
                | Q(short_description__icontains=search)
            )
        return qs

    def perform_create(self, serializer):
        obj = serializer.save(created_by=self.request.user, updated_by=self.request.user)
        invalidate_policy_cache(obj.slug)
        log_audit_event(
            actor=self.request.user,
            action="policy.created",
            target_model="PolicyPage",
            target_id=str(obj.id),
            changes={"slug": obj.slug, "status": obj.status},
            request=self.request,
        )

    def perform_update(self, serializer):
        old_slug = serializer.instance.slug
        obj = serializer.save(updated_by=self.request.user)
        invalidate_policy_cache(old_slug)
        if obj.slug != old_slug:
            invalidate_policy_cache(obj.slug)
        log_audit_event(
            actor=self.request.user,
            action="policy.updated",
            target_model="PolicyPage",
            target_id=str(obj.id),
            changes={"slug": obj.slug, "status": obj.status},
            request=self.request,
        )

    def perform_destroy(self, instance):
        slug = instance.slug
        instance_id = str(instance.id)
        instance.delete()
        invalidate_policy_cache(slug)
        log_audit_event(
            actor=self.request.user,
            action="policy.deleted",
            target_model="PolicyPage",
            target_id=instance_id,
            changes={"slug": slug},
            request=self.request,
        )

    @action(detail=True, methods=["post"])
    def publish(self, request, pk=None):
        policy = self.get_object()
        policy.status = PolicyPage.Status.PUBLISHED
        policy.published_at = timezone.now()
        policy.updated_by = request.user
        policy.save(update_fields=["status", "published_at", "updated_by", "updated_at"])
        invalidate_policy_cache(policy.slug)
        log_audit_event(
            actor=request.user,
            action="policy.published",
            target_model="PolicyPage",
            target_id=str(policy.id),
            changes={"slug": policy.slug},
            request=request,
        )
        return Response(self.get_serializer(policy).data)

    @action(detail=True, methods=["post"])
    def unpublish(self, request, pk=None):
        policy = self.get_object()
        policy.status = PolicyPage.Status.DRAFT
        policy.updated_by = request.user
        policy.save(update_fields=["status", "updated_by", "updated_at"])
        invalidate_policy_cache(policy.slug)
        log_audit_event(
            actor=request.user,
            action="policy.unpublished",
            target_model="PolicyPage",
            target_id=str(policy.id),
            changes={"slug": policy.slug},
            request=request,
        )
        return Response(self.get_serializer(policy).data)


class AdminPolicyAttachmentUploadView(APIView):
    """Upload validated image or document attachment for rich-text policy content."""

    permission_classes = [require_admin_permission("settings.edit")]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        uploaded = request.FILES.get("file")
        if not uploaded:
            return Response({"detail": "No file provided."}, status=status.HTTP_400_BAD_REQUEST)

        content_type = (uploaded.content_type or "").lower()
        if content_type not in ALLOWED_POLICY_UPLOAD_TYPES:
            return Response(
                {
                    "detail": "Unsupported file type. Allowed: PNG, JPG, WEBP, GIF, PDF, DOC, DOCX, TXT."
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        if uploaded.size > MAX_POLICY_UPLOAD_BYTES:
            return Response(
                {"detail": "File size must be 5MB or less."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        policy_id = request.data.get("policy_id")
        policy = PolicyPage.objects.filter(pk=policy_id).first() if policy_id else None

        uploaded.seek(0)
        attachment = PolicyAttachment.objects.create(
            policy=policy,
            file_name=(uploaded.name or "attachment")[:255],
            content_type=content_type,
            file_size=uploaded.size,
            file_data=uploaded.read(),
            is_image=ALLOWED_POLICY_UPLOAD_TYPES[content_type],
            uploaded_by=request.user,
        )
        path = f"/api/v1/policies/attachments/{attachment.id}/"
        return Response(
            {
                "id": str(attachment.id),
                "file_name": attachment.file_name,
                "content_type": attachment.content_type,
                "is_image": attachment.is_image,
                "url": request.build_absolute_uri(path),
                "path": path,
            },
            status=status.HTTP_201_CREATED,
        )
