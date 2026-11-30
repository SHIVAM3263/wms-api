from django.contrib import admin

from .models import Location, Movement, OccupancySnapshot, Pallet, Shuttle


@admin.register(Location)
class LocationAdmin(admin.ModelAdmin):
    list_display = ("code", "kind")
    list_filter = ("kind",)


@admin.register(Pallet)
class PalletAdmin(admin.ModelAdmin):
    list_display = ("pallet_number", "barcode", "product_name", "quantity", "location", "status", "loaded_at")
    list_filter = ("status",)
    search_fields = ("pallet_number", "barcode", "product_name")
    # Stock changes must go through load/unload so the movement log stays consistent.
    readonly_fields = [f.name for f in Pallet._meta.fields]


@admin.register(Movement)
class MovementAdmin(admin.ModelAdmin):
    list_display = ("created_at", "kind", "pallet", "location", "performed_by_username")
    list_filter = ("kind",)
    readonly_fields = [f.name for f in Movement._meta.fields]


@admin.register(Shuttle)
class ShuttleAdmin(admin.ModelAdmin):
    list_display = ("identifier", "status", "battery_percent", "last_operation_at")


@admin.register(OccupancySnapshot)
class OccupancySnapshotAdmin(admin.ModelAdmin):
    list_display = ("date", "occupied", "free", "source")
