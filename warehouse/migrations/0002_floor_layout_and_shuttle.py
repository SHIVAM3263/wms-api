"""Create the fixed 5x5 floor (A1 = transfer point) and the warehouse's single shuttle.

These are structural, not demo data: every database needs them, so they are
created by `migrate` rather than by the seed command. Idempotent.
"""

from django.db import migrations

COLUMNS = "ABCDE"


def create_floor(apps, schema_editor):
    Location = apps.get_model("warehouse", "Location")
    Shuttle = apps.get_model("warehouse", "Shuttle")
    for row in range(1, 6):
        for col in COLUMNS:
            code = f"{col}{row}"
            Location.objects.get_or_create(
                code=code,
                defaults={"column": col, "row": row, "kind": "transfer" if code == "A1" else "storage"},
            )
    Shuttle.objects.get_or_create(identifier="SH-01", defaults={"status": "idle", "battery_percent": 87})


class Migration(migrations.Migration):
    dependencies = [("warehouse", "0001_initial")]

    operations = [migrations.RunPython(create_floor, migrations.RunPython.noop)]
