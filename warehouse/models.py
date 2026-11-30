from django.conf import settings
from django.db import models
from django.db.models import Q

COLUMNS = "ABCDE"
ROWS = range(1, 6)
TRANSFER_POINT_CODE = "A1"


class LocationKind(models.TextChoices):
    TRANSFER = "transfer", "Transfer point"
    STORAGE = "storage", "Storage"


class Location(models.Model):
    """One cell of the fixed 5x5 floor. Rows are created by a data migration."""

    code = models.CharField(max_length=2, unique=True)
    column = models.CharField(max_length=1)
    row = models.PositiveSmallIntegerField()
    kind = models.CharField(max_length=16, choices=LocationKind.choices)

    class Meta:
        ordering = ["row", "column"]
        constraints = [
            models.UniqueConstraint(fields=["column", "row"], name="location_unique_cell"),
        ]

    @property
    def is_storage(self) -> bool:
        return self.kind == LocationKind.STORAGE

    def __str__(self) -> str:
        return self.code


class PalletStatus(models.TextChoices):
    IN_STOCK = "in_stock", "In stock"
    UNLOADED = "unloaded", "Unloaded"


class Pallet(models.Model):
    """A pallet record. It occupies `location` while status is IN_STOCK.

    Unloaded pallets are kept (status UNLOADED, location = where it was stored)
    as an audit trail, so the same pallet number / barcode may be loaded again
    later. Uniqueness is therefore enforced only among in-stock pallets, by
    partial unique constraints that also protect against concurrent requests.
    """

    pallet_number = models.CharField(max_length=32)
    barcode = models.CharField(max_length=64)
    product_name = models.CharField(max_length=120)
    quantity = models.PositiveIntegerField()
    location = models.ForeignKey(Location, on_delete=models.PROTECT, related_name="pallets")
    status = models.CharField(max_length=16, choices=PalletStatus.choices, default=PalletStatus.IN_STOCK)

    loaded_at = models.DateTimeField()
    loaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    unloaded_at = models.DateTimeField(null=True, blank=True)
    unloaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta:
        ordering = ["-loaded_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["location"], condition=Q(status="in_stock"), name="one_pallet_per_location"
            ),
            models.UniqueConstraint(
                fields=["pallet_number"], condition=Q(status="in_stock"), name="unique_in_stock_pallet_number"
            ),
            models.UniqueConstraint(
                fields=["barcode"], condition=Q(status="in_stock"), name="unique_in_stock_barcode"
            ),
            models.CheckConstraint(condition=Q(quantity__gt=0), name="pallet_quantity_positive"),
        ]
        indexes = [models.Index(fields=["status", "loaded_at"])]

    def __str__(self) -> str:
        return f"{self.pallet_number} @ {self.location_id} ({self.status})"


class MovementKind(models.TextChoices):
    LOAD = "load", "Load"
    UNLOAD = "unload", "Unload"


class Movement(models.Model):
    """Append-only log of shuttle operations (A1 -> location, or location -> A1)."""

    kind = models.CharField(max_length=8, choices=MovementKind.choices)
    pallet = models.ForeignKey(Pallet, on_delete=models.PROTECT, related_name="movements")
    location = models.ForeignKey(Location, on_delete=models.PROTECT, related_name="movements")
    shuttle = models.ForeignKey("Shuttle", null=True, on_delete=models.SET_NULL, related_name="movements")
    performed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    # Username snapshot: the log stays readable even if the account is renamed.
    performed_by_username = models.CharField(max_length=150, blank=True)
    occupied_after = models.PositiveSmallIntegerField()
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]


class ShuttleStatus(models.TextChoices):
    IDLE = "idle", "Idle"
    BUSY = "busy", "Busy"
    CHARGING = "charging", "Charging"
    MAINTENANCE = "maintenance", "Maintenance"
    OFFLINE = "offline", "Offline"
    ERROR = "error", "Error"


class Shuttle(models.Model):
    identifier = models.CharField(max_length=32, unique=True)
    status = models.CharField(max_length=16, choices=ShuttleStatus.choices, default=ShuttleStatus.IDLE)
    battery_percent = models.PositiveSmallIntegerField(default=100)
    last_operation_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.CheckConstraint(condition=Q(battery_percent__lte=100), name="shuttle_battery_max_100"),
        ]

    @property
    def can_operate(self) -> bool:
        return self.status == ShuttleStatus.IDLE

    def __str__(self) -> str:
        return self.identifier


class SnapshotSource(models.TextChoices):
    SAMPLE = "sample", "Sample (seeded)"
    RECORDED = "recorded", "Recorded by operations"


class OccupancySnapshot(models.Model):
    """End-of-day storage occupancy (UTC calendar day).

    A RECORDED row is upserted after every load/unload, so it always holds the
    occupancy after the last operation of that day. SAMPLE rows are created by
    `seed_demo` for past days that have no recorded data. See DESIGN.md.
    """

    date = models.DateField(unique=True)
    occupied = models.PositiveSmallIntegerField()
    free = models.PositiveSmallIntegerField()
    source = models.CharField(max_length=16, choices=SnapshotSource.choices)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["date"]
