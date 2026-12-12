from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import generics, status, viewsets
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.customers.models import Address, CustomerProfile, Wishlist
from apps.customers.serializers import (
    AddressSerializer,
    CustomerProfileSerializer,
    WishlistSerializer,
)
from apps.products.models import Product


class CustomerProfileView(generics.RetrieveUpdateAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = CustomerProfileSerializer

    def get_object(self):
        profile, _ = CustomerProfile.objects.get_or_create(user=self.request.user)
        return profile


class AddressViewSet(viewsets.ModelViewSet):
    permission_classes = [IsAuthenticated]
    serializer_class = AddressSerializer

    def get_queryset(self):
        return Address.objects.filter(user=self.request.user)


class WishlistListCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        items = (
            Wishlist.objects.filter(user=request.user)
            .select_related("product")
            .prefetch_related("product__images", "product__variants")
        )
        return Response(WishlistSerializer(items, many=True, context={"request": request}).data)

    def post(self, request):
        product_id = request.data.get("product")
        product = get_object_or_404(Product, pk=product_id)
        item, created = Wishlist.objects.get_or_create(user=request.user, product=product)
        return Response(
            WishlistSerializer(item, context={"request": request}).data,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class WishlistDeleteView(APIView):
    permission_classes = [IsAuthenticated]

    def delete(self, request, product_id):
        deleted, _ = Wishlist.objects.filter(user=request.user, product_id=product_id).delete()
        if not deleted:
            return Response({"detail": "Wishlist item not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response(status=status.HTTP_204_NO_CONTENT)


ALLOWED_AVATAR_TYPES = {"image/png", "image/jpeg", "image/jpg", "image/webp", "image/gif"}
MAX_AVATAR_BYTES = 3 * 1024 * 1024


class CustomerAvatarUploadView(APIView):
    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        file = request.FILES.get("avatar") or request.FILES.get("file")
        if not file:
            return Response({"detail": "No image file provided."}, status=status.HTTP_400_BAD_REQUEST)
        content_type = (file.content_type or "").lower()
        if content_type not in ALLOWED_AVATAR_TYPES:
            return Response(
                {"detail": "Unsupported image format. Use PNG, JPG, WEBP, or GIF."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if file.size > MAX_AVATAR_BYTES:
            return Response(
                {"detail": "Profile image must be 3MB or smaller."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        profile, _ = CustomerProfile.objects.get_or_create(user=request.user)
        file.seek(0)
        profile.avatar_data = file.read()
        profile.avatar_content_type = content_type
        profile.save(update_fields=["avatar_data", "avatar_content_type", "updated_at"])
        return Response(
            CustomerProfileSerializer(profile, context={"request": request}).data,
            status=status.HTTP_200_OK,
        )

    def delete(self, request):
        profile, _ = CustomerProfile.objects.get_or_create(user=request.user)
        profile.avatar_data = None
        profile.avatar_content_type = ""
        profile.save(update_fields=["avatar_data", "avatar_content_type", "updated_at"])
        return Response(status=status.HTTP_204_NO_CONTENT)


class CustomerAvatarPublicView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request, profile_id):
        profile = get_object_or_404(CustomerProfile, pk=profile_id)
        if not profile.avatar_data:
            return Response(status=status.HTTP_404_NOT_FOUND)
        resp = HttpResponse(
            bytes(profile.avatar_data),
            content_type=profile.avatar_content_type or "image/jpeg",
        )
        resp["Cache-Control"] = "public, max-age=3600"
        return resp
