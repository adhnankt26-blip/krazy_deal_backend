import difflib
import json
import re
import urllib.request

from django.db.models import Min, Q
from django.db.models.deletion import ProtectedError
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import generics, status, viewsets
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny, IsAuthenticated, IsAuthenticatedOrReadOnly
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
        elif sort == "popular":
            qs = qs.order_by("-is_bestseller", "-is_trending", "display_order", "-created_at")
        else:
            qs = qs.order_by("display_order", "-created_at")
        return qs

    def filter_queryset(self, queryset):
        qs = super().filter_queryset(queryset)
        search_q = self.request.query_params.get("search", "").strip()
        if search_q and not qs.exists():
            candidates = list(
                Product.objects.filter(status=Product.Status.ACTIVE).values_list("id", "name")
            )
            name_map = {name.lower(): pid for pid, name in candidates}
            matches = difflib.get_close_matches(
                search_q.lower(), list(name_map.keys()), n=8, cutoff=0.45
            )
            if matches:
                matched_ids = [name_map[m] for m in matches]
                qs = queryset.filter(id__in=matched_ids)
        return qs


class ProductSuggestionsView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        q = request.query_params.get("q", "").strip()
        popular = list(
            Product.objects.filter(status=Product.Status.ACTIVE)
            .order_by("-is_featured", "-is_trending", "display_order", "-created_at")
            .values("id", "name", "slug", "brand")[:6]
        )
        if len(q) < 2:
            return Response({"suggestions": [], "popular": popular})

        products = list(
            Product.objects.filter(status=Product.Status.ACTIVE)
            .filter(
                Q(name__icontains=q)
                | Q(brand__icontains=q)
                | Q(category__name__icontains=q)
            )
            .values("id", "name", "slug", "brand")[:8]
        )
        if len(products) < 3:
            all_active = list(
                Product.objects.filter(status=Product.Status.ACTIVE).values(
                    "id", "name", "slug", "brand"
                )
            )
            existing_ids = {p["id"] for p in products}
            names = {p["name"].lower(): p for p in all_active}
            close = difflib.get_close_matches(q.lower(), list(names.keys()), n=5, cutoff=0.45)
            for m in close:
                item = names[m]
                if item["id"] not in existing_ids:
                    products.append(item)
                    existing_ids.add(item["id"])

        return Response({"suggestions": products[:8], "popular": popular})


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


class ProductImageFileView(APIView):
    """Serve persistent product image bytes stored in PostgreSQL."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request, pk):
        img = get_object_or_404(ProductImage, pk=pk)
        if not img.image_data:
            return Response(status=status.HTTP_404_NOT_FOUND)
        resp = HttpResponse(bytes(img.image_data), content_type=img.content_type or "image/jpeg")
        resp["Cache-Control"] = "public, max-age=86400"
        return resp


_VIDEO_RANGE_RE = re.compile(r"bytes=(\d*)-(\d*)")


class ProductVideoFileView(APIView):
    """Serve persistent product video bytes stored in PostgreSQL with HTTP Range support."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request, pk):
        vid = get_object_or_404(ProductVideo, pk=pk)
        if not vid.video_data:
            return Response(status=status.HTTP_404_NOT_FOUND)

        raw = bytes(vid.video_data)
        total_len = len(raw)
        content_type = vid.content_type or "video/mp4"
        range_header = request.META.get("HTTP_RANGE", "").strip()

        if range_header:
            match = _VIDEO_RANGE_RE.match(range_header)
            if match:
                start_str, end_str = match.groups()
                start = int(start_str) if start_str else 0
                end = int(end_str) if end_str else total_len - 1
                if start >= total_len or end < start:
                    resp = HttpResponse(status=416)
                    resp["Content-Range"] = f"bytes */{total_len}"
                    return resp
                end = min(end, total_len - 1)
                chunk = raw[start : end + 1]
                resp = HttpResponse(chunk, status=206, content_type=content_type)
                resp["Content-Length"] = str(len(chunk))
                resp["Content-Range"] = f"bytes {start}-{end}/{total_len}"
                resp["Accept-Ranges"] = "bytes"
                resp["Cache-Control"] = "public, max-age=86400"
                return resp

        resp = HttpResponse(raw, content_type=content_type)
        resp["Content-Length"] = str(total_len)
        resp["Accept-Ranges"] = "bytes"
        resp["Cache-Control"] = "public, max-age=86400"
        return resp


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

        city = ""
        state = ""
        district = ""
        try:
            req = urllib.request.Request(
                f"https://api.postalpincode.in/pincode/{pincode}",
                headers={"User-Agent": "KrazyDeal/1.0"},
            )
            with urllib.request.urlopen(req, timeout=3) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            if isinstance(payload, list) and payload:
                entry = payload[0]
                if entry.get("Status") == "Error":
                    return Response(
                        {"serviceable": False, "detail": "Invalid or unserviceable Indian pincode."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                offices = entry.get("PostOffice") or []
                if offices:
                    po = offices[0]
                    city = po.get("Block") if po.get("Block") not in (None, "", "NA") else po.get("District", "")
                    district = po.get("District", "")
                    state = po.get("State", "")
        except Exception:
            pass

        # Metro pincodes (11/40/56/60/70/50) get faster ETA
        metro_prefixes = ("11", "40", "56", "60", "70", "50")
        eta_days = "2-3 business days" if pincode.startswith(metro_prefixes) else "4-6 business days"
        return Response(
            {
                "serviceable": True,
                "pincode": pincode,
                "city": city,
                "district": district,
                "state": state,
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


class ProductReviewDetailView(generics.DestroyAPIView):
    serializer_class = ReviewSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return Review.objects.filter(
            product__slug=self.kwargs["slug"],
            user=self.request.user,
        )


class AdminProductViewSet(viewsets.ModelViewSet):
    serializer_class = AdminProductSerializer
    permission_classes = [require_admin_permission("products.manage")]
    search_fields = ["name", "slug", "brand", "hsn_code"]
    filterset_fields = ["status", "category", "is_featured"]

    def get_queryset(self):
        qs = Product.objects.select_related("category").all().order_by("-created_at")
        if self.request.query_params.get("include_archived") != "true":
            qs = qs.exclude(status=Product.Status.ARCHIVED)
        return qs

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

    def destroy(self, request, *args, **kwargs):
        instance = self.get_object()
        try:
            return super().destroy(request, *args, **kwargs)
        except ProtectedError:
            # Product has existing orders; archive it so order history & GST invoices remain intact
            instance.status = Product.Status.ARCHIVED
            instance.save(update_fields=["status", "updated_at"])
            instance.variants.update(is_active=False)
            log_audit_event(
                actor=request.user,
                action="product.archived",
                target_model="Product",
                target_id=str(instance.id),
                changes={"name": instance.name, "reason": "referenced_by_orders"},
                request=request,
            )
            return Response(
                {"detail": "Product had existing orders and was archived."},
                status=status.HTTP_200_OK,
            )


class AdminProductVariantViewSet(viewsets.ModelViewSet):
    queryset = ProductVariant.objects.select_related("product").all()
    serializer_class = AdminProductVariantSerializer
    permission_classes = [require_admin_permission("products.manage")]
    filterset_fields = ["product"]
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
