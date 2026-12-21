"""A tiny URL list with a view that always fails. Used only by the logging test (core/test_ops.py)."""
from django.urls import path


def boom(request):
    raise RuntimeError("test explosion")


urlpatterns = [path("boom/", boom)]
