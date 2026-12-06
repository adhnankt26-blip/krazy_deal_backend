from rest_framework import generics, viewsets
from rest_framework.permissions import AllowAny

from apps.accounts.permissions import require_admin_permission
from apps.accounts.services import log_audit_event
from apps.categories.models import Category
from apps.categories.serializers import AdminCategorySerializer, CategorySerializer


class PublicCategoryListView(generics.ListAPIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    serializer_class = CategorySerializer
    pagination_class = None

    def get_queryset(self):
        return (
            Category.objects.filter(is_active=True, parent__isnull=True)
            .prefetch_related("children")
            .order_by("sort_order", "name")
        )


class PublicCategoryDetailView(generics.RetrieveAPIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    serializer_class = CategorySerializer
    lookup_field = "slug"

    def get_queryset(self):
        return Category.objects.filter(is_active=True).prefetch_related("children")


class AdminCategoryViewSet(viewsets.ModelViewSet):
    queryset = Category.objects.all().order_by("sort_order", "name")
    serializer_class = AdminCategorySerializer
    permission_classes = [require_admin_permission("products.manage")]
    search_fields = ["name", "slug"]

    def perform_create(self, serializer):
        cat = serializer.save()
        log_audit_event(
            actor=self.request.user,
            action="category.created",
            target_model="Category",
            target_id=str(cat.id),
            changes={"name": cat.name, "slug": cat.slug},
            request=self.request,
        )
