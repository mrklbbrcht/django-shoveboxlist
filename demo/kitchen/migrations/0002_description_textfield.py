from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("kitchen", "0001_initial"),
    ]

    operations = [
        migrations.AlterField(
            model_name="quoteline",
            name="description",
            field=models.TextField(blank=True, default="", verbose_name="price item"),
        ),
    ]
