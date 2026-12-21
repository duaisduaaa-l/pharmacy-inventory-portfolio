from django.db import migrations, models


class Migration(migrations.Migration):
    """A medicine of type "Other" can now say which type it is. Old medicines keep an empty text (they still show "Other")."""

    dependencies = [
        ("inventory", "0002_medicine_system"),
    ]

    operations = [
        migrations.AddField(
            model_name="medicine",
            name="type_other",
            field=models.CharField(blank=True, max_length=30),
        ),
    ]
