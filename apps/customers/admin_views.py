from django.shortcuts import get_object_or_404
from rest_framework import generics, serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import User
from apps.accounts.permissions import require_admin_permission
from apps.accounts.services import log_audit_event
from apps.customers.serializers import AddressSerializer
from apps.orders.serializers import OrderSerializer


class AdminCustomerSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["id", "email", "phone", "full_name", "is_active", "created_at", "last_login"]


class AdminCustomerListView(generics.ListAPIView):
    serializer_class = AdminCustomerSerializer
    permission_classes = [require_admin_permission("customers.view")]
    search_fields = ["email", "phone", "full_name"]

    def get_queryset(self):
        return User.objects.filter(user_type=User.UserType.CUSTOMER).order_by("-created_at")


class AdminCustomerDetailView(APIView):
    permission_classes = [require_admin_permission("customers.view")]

    def get(self, request, pk):
        customer = get_object_or_404(User, pk=pk, user_type=User.UserType.CUSTOMER)
        addresses = customer.addresses.all()
        orders = customer.orders.select_related("shipment").prefetch_related("items").order_by("-created_at")
        return Response(
            {
                "customer": AdminCustomerSerializer(customer).data,
                "addresses": AddressSerializer(addresses, many=True).data,
                "orders": OrderSerializer(orders, many=True).data,
            }
        )


class AdminCustomerStatusView(APIView):
    permission_classes = [require_admin_permission("customers.manage")]

    def patch(self, request, pk):
        customer = get_object_or_404(User, pk=pk, user_type=User.UserType.CUSTOMER)
        customer.is_active = bool(request.data.get("is_active", customer.is_active))
        customer.save(update_fields=["is_active"])
        log_audit_event(
            actor=request.user,
            action="customer.status_updated",
            target_model="User",
            target_id=str(customer.id),
            changes={"is_active": customer.is_active},
            request=request,
        )
        return Response(AdminCustomerSerializer(customer).data)
