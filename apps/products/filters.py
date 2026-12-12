import django_filters
from django.db.models import Q

from apps.products.models import Product


class ProductFilter(django_filters.FilterSet):
    category = django_filters.CharFilter(method="filter_category")
    brand = django_filters.CharFilter(field_name="brand", lookup_expr="icontains")
    min_price = django_filters.NumberFilter(method="filter_min_price")
    max_price = django_filters.NumberFilter(method="filter_max_price")
    in_stock = django_filters.BooleanFilter(method="filter_in_stock")

    class Meta:
        model = Product
        fields = [
            "is_featured",
            "is_trending",
            "is_bestseller",
            "is_landing_page",
            "is_home_page",
        ]

    def filter_category(self, queryset, name, value):
        return queryset.filter(
            Q(category__slug=value) | Q(category__parent__slug=value)
        )

    def filter_min_price(self, queryset, name, value):
        return queryset.filter(variants__is_active=True, variants__selling_price__gte=value).distinct()

    def filter_max_price(self, queryset, name, value):
        return queryset.filter(variants__is_active=True, variants__selling_price__lte=value).distinct()

    def filter_in_stock(self, queryset, name, value):
        if value:
            return queryset.filter(
                variants__is_active=True,
                variants__inventory__quantity_on_hand__gt=0,
            ).distinct()
        return queryset
