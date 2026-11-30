from django.contrib import admin
from django.http import JsonResponse
from django.urls import include, path

from warehouse.views import health


def index(request):
    return JsonResponse({"service": "warehouse-management-api", "health": "/health/", "api": "/api/"})


urlpatterns = [
    path("", index),
    path("health/", health, name="health"),
    path("admin/", admin.site.urls),
    path("api/", include("accounts.urls")),
    path("api/", include("warehouse.urls")),
]
