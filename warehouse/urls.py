from django.urls import path

from . import views

urlpatterns = [
    path("warehouse/", views.WarehouseView.as_view(), name="warehouse"),
    path("pallets/", views.PalletListView.as_view(), name="pallet-list"),
    path("pallets/<int:pk>/", views.PalletDetailView.as_view(), name="pallet-detail"),
    path("operations/load/", views.LoadView.as_view(), name="load"),
    path("operations/unload/", views.UnloadView.as_view(), name="unload"),
    path("shuttle/", views.ShuttleView.as_view(), name="shuttle"),
    path("movements/", views.MovementListView.as_view(), name="movements"),
    path("dashboard/", views.DashboardView.as_view(), name="dashboard"),
]
