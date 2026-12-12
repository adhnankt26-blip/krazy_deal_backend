from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.cart.models import Cart, CartItem
from apps.cart.serializers import CartSerializer
from apps.cart.services import calculate_cart_totals
from apps.coupons.models import Coupon
from apps.coupons.services import validate_and_calculate_coupon_discount
from apps.products.models import ProductVariant


def _get_or_create_user_cart(user) -> Cart:
    cart, _ = Cart.objects.get_or_create(user=user, is_active=True)
    return cart


def _cart_response(cart: Cart) -> dict:
    data = CartSerializer(cart).data
    data["summary"] = calculate_cart_totals(cart)
    return data


class CartDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        cart = _get_or_create_user_cart(request.user)
        return Response(_cart_response(cart))


class CartAddItemView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        variant_id = request.data.get("variant_id")
        quantity = int(request.data.get("quantity", 1))
        if quantity < 1:
            return Response({"detail": "Quantity must be at least 1."}, status=status.HTTP_400_BAD_REQUEST)

        variant = get_object_or_404(ProductVariant, pk=variant_id, is_active=True)
        inv = getattr(variant, "inventory", None)
        available = inv.available_quantity if inv else 0
        cart = _get_or_create_user_cart(request.user)

        item, created = CartItem.objects.get_or_create(
            cart=cart, variant=variant, defaults={"quantity": quantity}
        )
        new_qty = quantity if created else item.quantity + quantity
        if new_qty > available:
            if created:
                item.delete()
            return Response(
                {"detail": f"Only {available} unit(s) available in stock."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not created:
            item.quantity = new_qty
            item.save(update_fields=["quantity", "updated_at"])

        return Response(_cart_response(cart), status=status.HTTP_201_CREATED)


class CartItemDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def patch(self, request, item_id):
        cart = _get_or_create_user_cart(request.user)
        item = get_object_or_404(CartItem, pk=item_id, cart=cart)
        quantity = int(request.data.get("quantity", 1))
        if quantity < 1:
            item.delete()
            return Response(_cart_response(cart))

        inv = getattr(item.variant, "inventory", None)
        available = inv.available_quantity if inv else 0
        if quantity > available:
            return Response(
                {"detail": f"Only {available} unit(s) available in stock."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        item.quantity = quantity
        item.save(update_fields=["quantity", "updated_at"])
        return Response(_cart_response(cart))

    def delete(self, request, item_id):
        cart = _get_or_create_user_cart(request.user)
        item = get_object_or_404(CartItem, pk=item_id, cart=cart)
        item.delete()
        return Response(_cart_response(cart))


class CartApplyCouponView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        code = str(request.data.get("code", "")).strip()
        if not code:
            return Response({"detail": "Coupon code is required."}, status=status.HTTP_400_BAD_REQUEST)
        coupon = Coupon.objects.filter(code__iexact=code).first()
        if not coupon:
            return Response({"detail": "Invalid coupon code."}, status=status.HTTP_404_NOT_FOUND)

        cart = _get_or_create_user_cart(request.user)
        items = list(cart.items.select_related("variant__product").all())
        if not items:
            return Response({"detail": "Your cart is empty."}, status=status.HTTP_400_BAD_REQUEST)

        subtotal = sum(i.variant.effective_price * i.quantity for i in items)
        try:
            validate_and_calculate_coupon_discount(coupon=coupon, cart_items=items, subtotal=subtotal)
        except ValidationError as exc:
            msg = exc.detail[0] if isinstance(exc.detail, list) and exc.detail else str(exc.detail)
            return Response({"detail": str(msg)}, status=status.HTTP_400_BAD_REQUEST)

        cart.coupon = coupon
        cart.save(update_fields=["coupon", "updated_at"])
        return Response(_cart_response(cart))


class CartRemoveCouponView(APIView):
    permission_classes = [IsAuthenticated]

    def delete(self, request):
        cart = _get_or_create_user_cart(request.user)
        cart.coupon = None
        cart.save(update_fields=["coupon", "updated_at"])
        return Response(_cart_response(cart))
