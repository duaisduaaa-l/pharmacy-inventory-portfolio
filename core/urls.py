from django.urls import path

from . import activity_api, history_views, views

urlpatterns = [
    path("public/", views.PublicInfoView.as_view()),
    path("store/", views.StoreView.as_view()),
    path("activity/", activity_api.ActivityListView.as_view()),
    path("activity/summary/", activity_api.ActivitySummaryView.as_view()),
    path("history/preview/", history_views.HistoryPreviewView.as_view()),
    path("history/delete/", history_views.HistoryDeleteView.as_view()),
]
