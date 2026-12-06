from django.urls import path

from apps.categories.views import PublicCategoryDetailView, PublicCategoryListView

urlpatterns = [
    path("", PublicCategoryListView.as_view(), name="category-list"),
    path("<slug:slug>/", PublicCategoryDetailView.as_view(), name="category-detail"),
]
