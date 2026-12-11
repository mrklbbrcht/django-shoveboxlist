import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = []

    operations = [
        migrations.CreateModel(
            name="Quote",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("description", models.CharField(max_length=120)),
            ],
        ),
        migrations.CreateModel(
            name="QuoteLine",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("position", models.PositiveIntegerField(db_index=True, default=0)),
                ("level", models.PositiveSmallIntegerField(default=0)),
                ("collapsed", models.BooleanField(default=False)),
                ("version", models.PositiveIntegerField(default=0, editable=False)),
                ("recordtype", models.CharField(choices=[("N", "Price item"), ("T", "Title"), ("C", "Comment")], default="N", max_length=1)),
                ("article", models.CharField(blank=True, default="", max_length=20)),
                ("description", models.CharField(blank=True, default="", max_length=120, verbose_name="price item")),
                ("unit_type", models.CharField(choices=[("LS", "Lump sum"), ("FQ", "Fixed quantity"), ("EQ", "Estimated quantity")], default="FQ", max_length=2)),
                ("unit", models.IntegerField(choices=[(1, "pc"), (2, "m"), (3, "m²"), (4, "hour")], default=1)),
                ("quantity", models.DecimalField(decimal_places=2, default=0, max_digits=9)),
                ("unit_price", models.DecimalField(decimal_places=2, default=0, max_digits=9)),
                ("quote", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="lines", to="kitchen.quote")),
            ],
            options={
                "ordering": ["position", "pk"],
                "abstract": False,
            },
        ),
    ]
