from django.db import migrations, models
from django.db.models import Max

SYSTEM_CHOICES = [("Homeopathic", "Homeopathic"), ("Ayurvedic", "Ayurvedic"), ("Allopathic", "Allopathic"),
                  ("Electrohomeopathic", "Electrohomeopathic")]
OTHER_STORES = ["Ayurvedic", "Allopathic", "Electrohomeopathic"]


def old_bills_and_counters(apps, schema_editor):
    """Every bill made before this change is a Homeopathic bill, printed under the store's one set of details: copy those
    onto the bills, so they print exactly as they did, whatever is changed later. Their numbers stay as they are.

    Each store has its own bill number series. The Homeopathic one continues after the highest number that exists; the
    other stores start at 1001."""
    Bill = apps.get_model("billing", "Bill")
    Counter = apps.get_model("billing", "BillNumberCounter")
    StoreSettings = apps.get_model("core", "StoreSettings")
    settings_row = StoreSettings.objects.filter(pk=1).first()
    if settings_row is not None:
        Bill.objects.filter(store_name="").update(
            store_name=settings_row.store_name, store_phone=settings_row.phone, store_address=settings_row.address)
    highest = Bill.objects.aggregate(top=Max("number"))["top"] or 0
    homeopathic, _ = Counter.objects.get_or_create(system="Homeopathic", defaults={"last_number": max(1000, highest)})
    if homeopathic.last_number < highest:  # never hand out a number that exists
        homeopathic.last_number = highest
        homeopathic.save(update_fields=["last_number"])
    for system in OTHER_STORES:
        Counter.objects.get_or_create(system=system, defaults={"last_number": 1000})


def back_to_one_series(apps, schema_editor):
    """Going back to one series of numbers: only the Homeopathic counter (the old single counter) is kept."""
    apps.get_model("billing", "BillNumberCounter").objects.exclude(system="Homeopathic").delete()


class Migration(migrations.Migration):

    dependencies = [
        ("billing", "0002_alter_billitem_options_alter_billitembatch_options"),
        ("core", "0001_initial"),
    ]

    operations = [
        migrations.AddField(model_name="bill", name="store_name", field=models.CharField(blank=True, max_length=100)),
        migrations.AddField(model_name="bill", name="store_phone", field=models.CharField(blank=True, max_length=20)),
        migrations.AddField(model_name="bill", name="store_address", field=models.CharField(blank=True, max_length=255)),
        migrations.AddField(model_name="bill", name="store_licence", field=models.CharField(blank=True, max_length=100)),
        migrations.AddField(model_name="bill", name="store_gstin", field=models.CharField(blank=True, max_length=15)),
        migrations.AddField(model_name="bill", name="store_footer", field=models.CharField(blank=True, max_length=150)),
        migrations.AddField(
            model_name="bill", name="system",
            field=models.CharField(choices=SYSTEM_CHOICES, db_index=True, default="Homeopathic", max_length=20)),
        # the one existing counter row becomes the Homeopathic store's counter
        migrations.AddField(
            model_name="billnumbercounter", name="system",
            field=models.CharField(choices=SYSTEM_CHOICES, default="Homeopathic", max_length=20, unique=True)),
        # a bill number is only unique inside its store
        migrations.AlterField(model_name="bill", name="number", field=models.PositiveIntegerField()),
        migrations.AddConstraint(
            model_name="bill",
            constraint=models.UniqueConstraint(fields=("system", "number"), name="bill_number_unique_per_store")),
        migrations.AlterModelOptions(name="bill", options={"ordering": ["-created_at", "-id"]}),
        migrations.RunPython(old_bills_and_counters, back_to_one_series),
    ]
