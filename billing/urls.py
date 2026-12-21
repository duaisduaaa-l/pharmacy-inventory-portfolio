from django.urls import path

from . import report_views, views

urlpatterns = [
    path("bills/", views.BillListCreateView.as_view()),
    path("bills/summary/", views.BillSummaryView.as_view()),
    path("bills/<int:pk>/", views.BillDetailView.as_view()),
    path("bills/<int:pk>/cancel-request/", views.BillCancelRequestView.as_view()),
    path("bills/<int:pk>/cancel/", views.BillCancelView.as_view()),
    path("bills/<int:pk>/keep/", views.BillKeepView.as_view()),
    path("reports/overview/", report_views.OverviewView.as_view()),
    path("reports/sales/", report_views.SalesReportView.as_view()),
]
