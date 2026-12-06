from django.urls import path

from apps.reports.views import AdminAnalyticsOverviewView, AdminSalesReportView

urlpatterns = [
    path("analytics/overview/", AdminAnalyticsOverviewView.as_view(), name="admin-analytics-overview"),
    path("reports/sales/", AdminSalesReportView.as_view(), name="admin-sales-report"),
]
