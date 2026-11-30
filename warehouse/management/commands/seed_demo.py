"""Idempotent demo setup.

* Demo accounts: created or updated from EVAL_{ADMIN,AUDITOR,TECHNICIAN}_{USERNAME,PASSWORD}.
  Re-running updates the password/role and reactivates the account; it never
  creates duplicates and never touches other users.
* Warehouse stock + history: seeded only when the database has no pallet
  records at all (a fresh warehouse). Existing stock is never modified.

Run: python manage.py seed_demo
"""

import os
from datetime import datetime, time, timedelta, timezone as dt_timezone

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from accounts.models import Role, User
from warehouse.demo_data import DEMO_PALLETS
from warehouse.models import (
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

DEMO_ACCOUNTS = [
    (Role.ADMIN, "EVAL_ADMIN_USERNAME", "EVAL_ADMIN_PASSWORD", "demo_admin"),
    (Role.AUDITOR, "EVAL_AUDITOR_USERNAME", "EVAL_AUDITOR_PASSWORD", "demo_auditor"),
    (Role.TECHNICIAN, "EVAL_TECHNICIAN_USERNAME", "EVAL_TECHNICIAN_PASSWORD", "demo_technician"),
]
HISTORY_DAYS = 10


class Command(BaseCommand):
    help = "Create/update demo accounts from EVAL_* env vars and seed a fresh warehouse with sample data."

    def handle(self, *args, **options):
        users = self.seed_accounts()
        if Shuttle.objects.count() == 0:
            Shuttle.objects.create(identifier="SH-01", status="idle", battery_percent=87)
        if Pallet.objects.exists():
            self.stdout.write("Warehouse already has pallet records; stock and history left unchanged.")
        else:
            self.seed_warehouse(users.get(Role.TECHNICIAN))
        self.stdout.write(self.style.SUCCESS("seed_demo complete."))

    # -- accounts --------------------------------------------------------
    def seed_accounts(self) -> dict:
        users = {}
        for role, user_var, pass_var, default_username in DEMO_ACCOUNTS:
            username = (os.environ.get(user_var) or "").strip()
            password = os.environ.get(pass_var) or ""
            if not username or not password:
                self.stdout.write(self.style.WARNING(
                    f"{user_var}/{pass_var} not set: skipping {role} account (expected e.g. '{default_username}')."
                ))
                continue
            if not 12 <= len(password) <= 128 or any(c.isspace() for c in password):
                self.stdout.write(self.style.WARNING(
                    f"{pass_var} should be 12-128 characters without whitespace; using it anyway."
                ))
            user = User.objects.filter(username__iexact=username).first()
            created = user is None
            if created:
                user = User(username=username)
            user.role = role
            user.is_active = True
            user.is_staff = role == Role.ADMIN  # admins may also use /admin/
            user.is_superuser = role == Role.ADMIN
            if created or not user.check_password(password):
                user.set_password(password)
            user.save()
            users[role] = user
            self.stdout.write(f"{'Created' if created else 'Updated'} {role} account '{username}'.")
        return users

    # -- warehouse -------------------------------------------------------
    @transaction.atomic
    def seed_warehouse(self, technician):
        today = timezone.now().date()
        locations = {loc.code: loc for loc in Location.objects.all()}
        shuttle = Shuttle.objects.order_by("id").first()
        capacity = sum(1 for loc in locations.values() if loc.kind == LocationKind.STORAGE)

        def at(days_ago: int, hour: int) -> datetime:
            return datetime.combine(today - timedelta(days=days_ago), time(hour, 0), tzinfo=dt_timezone.utc)

        events = []  # (timestamp, kind, pallet)
        for number, barcode, product, qty, code, l_days, l_hour, u_days, u_hour in DEMO_PALLETS:
            unloaded_at = at(u_days, u_hour) if u_days is not None else None
            pallet = Pallet.objects.create(
                pallet_number=number, barcode=barcode, product_name=product, quantity=qty,
                location=locations[code], loaded_at=at(l_days, l_hour), loaded_by=technician,
                status=PalletStatus.UNLOADED if unloaded_at else PalletStatus.IN_STOCK,
                unloaded_at=unloaded_at, unloaded_by=technician if unloaded_at else None,
            )
            events.append((pallet.loaded_at, MovementKind.LOAD, pallet))
            if unloaded_at:
                events.append((unloaded_at, MovementKind.UNLOAD, pallet))

        occupied = 0
        for ts, kind, pallet in sorted(events, key=lambda e: e[0]):
            occupied += 1 if kind == MovementKind.LOAD else -1
            movement = Movement.objects.create(
                kind=kind, pallet=pallet, location=pallet.location, shuttle=shuttle,
                performed_by=technician, performed_by_username=technician.username if technician else "seed",
                occupied_after=occupied,
            )
            Movement.objects.filter(pk=movement.pk).update(created_at=ts)  # auto_now_add override

        # Sample end-of-day history derived from the same synthetic movement log.
        for days_ago in range(HISTORY_DAYS, 0, -1):
            day = today - timedelta(days=days_ago)
            end = datetime.combine(day, time.max, tzinfo=dt_timezone.utc)
            in_stock = sum(1 for ts, kind, _ in events if kind == MovementKind.LOAD and ts <= end) - sum(
                1 for ts, kind, _ in events if kind == MovementKind.UNLOAD and ts <= end
            )
            OccupancySnapshot.objects.get_or_create(
                date=day,
                defaults={"occupied": in_stock, "free": capacity - in_stock, "source": SnapshotSource.SAMPLE},
            )
        if shuttle and events:
            shuttle.last_operation_at = max(e[0] for e in events)
            shuttle.save(update_fields=["last_operation_at", "updated_at"])
        self.stdout.write(f"Seeded {len(DEMO_PALLETS)} pallet records ({occupied} in stock) and "
                          f"{HISTORY_DAYS} days of sample occupancy history.")
