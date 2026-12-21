from django.db import migrations, models

SYSTEM_CHOICES = [("Homeopathic", "Homeopathic"), ("Ayurvedic", "Ayurvedic"), ("Allopathic", "Allopathic"),
                  ("Electrohomeopathic", "Electrohomeopathic")]
PLACEHOLDER_NAMES = {"Ayurvedic": "My Ayurvedic Store", "Allopathic": "My Pharmacy", "Electrohomeopathic": "My Electrohomeopathic Store"}


def create_the_other_stores(apps, schema_editor):
    """The three other stores start with a placeholder name and nothing else: the Owner types the real details in Settings."""
    StoreProfile = apps.get_model("core", "StoreProfile")
    for system, name in PLACEHOLDER_NAMES.items():
        StoreProfile.objects.get_or_create(system=system, defaults={"name": name})


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0001_initial"),
    ]

    operations = [
        migrations.AddField(model_name="storesettings", name="licence_no", field=models.CharField(blank=True, max_length=100)),
        migrations.AddField(model_name="storesettings", name="gstin", field=models.CharField(blank=True, max_length=15)),
        migrations.AddField(model_name="storesettings", name="footer", field=models.CharField(blank=True, max_length=150)),
        migrations.CreateModel(
            name="StoreProfile",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("system", models.CharField(choices=SYSTEM_CHOICES, max_length=20, unique=True)),
                ("name", models.CharField(max_length=100)),
                ("phone", models.CharField(blank=True, max_length=20)),
                ("address", models.CharField(blank=True, max_length=255)),
                ("licence_no", models.CharField(blank=True, max_length=100)),
                ("gstin", models.CharField(blank=True, max_length=15)),
                ("footer", models.CharField(blank=True, max_length=150)),
            ],
            options={"ordering": ["id"]},
        ),
        migrations.RunPython(create_the_other_stores, migrations.RunPython.noop),
    ]
