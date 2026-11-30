"""Stock operations. All state changes to pallets go through this module.

Concurrency: each operation runs in one transaction and locks the shuttle row
(SELECT ... FOR UPDATE on PostgreSQL), which serialises operations the same
way the single physical shuttle would. SQLite serialises writers itself. The
partial unique constraints on Pallet are the final backstop: if two requests
still race for the same location or pallet number, the loser gets an
IntegrityError which is reported as 409 Conflict.
"""

from dataclasses import dataclass

from django.db import IntegrityError, transaction
from django.utils import timezone

from .exceptions import Conflict, ServiceUnavailable
from .models import (
    Location,
    LocationKind,
    Movement,
    MovementKind,
    OccupancySnapshot,
    Pallet,
    PalletStatus,
    Shuttle,
    SnapshotSource,
)


@dataclass
class LoadRequest:
    pallet_number: str
    barcode: str
    product_name: str
    quantity: int
    location_code: str


def storage_capacity() -> int:
    return Location.objects.filter(kind=LocationKind.STORAGE).count()


def occupied_count() -> int:
    return Pallet.objects.filter(status=PalletStatus.IN_STOCK).count()


def record_snapshot(now=None) -> OccupancySnapshot:
    """Upsert today's end-of-day occupancy with the current state."""
    now = now or timezone.now()
    occupied = occupied_count()
    snapshot, _ = OccupancySnapshot.objects.update_or_create(
        date=now.date(),
        defaults={
            "occupied": occupied,
            "free": storage_capacity() - occupied,
            "source": SnapshotSource.RECORDED,
        },
    )
    return snapshot


def _lock_operational_shuttle() -> Shuttle:
    shuttle = Shuttle.objects.select_for_update().order_by("id").first()
    if shuttle is None:
        raise ServiceUnavailable("No shuttle is configured for this warehouse.")
    if not shuttle.can_operate:
        raise ServiceUnavailable(
            f"Shuttle {shuttle.identifier} is {shuttle.get_status_display().lower()}; operations are paused."
        )
    return shuttle


def _log(kind, pallet, location, shuttle, user, now) -> Movement:
    shuttle.last_operation_at = now
    shuttle.save(update_fields=["last_operation_at", "updated_at"])
    movement = Movement.objects.create(
        kind=kind,
        pallet=pallet,
        location=location,
        shuttle=shuttle,
        performed_by=user,
        performed_by_username=user.username if user else "system",
        occupied_after=occupied_count(),
    )
    record_snapshot(now)
    return movement


def load_pallet(user, req: LoadRequest) -> Pallet:
    """Palletise at A1 and transfer to a free storage location."""
    try:
        with transaction.atomic():
            shuttle = _lock_operational_shuttle()
            location = Location.objects.filter(code=req.location_code).first()
            if location is None:
                raise Conflict(f"Location {req.location_code} does not exist.", field="location")
            if not location.is_storage:
                raise Conflict(
                    f"{location.code} is the transfer point and cannot store pallets.", field="location"
                )
            stock = Pallet.objects.filter(status=PalletStatus.IN_STOCK)
            if stock.filter(location=location).exists():
                raise Conflict(f"Location {location.code} is already occupied.", field="location")
            if stock.filter(pallet_number=req.pallet_number).exists():
                raise Conflict(
                    f"Pallet {req.pallet_number} is already in the warehouse.", field="pallet_number"
                )
            if stock.filter(barcode=req.barcode).exists():
                raise Conflict(
                    f"Barcode {req.barcode} is already on a pallet in the warehouse.", field="barcode"
                )
            now = timezone.now()
            pallet = Pallet.objects.create(
                pallet_number=req.pallet_number,
                barcode=req.barcode,
                product_name=req.product_name,
                quantity=req.quantity,
                location=location,
                status=PalletStatus.IN_STOCK,
                loaded_at=now,
                loaded_by=user,
            )
            _log(MovementKind.LOAD, pallet, location, shuttle, user, now)
            return pallet
    except IntegrityError:
        # Lost a race that slipped past the checks above (e.g. SQLite, two writers).
        raise Conflict("Another operation changed this location or pallet at the same time. Refresh and retry.")


def unload_pallet(user, location_code: str, expected_pallet_id: int | None) -> Pallet:
    """Return the pallet stored at `location_code` to A1; it leaves warehouse stock.

    `expected_pallet_id` is the pallet the user was looking at. If the location
    now holds a different pallet (changed in another session), refuse rather
    than unloading something the user did not see.
    """
    with transaction.atomic():
        shuttle = _lock_operational_shuttle()
        location = Location.objects.filter(code=location_code).first()
        if location is None:
            raise Conflict(f"Location {location_code} does not exist.")
        if not location.is_storage:
            raise Conflict(f"{location.code} is the transfer point; there is nothing to unload.")
        pallet = (
            Pallet.objects.select_for_update()
            .filter(location=location, status=PalletStatus.IN_STOCK)
            .first()
        )
        if pallet is None:
            raise Conflict(f"Location {location.code} is already empty.")
        if expected_pallet_id is not None and pallet.id != expected_pallet_id:
            raise Conflict(
                f"Location {location.code} now holds a different pallet ({pallet.pallet_number}). "
                "Review it before unloading."
            )
        now = timezone.now()
        pallet.status = PalletStatus.UNLOADED
        pallet.unloaded_at = now
        pallet.unloaded_by = user
        pallet.save(update_fields=["status", "unloaded_at", "unloaded_by"])
        _log(MovementKind.UNLOAD, pallet, location, shuttle, user, now)
        return pallet
