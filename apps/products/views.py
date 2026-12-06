from django.db.models import Min
from django.shortcuts import get_object_or_404
from rest_framework import generics, status, viewsets
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny, IsAuthenticatedOrReadOnly
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import require_admin_permission
from apps.accounts.services import log_audit_event
from apps.inventory.models import Inventory
from apps.orders.models import Order, OrderItem
from apps.products.filters import ProductFilter
from apps.products.models import Product, ProductImage, ProductVariant, ProductVideo, Review
from apps.products.serializers import (
    AdminProductImageSerializer,
    AdminProductSerializer,
    AdminProductVariantSerializer,
    AdminProductVideoSerializer,
    ProductDetailSerializer,
    ProductListSerializer,
    ReviewSerializer,
)


class PublicProductListView(generics.ListAPIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    serializer_class = ProductListSerializer
    filterset_class = ProductFilter
    search_fields = ["name", "brand", "short_description", "category__name"]

    def get_queryset(self):
        qs = (
            Product.objects.filter(status=Product.Status.ACTIVE)
            .select_related("category")
            .prefetch_related("images", "variants__inventory", "reviews")
            .annotate(lowest_price=Min("variants__selling_price"))
        )
        sort = self.request.query_params.get("sort")
        if sort == "price_asc":
            qs = qs.order_by("lowest_price")
        elif sort == "price_desc":
            qs = qs.order_by("-lowest_price")
        else:
            qs = qs.order_by("-created_at")
        return qs


class ProductSuggestionsView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        q = request.query_params.get("q", "").strip()
        if len(q) < 2:
            return Response({"suggestions": []})
        products = Product.objects.filter(
            status=Product.Status.ACTIVE, name__icontains=q
        ).values("id", "name", "slug", "brand")[:8]
        return Response({"suggestions": list(products)})


class PublicProductDetailView(generics.RetrieveAPIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    serializer_class = ProductDetailSerializer
    lookup_field = "slug"

    def get_queryset(self):
        return (
            Product.objects.filter(status=Product.Status.ACTIVE)
            .select_related("category")
            .prefetch_related("images", "videos", "variants__inventory", "reviews")
        )


class DeliveryCheckerView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request, slug):
        get_object_or_404(Product, slug=slug, status=Product.Status.ACTIVE)
        pincode = str(request.data.get("pincode", "")).strip()
        if not pincode.isdigit() or len(pincode) != 6:
            return Response(
                {"serviceable": False, "detail": "Enter a valid 6-digit Indian pincode."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        # Metro pincodes (11/40/56/60/70/50) get faster ETA
        metro_prefixes = ("11", "40", "56", "60", "70", "50")
        eta_days = "2-3 business days" if pincode.startswith(metro_prefixes) else "4-6 business days"
        return Response(
            {
                "serviceable": True,
                "pincode": pincode,
                "estimated_delivery": eta_days,
                "cod_available": False,
            }
        )


class ProductReviewListCreateView(generics.ListCreateAPIView):
    serializer_class = ReviewSerializer
    permission_classes = [IsAuthenticatedOrReadOnly]

    def get_queryset(self):
        return (
            Review.objects.filter(product__slug=self.kwargs["slug"], is_approved=True)
            .select_related("user")
            .order_by("-created_at")
        )

    def perform_create(self, serializer):
        product = get_object_or_404(Product, slug=self.kwargs["slug"], status=Product.Status.ACTIVE)
        verified = OrderItem.objects.filter(
            order__user=self.request.user,
            order__status=Order.OrderStatus.DELIVERED,
            variant__product=product,
        ).exists()
        serializer.save(user=self.request.user, product=product, is_verified_purchase=verified)


class AdminProductViewSet(viewsets.ModelViewSet):
    queryset = Product.objects.select_related("category").all().order_by("-created_at")
    serializer_class = AdminProductSerializer
    permission_classes = [require_admin_permission("products.manage")]
    search_fields = ["name", "slug", "brand", "hsn_code"]
    filterset_fields = ["status", "category", "is_featured"]

    def perform_create(self, serializer):
        prod = serializer.save()
        log_audit_event(
            actor=self.request.user,
            action="product.created",
            target_model="Product",
            target_id=str(prod.id),
            changes={"name": prod.name, "slug": prod.slug},
            request=self.request,
        )


class AdminProductVariantViewSet(viewsets.ModelViewSet):
    queryset = ProductVariant.objects.select_related("product").all()
    serializer_class = AdminProductVariantSerializer
    permission_classes = [require_admin_permission("products.manage")]
    search_fields = ["sku", "name", "product__name"]

    def perform_create(self, serializer):
        variant = serializer.save()
        Inventory.objects.get_or_create(variant=variant)


class AdminProductImageViewSet(viewsets.ModelViewSet):
    queryset = ProductImage.objects.select_related("product").all()
    serializer_class = AdminProductImageSerializer
    permission_classes = [require_admin_permission("products.manage")]
    parser_classes = [MultiPartParser, FormParser, JSONParser]
    filterset_fields = ["product"]

    def perform_create(self, serializer):
        product = serializer.validated_data["product"]
        if serializer.validated_data.get("is_primary"):
            ProductImage.objects.filter(product=product, is_primary=True).update(is_primary=False)
        serializer.save()

    def perform_update(self, serializer):
        if serializer.validated_data.get("is_primary"):
            ProductImage.objects.filter(
                product=serializer.instance.product, is_primary=True
            ).exclude(pk=serializer.instance.pk).update(is_primary=False)
        serializer.save()


class AdminProductVideoViewSet(viewsets.ModelViewSet):
    queryset = ProductVideo.objects.select_related("product").all()
    serializer_class = AdminProductVideoSerializer
    permission_classes = [require_admin_permission("products.manage")]
    parser_classes = [MultiPartParser, FormParser, JSONParser]
    filterset_fields = ["product"]
