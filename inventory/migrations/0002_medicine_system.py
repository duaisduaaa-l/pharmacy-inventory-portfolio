from django.db import migrations, models


class Migration(migrations.Migration):
    """Every medicine gets a system. All the medicines that already exist become Homeopathic (the default below)."""

    dependencies = [
        ("inventory", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="medicine",
            name="system",
            field=models.CharField(
                choices=[("Homeopathic", "Homeopathic"), ("Ayurvedic", "Ayurvedic"), ("Allopathic", "Allopathic"),
                         ("Electrohomeopathic", "Electrohomeopathic")],
                default="Homeopathic", max_length=20),
        ),
    ]
