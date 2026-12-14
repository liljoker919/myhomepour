"""Give every bottle and pantry item made in the app an "app:<uuid>" import key (#13),
so CSV exports carry a unique, stable ID for every row."""

import uuid

from django.db import migrations, models


def backfill(apps, schema_editor):
    for name in ("Bottle", "PantryItem"):
        model = apps.get_model("inventory", name)
        for pk in model.objects.filter(import_key="").values_list("pk", flat=True):
            model.objects.filter(pk=pk).update(import_key=f"app:{uuid.uuid4().hex}")


class Migration(migrations.Migration):
    dependencies = [("inventory", "0007_bottle_photo_thumb")]

    operations = [
        migrations.AlterField(
            model_name="bottle",
            name="import_key",
            field=models.CharField(
                blank=True,
                editable=False,
                help_text="Stable key: from the CSV import, or app:<random> for a bottle made "
                "in the app. The CSV export writes it as the ID, so an export re-imports as a "
                "no-op.",
                max_length=64,
            ),
        ),
        migrations.RunPython(backfill, migrations.RunPython.noop),
    ]
