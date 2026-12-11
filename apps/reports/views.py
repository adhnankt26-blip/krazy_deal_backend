import csv
from decimal import Decimal

from django.db.models import Count, F, Sum
from django.db.models.functions import TruncDate, TruncMonth
from django.http import HttpResponse
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import User
from apps.accounts.permissions import require_admin_permission
from apps.coupons.services import quantize_money
from apps.inventory.models import Inventory
from apps.orders.models import Order, OrderItem
from apps.products.models import Product


class AdminAnalyticsOverviewView(APIView):
    permission_classes = [require_admin_permission("reports.view")]

    def get(self, request):
        today = timezone.localdate()
        paid_orders = Order.objects.filter(payment_status=Order.PaymentStatus.PAID)

        total_sales = quantize_money(paid_orders.aggregate(total=Sum("grand_total"))["total"] or Decimal("0.00"))
        today_sales = quantize_money(
            paid_orders.filter(created_at__date=today).aggregate(total=Sum("grand_total"))["total"]
            or Decimal("0.00")
        )

        status_counts = {
            row["status"]: row["count"]
            for row in Order.objects.values("status").annotate(count=Count("id"))
        }

        daily_revenue = [
            {"date": str(row["day"]), "revenue": str(row["revenue"] or Decimal("0.00")), "orders": row["orders"]}
            for row in paid_orders.annotate(day=TruncDate("created_at"))
            .values("day")
            .annotate(revenue=Sum("grand_total"), orders=Count("id"))
            .order_by("-day")[:14]
        ]

        low_stock_count = Inventory.objects.filter(
            quantity_on_hand__lte=F("reserved_quantity") + F("low_stock_threshold")
        ).count()

        monthly_sales = [
            {
                "month": row["month"].strftime("%Y-%m") if row["month"] else "",
                "revenue": str(quantize_money(row["revenue"] or Decimal("0.00"))),
                "orders": row["orders"],
            }
            for row in paid_orders.annotate(month=TruncMonth("created_at"))
            .values("month")
            .annotate(revenue=Sum("grand_total"), orders=Count("id"))
            .order_by("-month")[:6]
        ]

        top_selling_products = [
            {
                "product_name": row["product_name_snapshot"],
                "sku": row["sku_snapshot"],
                "units_sold": row["units_sold"],
                "revenue": str(quantize_money(row["revenue"] or Decimal("0.00"))),
            }
            for row in OrderItem.objects.filter(order__payment_status=Order.PaymentStatus.PAID)
            .values("product_name_snapshot", "sku_snapshot")
            .annotate(units_sold=Sum("quantity"), revenue=Sum("line_total"))
            .order_by("-units_sold")[:5]
        ]

        recent_orders = [
            {
                "id": str(o.id),
                "order_number": o.order_number,
                "customer_name": o.user.full_name,
                "status": o.status,
                "payment_status": o.payment_status,
                "grand_total": str(quantize_money(o.grand_total)),
                "created_at": o.created_at.isoformat(),
            }
            for o in Order.objects.select_related("user").order_by("-created_at")[:5]
        ]

        return Response(
            {
                "total_sales": str(total_sales),
                "today_sales": str(today_sales),
                "total_orders": Order.objects.count(),
                "orders_by_status": status_counts,
                "total_customers": User.objects.filter(user_type=User.UserType.CUSTOMER).count(),
                "total_products": Product.objects.filter(status=Product.Status.ACTIVE).count(),
                "low_stock_items": low_stock_count,
                "daily_revenue": list(reversed(daily_revenue)),
                "monthly_sales": list(reversed(monthly_sales)),
                "top_selling_products": top_selling_products,
                "recent_orders": recent_orders,
            }
        )


class AdminSalesReportView(APIView):
    permission_classes = [require_admin_permission("reports.view")]

    def get(self, request):
        qs = Order.objects.filter(payment_status=Order.PaymentStatus.PAID).order_by("-created_at")
        start_date = request.query_params.get("start_date")
        end_date = request.query_params.get("end_date")
        if start_date:
            qs = qs.filter(created_at__date__gte=start_date)
        if end_date:
            qs = qs.filter(created_at__date__lte=end_date)

        if request.query_params.get("export") == "csv":
            response = HttpResponse(content_type="text/csv")
            response["Content-Disposition"] = 'attachment; filename="krazydeal_sales_report.csv"'
            writer = csv.writer(response)
            writer.writerow(
                ["Order Number", "Date", "Status", "Subtotal", "Discount", "CGST", "SGST", "IGST", "Shipping", "Grand Total"]
            )
            for o in qs:
                writer.writerow([
                    o.order_number,
                    o.created_at.strftime("%Y-%m-%d %H:%M"),
                    o.status,
                    o.subtotal,
                    o.discount_total,
                    o.cgst_total,
                    o.sgst_total,
                    o.igst_total,
                    o.shipping_fee,
                    o.grand_total,
                ])
            return response

        summary = qs.aggregate(
            total_revenue=Sum("grand_total"),
            total_tax=Sum("tax_total"),
            total_discount=Sum("discount_total"),
            order_count=Count("id"),
        )
        return Response(
            {
                "order_count": summary["order_count"] or 0,
                "total_revenue": str(summary["total_revenue"] or Decimal("0.00")),
                "total_tax": str(summary["total_tax"] or Decimal("0.00")),
                "total_discount": str(summary["total_discount"] or Decimal("0.00")),
            }
        )
