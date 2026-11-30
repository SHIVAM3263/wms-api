"""DESTRUCTIVE: wipe warehouse stock, movement log and history, then re-seed.

Deliberately separate from seed_demo and restricted to an explicitly named
SQLite evaluation database:

    python manage.py reset_demo_data --database-file /path/to/eval.sqlite3

The path must match the database the app is configured to use (SQLITE_PATH).
User accounts are not deleted. Refuses to run against PostgreSQL.
"""

from pathlib import Path

from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from warehouse.models import Movement, OccupancySnapshot, Pallet


class Command(BaseCommand):
    help = "Reset warehouse data in an explicitly selected SQLite evaluation database."

    def add_arguments(self, parser):
        parser.add_argument("--database-file", required=True,
                            help="Path of the SQLite file to reset; must equal the configured SQLITE_PATH.")

    def handle(self, *args, database_file, **options):
        if connection.vendor != "sqlite":
            raise CommandError("reset_demo_data only runs against a SQLite evaluation database.")
        configured = Path(str(connection.settings_dict["NAME"])).resolve()
        if Path(database_file).resolve() != configured:
            raise CommandError(f"--database-file does not match the configured database ({configured}).")
        with transaction.atomic():
            Movement.objects.all().delete()
            Pallet.objects.all().delete()
            OccupancySnapshot.objects.all().delete()
        self.stdout.write(self.style.WARNING(f"Warehouse data in {configured} deleted."))
        call_command("seed_demo")
