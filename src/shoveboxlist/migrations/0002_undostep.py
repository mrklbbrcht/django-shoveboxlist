from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("shoveboxlist", "0001_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="UndoStep",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("owner", models.CharField(db_index=True, max_length=100)),
                ("list", models.CharField(max_length=100)),
                ("parent", models.CharField(max_length=64)),
                ("kind", models.CharField(default="undo", max_length=4)),
                ("label", models.CharField(blank=True, max_length=100)),
                ("data", models.JSONField(default=dict)),
                ("after", models.CharField(blank=True, max_length=64)),
                ("created", models.DateTimeField(auto_now_add=True)),
            ],
            options={
                "ordering": ["-created", "-pk"],
                "indexes": [models.Index(fields=["owner", "list", "parent", "kind"], name="sbl_undo_lookup")],
            },
        ),
    ]
