from django.urls import path

from apps.products.views import (
    DeliveryCheckerView,
    ProductImageFileView,
    ProductReviewDetailView,
    ProductReviewListCreateView,
    ProductSuggestionsView,
    ProductVideoFileView,
    PublicProductDetailView,
    PublicProductListView,
)

urlpatterns = [
    path("", PublicProductListView.as_view(), name="product-list"),
    path("suggestions/", ProductSuggestionsView.as_view(), name="product-suggestions"),
    path("images/<uuid:pk>/file/", ProductImageFileView.as_view(), name="product-image-file"),
    path("videos/<uuid:pk>/file/", ProductVideoFileView.as_view(), name="product-video-file"),
    path("<slug:slug>/", PublicProductDetailView.as_view(), name="product-detail"),
    path("<slug:slug>/check-delivery/", DeliveryCheckerView.as_view(), name="product-check-delivery"),
    path("<slug:slug>/reviews/", ProductReviewListCreateView.as_view(), name="product-reviews"),
    path("<slug:slug>/reviews/<uuid:pk>/", ProductReviewDetailView.as_view(), name="product-review-detail"),
]
