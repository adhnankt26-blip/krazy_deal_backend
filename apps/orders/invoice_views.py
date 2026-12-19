from decimal import Decimal

from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils.html import escape
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import require_admin_permission
from apps.core.models import WebsiteSettings
from apps.orders.models import GSTInvoice, Order


def _get_or_create_invoice(order: Order) -> GSTInvoice:
    is_cod_confirmed = (
        "[Payment: Cash on Delivery]" in (order.customer_note or "")
        and order.status != Order.OrderStatus.PENDING
        and order.status != Order.OrderStatus.CANCELLED
    )
    if (
        order.payment_status not in (Order.PaymentStatus.PAID, Order.PaymentStatus.REFUNDED)
        and not is_cod_confirmed
    ):
        raise ValidationError("GST invoice is only available for verified paid or confirmed COD orders.")
    invoice, _ = GSTInvoice.objects.get_or_create(
        order=order,
        defaults={"invoice_number": f"INV-{order.order_number}"},
    )
    return invoice


def _build_invoice_payload(order: Order, invoice: GSTInvoice, request=None) -> dict:
    settings_obj = WebsiteSettings.objects.filter(is_active=True).first()
    logo_url = ""
    if settings_obj and settings_obj.logo:
        logo_url = (
            request.build_absolute_uri(settings_obj.logo.url)
            if request is not None
            else settings_obj.logo.url
        )

    is_cod = (
        order.payment_method == Order.PaymentMethod.COD
        or "[Payment: Cash on Delivery]" in (order.customer_note or "")
    )
    ship_snap = order.shipping_address_snapshot or {}
    customer_name = ship_snap.get("full_name") or getattr(order.user, "full_name", "")
    customer_phone = ship_snap.get("phone") or getattr(order.user, "phone", "") or ""
    customer_email = getattr(order.user, "email", "")

    items_payload = []
    for item in order.items.all():
        image_url = ""
        product_id = ""
        variant = getattr(item, "variant", None)
        product = getattr(variant, "product", None) if variant else None
        if product is not None:
            product_id = str(product.id)
            img = product.images.first()
            if img:
                if img.image_url:
                    image_url = img.image_url
                elif img.image:
                    image_url = (
                        request.build_absolute_uri(img.image.url)
                        if request is not None
                        else img.image.url
                    )
        taxable_val = item.line_total - item.tax_amount
        items_payload.append(
            {
                "product_id": product_id,
                "name": item.product_name_snapshot,
                "variant": item.variant_name_snapshot,
                "sku": item.sku_snapshot,
                "hsn": item.hsn_snapshot,
                "gst_rate": str(item.gst_rate_snapshot),
                "unit_price": str(item.unit_price),
                "quantity": item.quantity,
                "taxable_value": str(taxable_val),
                "tax_amount": str(item.tax_amount),
                "line_total": str(item.line_total),
                "image_url": image_url,
            }
        )

    payments = list(order.payments.all()) if hasattr(order, "payments") else []
    chosen_payment = next(
        (p for p in payments if p.status in ("success", "partially_refunded", "refunded")),
        payments[0] if payments else None,
    )
    payment_type = "CASH ON DELIVERY (COD)" if is_cod else "PREPAID"
    payment_gateway = None if is_cod else "Cashfree"
    if is_cod:
        payment_status_label = (
            "CASH COLLECTED" if order.payment_status == Order.PaymentStatus.PAID else "PAYMENT PENDING"
        )
    else:
        payment_status_label = order.payment_status.upper()

    amount_payable_on_delivery = (
        str(order.grand_total)
        if is_cod and order.payment_status != Order.PaymentStatus.PAID
        else "0.00"
    )
    taxable_total = max(
        Decimal("0.00"),
        order.subtotal - order.discount_total - order.tax_total,
    )

    return {
        "invoice_number": invoice.invoice_number,
        "issued_at": invoice.issued_at.isoformat(),
        "order_date": order.created_at.isoformat(),
        "order_number": order.order_number,
        "order_status": order.status,
        "coupon_code": order.coupon_code_snapshot,
        "payment_method": "cod" if is_cod else "cashfree",
        "payment_method_label": "CASH ON DELIVERY (COD)" if is_cod else "PREPAID (Cashfree)",
        "payment_status": order.payment_status,
        "payment_details": {
            "payment_type": payment_type,
            "payment_gateway": payment_gateway,
            "payment_status_label": payment_status_label,
            "transaction_id": (
                None
                if is_cod or not chosen_payment
                else (
                    chosen_payment.cashfree_payment_id
                    or chosen_payment.transaction_reference
                    or chosen_payment.cashfree_order_id
                )
            ),
            "payment_date": (
                chosen_payment.verified_at.isoformat()
                if (not is_cod and chosen_payment and chosen_payment.verified_at)
                else None
            ),
            "amount_payable_on_delivery": amount_payable_on_delivery,
        },
        "seller": {
            "name": settings_obj.site_name if settings_obj else "CrazyDeal",
            "logo_url": logo_url,
            "gstin": settings_obj.gstin if settings_obj else "",
            "address": settings_obj.company_address if settings_obj else "",
            "email": settings_obj.support_email if settings_obj else "support@krazydeal.in",
            "phone": settings_obj.support_phone if settings_obj else "",
        },
        "customer": {
            "name": customer_name,
            "email": customer_email,
            "phone": customer_phone,
        },
        "billing_address": order.billing_address_snapshot,
        "shipping_address": order.shipping_address_snapshot,
        "items": items_payload,
        "totals": {
            "subtotal": str(order.subtotal),
            "discount_total": str(order.discount_total),
            "taxable_total": str(taxable_total),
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
            Order.objects.select_related("user").prefetch_related("items__variant__product__images", "payments"),
            order_number=order_number,
            user=request.user,
        )
        invoice = _get_or_create_invoice(order)
        payload = _build_invoice_payload(order, invoice, request=request)
        if request.query_params.get("format") == "html":
            return HttpResponse(_render_invoice_html(payload), content_type="text/html")
        return Response(payload)


class AdminOrderInvoiceView(APIView):
    permission_classes = [require_admin_permission("orders.view")]

    def get(self, request, pk):
        order = get_object_or_404(
            Order.objects.select_related("user").prefetch_related("items__variant__product__images", "payments"),
            pk=pk,
        )
        invoice = _get_or_create_invoice(order)
        payload = _build_invoice_payload(order, invoice, request=request)
        if request.query_params.get("format") == "html":
            return HttpResponse(_render_invoice_html(payload), content_type="text/html")
        return Response(payload)
