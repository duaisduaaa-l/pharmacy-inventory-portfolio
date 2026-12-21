from django.urls import path

from . import import_views, views

urlpatterns = [
    path("stock/", views.StockView.as_view()),
    path("import/preview/", import_views.ImportPreviewView.as_view()),
    path("import/commit/", import_views.ImportCommitView.as_view()),
    path("dealers/", views.DealerListCreateView.as_view()),
    path("dealers/dues/", views.DealerDuesView.as_view()),
    path("medicines/", views.MedicineListCreateView.as_view()),
    path("medicines/<int:pk>/", views.MedicineDetailView.as_view()),
    path("medicines/<int:pk>/batches/", views.MedicineBatchesView.as_view()),
    path("batches/<int:pk>/remove/", views.BatchRemoveView.as_view()),
    path("purchases/", views.PurchaseCreateView.as_view()),
    path("purchases/<int:pk>/receive/", views.PurchaseReceiveView.as_view()),
    path("purchases/<int:pk>/payments/", views.PurchasePaymentView.as_view()),
]
