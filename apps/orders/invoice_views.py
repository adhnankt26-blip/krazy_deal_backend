from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils.html import escape
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import require_admin_permission
from apps.core.models import WebsiteSettings
from apps.orders.models import GSTInvoice, Order


def _get_or_create_invoice(order: Order) -> GSTInvoice:
    invoice, _ = GSTInvoice.objects.get_or_create(
        order=order,
        defaults={"invoice_number": f"INV-{order.order_number}"},
    )
    return invoice


def _build_invoice_payload(order: Order, invoice: GSTInvoice) -> dict:
    settings_obj = WebsiteSettings.objects.filter(is_active=True).first()
    return {
        "invoice_number": invoice.invoice_number,
        "issued_at": invoice.issued_at.isoformat(),
        "order_number": order.order_number,
        "seller": {
            "name": settings_obj.site_name if settings_obj else "KrazyDeal",
            "gstin": settings_obj.gstin if settings_obj else "",
            "address": settings_obj.company_address if settings_obj else "",
        },
        "billing_address": order.billing_address_snapshot,
        "shipping_address": order.shipping_address_snapshot,
        "items": [
            {
                "name": item.product_name_snapshot,
                "variant": item.variant_name_snapshot,
                "sku": item.sku_snapshot,
                "hsn": item.hsn_snapshot,
                "gst_rate": str(item.gst_rate_snapshot),
                "unit_price": str(item.unit_price),
                "quantity": item.quantity,
                "tax_amount": str(item.tax_amount),
                "line_total": str(item.line_total),
            }
            for item in order.items.all()
        ],
        "totals": {
            "subtotal": str(order.subtotal),
            "discount_total": str(order.discount_total),
            "cgst_total": str(order.cgst_total),
            "sgst_total": str(order.sgst_total),
            "igst_total": str(order.igst_total),
            "tax_total": str(order.tax_total),
            "shipping_fee": str(order.shipping_fee),
            "grand_total": str(order.grand_total),
        },
    }


def _render_invoice_html(payload: dict) -> str:
    rows = "".join(
        f"<tr><td>{escape(i['name'])} ({escape(i['sku'])})</td>"
        f"<td>{escape(i['hsn'])}</td><td>{i['quantity']}</td>"
        f"<td>₹{i['unit_price']}</td><td>{i['gst_rate']}%</td>"
        f"<td>₹{i['tax_amount']}</td><td>₹{i['line_total']}</td></tr>"
        for i in payload["items"]
    )
    return (
        f"<!doctype html><html><head><meta charset='utf-8'>"
        f"<title>Tax Invoice {escape(payload['invoice_number'])}</title>"
        f"<style>body{{font-family:Arial,sans-serif;padding:24px}}table{{width:100%;border-collapse:collapse;margin-top:16px}}th,td{{border:1px solid #ddd;padding:8px;text-align:left}}</style>"
        f"</head><body>"
        f"<h1>Tax Invoice: {escape(payload['invoice_number'])}</h1>"
        f"<p><strong>Seller:</strong> {escape(payload['seller']['name'])} (GSTIN: {escape(payload['seller']['gstin'])})</p>"
        f"<p><strong>Order:</strong> {escape(payload['order_number'])}</p>"
        f"<table><thead><tr><th>Item</th><th>HSN</th><th>Qty</th><th>Unit Price (Incl. GST)</th><th>GST %</th><th>Included Tax</th><th>Total</th></tr></thead>"
        f"<tbody>{rows}</tbody></table>"
        f"<h3>Grand Total (Inclusive of all taxes): ₹{payload['totals']['grand_total']}</h3>"
        f"</body></html>"
    )


class CustomerOrderInvoiceView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, order_number):
        order = get_object_or_404(
            Order.objects.prefetch_related("items"),
            order_number=order_number,
            user=request.user,
        )
        invoice = _get_or_create_invoice(order)
        payload = _build_invoice_payload(order, invoice)
        if request.query_params.get("format") == "html":
            return HttpResponse(_render_invoice_html(payload), content_type="text/html")
        return Response(payload)


class AdminOrderInvoiceView(APIView):
    permission_classes = [require_admin_permission("orders.view")]

    def get(self, request, pk):
        order = get_object_or_404(Order.objects.prefetch_related("items"), pk=pk)
        invoice = _get_or_create_invoice(order)
        payload = _build_invoice_payload(order, invoice)
        if request.query_params.get("format") == "html":
            return HttpResponse(_render_invoice_html(payload), content_type="text/html")
        return Response(payload)
