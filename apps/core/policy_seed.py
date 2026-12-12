"""Default policy & informational pages seeded into PostgreSQL/SQLite."""

from django.utils import timezone

DEFAULT_POLICY_PAGES = [
    # 1-4: Company Information
    {
        "title": "About Us",
        "slug": "about-us",
        "category": "company",
        "footer_group": "about",
        "display_order": 1,
        "short_description": "Learn about KrazyDeal, our mission, and our commitment to smart online shopping.",
        "content": (
            "<h2>Welcome to KrazyDeal</h2>"
            "<p>KrazyDeal is India's customer-first online marketplace for curated electronics, fashion, "
            "and everyday essentials at unbeatable value.</p>"
            "<h3>Why Shop With Us</h3>"
            "<ul>"
            "<li><strong>Verified Quality:</strong> Every product is sourced from trusted brands and verified sellers.</li>"
            "<li><strong>Transparent Pricing:</strong> Clear pricing with GST-compliant tax invoices on every order.</li>"
            "<li><strong>Secure Payments:</strong> 100% encrypted checkout via UPI, Cards, NetBanking, and Cashfree.</li>"
            "<li><strong>Fast Delivery:</strong> Reliable doorstep shipping with real-time order tracking.</li>"
            "</ul>"
        ),
    },
    {
        "title": "Contact Us",
        "slug": "contact-us",
        "category": "company",
        "footer_group": "about",
        "display_order": 2,
        "short_description": "Get in touch with KrazyDeal customer support for order help and inquiries.",
        "content": (
            "<h2>Contact KrazyDeal Support</h2>"
            "<p>Our customer care team is ready to assist you with orders, deliveries, returns, and product inquiries.</p>"
            "<h3>Support Channels</h3>"
            "<ul>"
            "<li><strong>Email Support:</strong> support@krazydeal.in</li>"
            "<li><strong>Order Self-Service:</strong> Sign in to My Account to track orders, download GST invoices, or request returns.</li>"
            "<li><strong>Support Hours:</strong> Monday to Saturday, 9:00 AM – 7:00 PM IST</li>"
            "</ul>"
        ),
    },
    {
        "title": "Our Story",
        "slug": "our-story",
        "category": "company",
        "footer_group": "about",
        "display_order": 3,
        "short_description": "Discover how KrazyDeal started and how we deliver everyday value across India.",
        "content": (
            "<h2>Our Story</h2>"
            "<p>KrazyDeal was founded with a simple goal: make high-quality products accessible at honest prices "
            "with fast, transparent delivery.</p>"
            "<p>From a curated catalog of trending gadgets and lifestyle essentials, we have grown into a trusted "
            "destination for shoppers across India who value reliability, clear policies, and responsive support.</p>"
        ),
    },
    {
        "title": "Shopping Information",
        "slug": "shopping-information",
        "category": "company",
        "footer_group": "customer_service",
        "display_order": 4,
        "short_description": "Everything you need to know about browsing, ordering, and checkout on KrazyDeal.",
        "content": (
            "<h2>Shopping on KrazyDeal</h2>"
            "<p>Shopping with KrazyDeal is designed to be fast, transparent, and secure.</p>"
            "<ul>"
            "<li><strong>Product Variants:</strong> Select your preferred size, color, or configuration on the product page.</li>"
            "<li><strong>Cart &amp; Wishlist:</strong> Save favorites to your Wishlist or add items directly to your Cart.</li>"
            "<li><strong>Order Confirmation:</strong> Receive instant order confirmation and live tracking updates.</li>"
            "</ul>"
        ),
    },
    # 5-12: Shopping Policies
    {
        "title": "Shipping & Delivery Policy",
        "slug": "shipping-policy",
        "category": "shopping",
        "footer_group": "customer_service",
        "display_order": 5,
        "short_description": "Delivery timelines, shipping charges, and dispatch details across India.",
        "content": (
            "<h2>Shipping &amp; Delivery Policy</h2>"
            "<p>We partner with leading logistics providers to ensure safe and timely delivery across India.</p>"
            "<h3>Dispatch &amp; Delivery Timelines</h3>"
            "<ul>"
            "<li>Orders are typically packed and dispatched within 24–48 business hours.</li>"
            "<li>Standard delivery takes 3–7 business days depending on your PIN code.</li>"
            "<li>Orders qualifying above the free-shipping threshold enjoy free standard delivery.</li>"
            "</ul>"
        ),
    },
    {
        "title": "Return Policy",
        "slug": "return-policy",
        "category": "shopping",
        "footer_group": "customer_service",
        "display_order": 6,
        "short_description": "Eligibility, conditions, and steps for returning items purchased on KrazyDeal.",
        "content": (
            "<h2>Return Policy</h2>"
            "<p>We offer a 7-day easy return window on eligible items from the date of delivery.</p>"
            "<h3>Return Eligibility</h3>"
            "<ul>"
            "<li>Items must be unused, unwashed, and in original packaging with tags and accessories intact.</li>"
            "<li>Damaged, defective, or incorrect items are eligible for immediate pickup and replacement/refund.</li>"
            "<li>You can initiate a return directly from <strong>My Orders</strong> in your account.</li>"
            "</ul>"
        ),
    },
    {
        "title": "Refund Policy",
        "slug": "refund-policy",
        "category": "shopping",
        "footer_group": "customer_service",
        "display_order": 7,
        "short_description": "How and when refunds are processed back to your original payment method.",
        "content": (
            "<h2>Refund Policy</h2>"
            "<p>Once your returned item passes quality inspection, your refund is initiated promptly.</p>"
            "<h3>Refund Timelines</h3>"
            "<ul>"
            "<li><strong>UPI / Wallets:</strong> 2–4 business days after approval.</li>"
            "<li><strong>Credit / Debit Cards &amp; NetBanking:</strong> 5–7 business days depending on your bank.</li>"
            "<li><strong>Cancelled Prepaid Orders:</strong> Automatically refunded to your original payment source.</li>"
            "</ul>"
        ),
    },
    {
        "title": "Cancellation Policy",
        "slug": "cancellation-policy",
        "category": "shopping",
        "footer_group": "customer_service",
        "display_order": 8,
        "short_description": "Rules and timelines for cancelling an order before shipment.",
        "content": (
            "<h2>Cancellation Policy</h2>"
            "<p>You can cancel your order anytime before it is packed or dispatched.</p>"
            "<ul>"
            "<li>Open <strong>My Orders</strong> in your account and click <strong>Cancel</strong> on eligible orders.</li>"
            "<li>Once an order is marked as Packed or Shipped, cancellation is unavailable; you may request a return after delivery.</li>"
            "</ul>"
        ),
    },
    {
        "title": "Exchange Policy",
        "slug": "exchange-policy",
        "category": "shopping",
        "footer_group": "none",
        "display_order": 9,
        "short_description": "How to exchange an item for a different size, color, or replacement.",
        "content": (
            "<h2>Exchange Policy</h2>"
            "<p>Need a different size or a replacement for a damaged item? You can request an exchange within 7 days of delivery, subject to stock availability.</p>"
        ),
    },
    {
        "title": "Order Tracking Information",
        "slug": "order-tracking-information",
        "category": "shopping",
        "footer_group": "none",
        "display_order": 10,
        "short_description": "How to track your shipment status, courier partner, and AWB number.",
        "content": (
            "<h2>Order Tracking Information</h2>"
            "<p>Track every step of your order from placement to doorstep delivery in <strong>Track My Orders</strong>.</p>"
            "<p>Once dispatched, your courier partner name, Air Waybill (AWB) number, and live tracking URL appear automatically in your account.</p>"
        ),
    },
    {
        "title": "Payment Policy",
        "slug": "payment-policy",
        "category": "shopping",
        "footer_group": "none",
        "display_order": 11,
        "short_description": "Accepted payment methods and Cashfree checkout security standards.",
        "content": (
            "<h2>Payment Policy</h2>"
            "<p>All online payments on KrazyDeal are processed securely through PCI-DSS compliant Cashfree gateways.</p>"
            "<p>We accept UPI, Credit Cards, Debit Cards, NetBanking, and supported digital wallets.</p>"
        ),
    },
    {
        "title": "Cash on Delivery Policy",
        "slug": "cash-on-delivery-policy",
        "category": "shopping",
        "footer_group": "none",
        "display_order": 12,
        "short_description": "Eligibility and terms for Cash on Delivery (COD) orders.",
        "content": (
            "<h2>Cash on Delivery (COD) Policy</h2>"
            "<p>Cash on Delivery availability depends on your delivery PIN code and order value. Please keep exact change or UPI ready at the time of delivery.</p>"
        ),
    },
    # 13-18: Legal Policies
    {
        "title": "Privacy Policy",
        "slug": "privacy-policy",
        "category": "legal",
        "footer_group": "legal",
        "display_order": 13,
        "short_description": "How KrazyDeal collects, uses, and protects your personal information.",
        "content": (
            "<h2>Privacy Policy</h2>"
            "<p>KrazyDeal respects your privacy and is committed to protecting your personal data.</p>"
            "<h3>Information We Collect</h3>"
            "<ul>"
            "<li>Account details such as your name, email address, and phone number.</li>"
            "<li>Delivery addresses and order history required to fulfill purchases and generate GST invoices.</li>"
            "</ul>"
            "<h3>How We Protect Your Data</h3>"
            "<p>We never sell your personal information to third parties. Payment transactions are encrypted and handled by authorized payment gateways.</p>"
        ),
    },
    {
        "title": "Terms & Conditions",
        "slug": "terms-and-conditions",
        "category": "legal",
        "footer_group": "legal",
        "display_order": 14,
        "short_description": "Terms and conditions governing purchases and use of KrazyDeal.",
        "content": (
            "<h2>Terms &amp; Conditions</h2>"
            "<p>By accessing or purchasing from KrazyDeal, you agree to be bound by these Terms &amp; Conditions.</p>"
            "<ul>"
            "<li>All prices are listed in Indian Rupees (INR) and include applicable GST unless stated otherwise.</li>"
            "<li>Orders are confirmed upon successful payment verification and stock availability.</li>"
            "<li>KrazyDeal reserves the right to cancel orders in case of pricing errors or suspected fraud.</li>"
            "</ul>"
        ),
    },
    {
        "title": "Disclaimer",
        "slug": "disclaimer",
        "category": "legal",
        "footer_group": "legal",
        "display_order": 15,
        "short_description": "General product, pricing, and website information disclaimer.",
        "content": (
            "<h2>Disclaimer</h2>"
            "<p>Product images are for illustrative purposes and slight variations in color or packaging may occur. "
            "While we strive for accuracy, KrazyDeal does not warrant that product descriptions or other content are error-free.</p>"
        ),
    },
    {
        "title": "Cookie Policy",
        "slug": "cookie-policy",
        "category": "legal",
        "footer_group": "legal",
        "display_order": 16,
        "short_description": "How KrazyDeal uses cookies and local storage to improve your experience.",
        "content": (
            "<h2>Cookie Policy</h2>"
            "<p>KrazyDeal uses essential cookies and browser storage to keep you signed in, preserve your shopping cart, "
            "remember recently viewed products, and improve storefront performance.</p>"
        ),
    },
    {
        "title": "Intellectual Property Policy",
        "slug": "intellectual-property-policy",
        "category": "legal",
        "footer_group": "none",
        "display_order": 17,
        "short_description": "Trademarks, copyrights, and brand asset usage guidelines.",
        "content": (
            "<h2>Intellectual Property Policy</h2>"
            "<p>All logos, brand names, product photography, text, and software on KrazyDeal are the intellectual property "
            "of KrazyDeal or their respective brand owners and may not be reproduced without prior written permission.</p>"
        ),
    },
    {
        "title": "Grievance Redressal",
        "slug": "grievance-redressal",
        "category": "legal",
        "footer_group": "legal",
        "display_order": 18,
        "short_description": "Grievance officer contact details and escalation process under Indian e-commerce rules.",
        "content": (
            "<h2>Grievance Redressal Policy</h2>"
            "<p>In accordance with the Information Technology Act and Consumer Protection (E-Commerce) Rules, "
            "customers may escalate unresolved complaints to our Grievance Officer.</p>"
            "<ul>"
            "<li><strong>Email:</strong> grievance@krazydeal.in</li>"
            "<li><strong>Acknowledgement Time:</strong> Within 48 hours of receipt.</li>"
            "<li><strong>Resolution Target:</strong> Within 15–30 days from the date of complaint.</li>"
            "</ul>"
        ),
    },
    # 19-21: Customer Support
    {
        "title": "FAQs",
        "slug": "faqs",
        "category": "support",
        "footer_group": "customer_service",
        "display_order": 19,
        "short_description": "Frequently Asked Questions about orders, payments, shipping, and returns.",
        "content": (
            "<h2>Frequently Asked Questions (FAQ)</h2>"
            "<h3>How do I track my order?</h3>"
            "<p>Sign in to your account and open <strong>Track My Orders</strong> to view your 7-step shipment progress, courier name, and AWB tracking ID.</p>"
            "<h3>How do I download my GST invoice?</h3>"
            "<p>Go to <strong>My Orders</strong> and click <strong>GST Invoice</strong> next to any confirmed order.</p>"
            "<h3>What payment methods are supported?</h3>"
            "<p>We support UPI, Credit/Debit Cards, NetBanking, and wallets via Cashfree.</p>"
        ),
    },
    {
        "title": "Customer Support Information",
        "slug": "customer-support-information",
        "category": "support",
        "footer_group": "none",
        "display_order": 20,
        "short_description": "How our customer support team assists you before and after purchase.",
        "content": (
            "<h2>Customer Support Information</h2>"
            "<p>Our dedicated support team helps with order modifications, delivery tracking, warranty claims, and return pickups.</p>"
        ),
    },
    {
        "title": "Warranty Policy",
        "slug": "warranty-policy",
        "category": "support",
        "footer_group": "none",
        "display_order": 21,
        "short_description": "Manufacturer and seller warranty terms for eligible electronics and appliances.",
        "content": (
            "<h2>Warranty Policy</h2>"
            "<p>Eligible electronics and branded products carry manufacturer warranty as specified on the product detail page. "
            "Keep your KrazyDeal GST invoice for seamless warranty claims.</p>"
        ),
    },
]


def ensure_default_policy_pages(PolicyPageModel=None):
    """Create any missing default policy pages as published without duplicating existing slugs."""
    if PolicyPageModel is None:
        from apps.core.models import PolicyPage

        PolicyPageModel = PolicyPage

    now = timezone.now()
    existing_slugs = set(PolicyPageModel.objects.values_list("slug", flat=True))
    to_create = []
    for item in DEFAULT_POLICY_PAGES:
        if item["slug"] not in existing_slugs:
            to_create.append(
                PolicyPageModel(
                    title=item["title"],
                    slug=item["slug"],
                    category=item["category"],
                    footer_group=item["footer_group"],
                    display_order=item["display_order"],
                    short_description=item["short_description"],
                    content=item["content"],
                    status="published",
                    published_at=now,
                )
            )
    if to_create:
        PolicyPageModel.objects.bulk_create(to_create)
    return len(to_create)
